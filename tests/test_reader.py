"""Checks on the parts that must never go wrong. Run: python -m unittest discover -s tests"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import build, cache, market, nav, returns
from pipeline.build import dsex_block, problems_in, reorder, sister, unpriced, wrong_prices
from pipeline import live
from pipeline.clock import next_run, reports_due
from pipeline.live import read_home, read_prices, trading
from pipeline.names import govt_name, match
from pipeline.parse import number, parse
from pipeline.sources import period_of

ROOT = Path(__file__).resolve().parent.parent


def words(*rows):
    """A tiny page: each row is a list of cells, laid out in columns."""
    return [{"x0": c * 200, "y0": r * 30, "x1": c * 200 + 150, "y1": r * 30 + 20, "t": t, "s": 1.0} for r, row in enumerate(rows) for c, t in enumerate(row) if t]


def report(*rows):
    return parse({"kind": "scan", "pages": [words(["Figure in million"], ["I. Investment in Capital Market Securities (Listed)"], ["A. Shares of Listed Companies"], *rows)]})


GOOD = [["1", "BRACBANK", "75,000", "2.34", "4.94", "2.60", "111.11%"], ["2", "MARICO", "1,700", "4.29", "4.54", "0.25", "5.83%"],
        ["3", "SQURPHARMA", "9,900", "2.16", "2.16", "(0.00)", "-0.12%"], ["4", "GP", "9,000", "3.00", "2.10", "(0.90)", "-30.00%"]]


class Numbers(unittest.TestCase):
    def test_formats(self):
        for text, want in {"(1,234.50)": -1234.5, "-": 0, "2,475.98": 2475.98, "C.64": 0.64, ".144,670": 144670, "-5.38%": -5.38, "BRAC": None}.items():
            self.assertEqual(number(text), want, text)
        self.assertEqual(number("6.756,595", whole=True), 6756595)


class Names(unittest.TestCase):
    def test_same_company_however_written(self):
        for text in ("BRACBANK", "BRAC Bank PLC.", "Bank BRAC Bank Limited"):
            self.assertEqual(match(text)[0], "BRAC Bank")
        self.assertEqual(match("BSCPLC")[0], "Bangladesh Submarine Cables")
        self.assertEqual(match("BSC")[0], "Bangladesh Shipping Corporation")
        self.assertEqual(match("CBL Subordinated Bond")[0], match("City Bank 5th Corporate Bond")[0])

    def test_same_bond_however_written(self):
        self.assertEqual(govt_name("TB15Y0339"), govt_name("15Y Govt. Treasury Bond (BD0939371151)"))
        self.assertEqual(govt_name("91D T-Bill 14/12/2026"), "91-day T-Bill 14/12/2026")


class Periods(unittest.TestCase):
    def test_dates_in_file_names(self):
        for name in ("Portfolio_Statement_2026_09_30.pdf", "MF1-Portfolio-Statement-as-of-Sept-30-2026.pdf", "Q1 Portfolio Statement - Sep 2026.pdf", "29-10-2026-09-08-57-Portfolio Holding Report 30 September 2026.pdf"):
            self.assertEqual(period_of(name), "2026-09-30", name)
        self.assertEqual(period_of("19-05-2026-06-31-52-Portfolio Holding Report 30 September 2025.pdf"), "2025-09-30")


class ExchangeDown(unittest.TestCase):
    def test_no_closing_prices_means_wait_not_pass(self):
        with mock.patch.object(market, "last_session", return_value="2099-12-30"), mock.patch.object(market, "fetch_exchange", side_effect=OSError("certificate has expired")) as asked, mock.patch.dict(market.missed, clear=True):
            self.assertEqual([market.closes_on("2099-12-31") for _ in range(30)], [{}] * 30)
            self.assertEqual(asked.call_count, 1)  # tried once, not once per report
        shares, bonds = {"BRAC Bank": ["Equity", "Bank", 100, 1, 1]}, {"5Y Bond": ["Govt Securities", "", 100, 1, 1]}
        self.assertTrue(unpriced("a fund", shares, {}))
        self.assertFalse(unpriced("a fund", shares, {"BRACBANK": 68.3}))
        self.assertFalse(unpriced("a fund", bonds, {}))

    def test_an_empty_answer_is_asked_again(self):
        full = "<b>Market Summary of Dec 29, 2026</b> <td>DSEX Index</td> <td>5687.71626</td>"
        with mock.patch.object(market, "fetch_exchange", side_effect=["<html></html>", full]), mock.patch.object(market.time, "sleep"):
            self.assertEqual(market.fetch_days("2026-12-22", "2026-12-29"), {"2026-12-29": 5687.72})
        with mock.patch.object(market, "fetch_exchange", return_value="<html></html>"), mock.patch.object(market.time, "sleep"):
            self.assertRaises(ValueError, market.fetch_days, "2026-12-22", "2026-12-29")

    def test_closing_prices_saved_near_a_quarter_end_are_used(self):
        prices = {f"SHARE{n}": 10.0 + n for n in range(300)}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(market, "CLOSES", Path(folder) / "c.json"), mock.patch.object(market, "FILE", Path(folder) / "d.json"), \
                mock.patch.object(market, "fetch_exchange", side_effect=OSError("down")), mock.patch.dict(market.missed, clear=True):
            self.assertFalse(market.keep_closes("2026-11-10", prices))  # nowhere near a quarter end
            self.assertTrue(market.keep_closes("2026-12-29", {**prices, "SHARE0": 1.0}))
            self.assertTrue(market.keep_closes("2026-12-30", prices))
            market.FILE.write_text(json.dumps({"2026-12-29": 1, "2026-12-30": 2}))
            self.assertEqual(market.closes_on("2026-12-31"), {})
            market.missed.clear()  # a later run. 31 December might still turn out to be a trading day
            market.FILE.write_text(json.dumps({"2026-12-29": 1, "2026-12-30": 2, "2027-01-03": 3}))
            self.assertEqual(market.closes_on("2026-12-31"), prices)

    def test_old_figures_are_refused(self):
        old, before, new = dt.datetime(2025, 11, 10, 15, 10), dt.datetime(2026, 12, 29, 15, 10), dt.datetime(2026, 12, 30, 10, 6)

        def run(prices, home, limit=5):  # what the servers answer, in turn; the last answer repeats
            answers, asked = {live.PRICES: prices, live.HOME: home}, {live.PRICES: 0, live.HOME: 0}

            def fetch(path, floor, _end, *_more):
                moment = answers[path][min(asked[path], len(answers[path]) - 1)]
                asked[path] += 1
                if moment is None:
                    raise OSError("502")
                return moment, (f"{path} {moment}" if moment >= floor else None)
            clock = iter(range(10_000))
            with mock.patch.object(live, "newest_known", return_value=before), mock.patch.object(live, "_fetch", side_effect=fetch), mock.patch.object(live.time, "sleep"), \
                    mock.patch.object(live.time, "monotonic", side_effect=lambda: next(clock) / 10), mock.patch.object(live, "read_home", side_effect=lambda page: {"page": page}):
                return (*live.read_both(limit), asked)

        home, page, asked = run([old, None, new], [new])
        self.assertEqual((home["moment"], home["page"], page), (new, f"{live.HOME} {new}", f"{live.PRICES} {new}"))
        self.assertEqual(asked, {live.PRICES: 3, live.HOME: 1})  # a good page is not asked for twice
        home, page, asked = run([before, before, new], [new])  # one server still has yesterday's prices
        self.assertEqual((home["moment"], page), (new, f"{live.PRICES} {new}"))
        self.assertRaises(ValueError, run, [old], [old])
        self.assertRaises(ValueError, run, [old], [new])
        self.assertRaises(ValueError, run, [None], [new])

    def test_yesterdays_close_stays_until_trading_begins(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(live, "OUT", Path(folder) / "live.json"):
            live.OUT.write_text('{"asOf": "2026-12-29T15:10"}', encoding="utf-8")
            with mock.patch.object(live, "read_both", return_value=({"moment": dt.datetime(2026, 12, 30, 6, 30), "minutes": [], "open": False}, "")):
                self.assertEqual(live.refresh()[0]["asOf"], "2026-12-29T15:10")

    def test_open_or_closed_goes_by_dhaka_time(self):
        last = dt.datetime(2026, 12, 30, 11, 5)
        for now, want in (((30, 9, 59), False), ((30, 11, 6), True), ((30, 14, 29), True), ((30, 14, 30), False), ((30, 20, 9), False), ((31, 11, 0), False)):
            self.assertEqual(trading(last, dt.datetime(2026, 12, *now)), want, now)

    def test_a_stalled_index_is_not_a_quarter_end(self):
        days, quarters = {"2026-09-30": 5000.0, "2026-12-29": 5687.72}, ["2026-09-30", "2026-12-31"]
        stalled = dsex_block(days, quarters, dt.date(2027, 2, 20))
        self.assertEqual(stalled["atQuarter"], [5000.0, None])
        self.assertFalse(next(m for m in stalled["months"] if m["label"] == "Dec")["final"])
        fine = dsex_block({**days, "2026-12-30": 5700.0, "2027-01-03": 5710.0}, quarters, dt.date(2027, 1, 4))
        self.assertEqual(fine["atQuarter"], [5000.0, 5700.0])
        self.assertTrue(next(m for m in fine["months"] if m["label"] == "Dec")["final"])


class Safety(unittest.TestCase):
    def test_good_report_is_accepted(self):
        got = report(*GOOD, ["", "Sub-Total", "", "11.79", "13.74", "1.95"])
        self.assertEqual([r["name"] for r in got["rows"]], ["BRAC Bank", "Marico Bangladesh", "Square Pharmaceuticals", "Grameenphone"])
        self.assertEqual(problems_in(got), [])

    def test_missing_row_is_held(self):
        self.assertTrue(problems_in(report(*GOOD, ["", "Sub-Total", "", "21.79", "25.74", "3.95"])))

    def test_misread_figure_is_repaired(self):
        rows = [GOOD[0], ["2", "MARICO", "1,700", "4.20", "4.54", "0.25", "5.83%"], *GOOD[2:]]
        self.assertAlmostEqual(report(*rows, ["", "Sub-Total", "", "11.79", "13.74", "1.95"])["rows"][1]["cost"], 4.29, places=2)

    def test_unreadable_report_is_held(self):
        self.assertTrue(problems_in(report(["1", "???", "x"])))


def fund(deposits, total, *extra):
    """A whole report: four shares worth 13.74 (cost 11.79), deposits, 5.00 of cash, then the grand total."""
    return report(*GOOD, ["", "Sub-Total", "", "11.79", "13.74", "1.95"], ["Grand Total of Capital Market Securities (Listed)", "", "", "11.79", "13.74", "1.95"],
                  ["B. Term Deposit/Investment:"], *deposits, ["C. Cash at Bank:"], ["1", "City Bank PLC", "", "5.00"], ["", "Sub-Total", "", "5.00"], *extra, total)


class WholeFund(unittest.TestCase):
    ONE = [["1", "NCC Bank PLC.", "9.50%", "20.00", "20.60"], ["", "Sub-Total", "", "20.00", "20.60"]]

    def deposits(self, got):
        return [round(r["mv"], 2) for r in got["rows"] if r["cls"] == "Term Deposit"], [round(r["cost"], 2) for r in got["rows"] if r["cls"] == "Term Deposit"]

    def test_deposits_are_valued_as_the_report_totals_them(self):
        with_interest = fund(self.ONE, ["Total Investment=(I+II+III)", "", "", "36.79", "39.34"])
        self.assertEqual((self.deposits(with_interest), with_interest["total"]), (([20.60], [20.00]), "value"))
        as_deposited = fund(self.ONE, ["Total Investment=(I+II+III)", "", "", "", "38.74"])
        self.assertEqual((self.deposits(as_deposited), as_deposited["total"]), (([20.00], [20.00]), "value"))
        cost_only = fund(self.ONE, ["Total Investment=(I+II+III)", "", "", "36.79"])
        self.assertEqual((self.deposits(cost_only), cost_only["total"]), (([20.00], [20.00]), "cost"))

    def test_a_gain_column_after_the_deposit_is_not_an_amount(self):
        rows = [["1", "DBH Finance Limited", "75%", "20.00", "20.60", "0.60", "3.00%"], ["", "Sub-Total", "", "20.00", "20.60", "0.60"]]
        self.assertEqual(self.deposits(fund(rows, ["Total Investment (1+2+3)", "", "", "36.79", "39.34"])), ([20.60], [20.00]))

    def test_money_owed_to_the_fund_is_counted_apart_from_cash(self):
        got = fund([], ["Total Asset = (I+II+III+IV)", "", "", "19.29", "21.24"], ["Account Receivable and Advance & Others", "", "", "2.50"])
        self.assertEqual((got["cash"], got["owed"], got["total"]), (5.0, 2.5, "value"))

    def test_a_fund_that_misses_its_grand_total_is_held(self):
        self.assertEqual(problems_in(fund(self.ONE, ["Total Investment=(I+II+III)", "", "", "36.79", "39.34"])), [])
        self.assertTrue(problems_in(fund(self.ONE, ["Total Investment=(I+II+III)", "", "", "46.79", "49.34"])))

    def test_a_signature_beside_the_total_does_not_hide_it(self):
        self.assertEqual(fund(self.ONE, ["Total Investment=(I+II+III)", "36.79", "39.34", "2.55", "SMubib"])["total"], "value")

    def test_number_of_bonds_before_the_maturity_date(self):
        got = report(*GOOD, ["", "Sub-Total", "", "11.79", "13.74", "1.95"], ["01", "BD0926021108-TB10Y0726 1 20-Jul-26", "14.90", "14.97", "0.07", "0.51%"])
        self.assertEqual([r["units"] for r in got["rows"]][-1], 1)


class Corrections(unittest.TestCase):
    """A manager can put a corrected report at the same address, or add one beside the first."""

    def collect(self, urls, files, old_mark):
        entry = {"ok": True, "url": "a.pdf", "kind": "text", "cash": 1, "rows": {"X": ["Equity", None, 1, 1, 1]}, "mark": old_mark, "seen": ["a.pdf"]}
        read = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cache, "CACHE", Path(folder)), mock.patch.object(build, "HOLDINGS", Path(folder) / "h.json"), \
                mock.patch.object(build, "LOG", Path(folder) / "l.json"), mock.patch.object(build, "find_reports", return_value=({"VIPB Growth Fund": {"2026-09-30": urls}}, [])), \
                mock.patch.object(cache, "fetch", side_effect=lambda u, timeout=0: files[u]), mock.patch.object(cache, "warm", side_effect=lambda u: read.extend(u) or {x: "stop here" for x in u}), \
                mock.patch.object(market, "closes_on", return_value={}):
            build.HOLDINGS.write_text(json.dumps({"2026-09-30": {"VIPB Growth Fund": entry}}), encoding="utf-8")
            saved, _log = build.collect(dt.date(2026, 11, 20))
            return read, saved["2026-09-30"]["VIPB Growth Fund"]

    def test_only_what_changed_is_read_again(self):
        import hashlib
        mark = hashlib.sha1(b"first").hexdigest()[:16]
        self.assertEqual(self.collect(["a.pdf"], {"a.pdf": b"first"}, mark)[0], [])
        read, entry = self.collect(["a.pdf"], {"a.pdf": b"corrected"}, mark)
        self.assertEqual((read, entry["ok"], entry["mark"]), (["a.pdf"], True, mark))  # the accepted figures stay, and it is tried again tomorrow
        self.assertEqual(self.collect(["a.pdf", "b.pdf"], {"a.pdf": b"first"}, mark)[0], ["b.pdf"])


class Clock(unittest.TestCase):
    WED = lambda self, h, m, d=30: dt.datetime(2026, 12, d, h, m)

    def test_each_run_starts_the_next_through_the_trading_day(self):
        today = self.WED(11, 5)
        for now, want in (((6, 20), None), ((6, 40), (10, 1)), ((10, 0), (10, 1)), ((10, 1), (10, 5)), ((11, 7), (11, 10)), ((14, 29), (14, 30)), ((14, 30), (15, 12)), ((15, 12), None), ((21, 0), None)):
            self.assertEqual(next_run(self.WED(*now), today), want and self.WED(*want), now)
        self.assertIsNone(next_run(dt.datetime(2027, 1, 1, 11, 0)))  # Friday
        self.assertIsNotNone(next_run(dt.datetime(2027, 1, 3, 11, 0)))  # Sunday
        yesterday = self.WED(15, 10, 29)
        self.assertIsNotNone(next_run(self.WED(10, 30), yesterday))
        self.assertIsNone(next_run(self.WED(11, 0), yesterday))  # a holiday

    def test_reports_are_looked_for_every_three_hours_and_after_the_close(self):
        self.assertTrue(reports_due(self.WED(10, 5), None))
        self.assertFalse(reports_due(self.WED(12, 0), self.WED(9, 17)))
        self.assertFalse(reports_due(self.WED(12, 7), self.WED(9, 17)))  # the exchange is open: prices come first
        self.assertTrue(reports_due(self.WED(12, 7), self.WED(3, 17)))
        self.assertTrue(reports_due(self.WED(18, 7), self.WED(15, 13)))
        self.assertTrue(reports_due(self.WED(15, 12), self.WED(14, 0)))  # the day's final prices are out
        self.assertFalse(reports_due(self.WED(15, 25), self.WED(15, 13)))


class Prices(unittest.TestCase):
    CLOSES = {"BRACBANK": 65.5, "MARICO": 2771.2, "ROBI": 32.6, "GP": 259.6, "BSRMLTD": 105.65, "BSRMSTEEL": 86.6}

    def rows(self, **values):
        units = {"BRAC Bank": 132000, "Marico Bangladesh": 4035, "Robi Axiata": 325500, "Grameenphone": 10000}
        return {n: ["Equity", None, u, 1.0, v] for (n, u), v in zip(units.items(), values.values())}

    def test_right_report_agrees_with_the_exchange(self):
        self.assertEqual(wrong_prices(self.rows(a=8.65, b=11.18, c=10.61, d=2.60), self.CLOSES), [])

    def test_scrambled_report_is_put_right(self):
        mixed = self.rows(a=11.18, b=10.61, c=2.60, d=8.65)
        self.assertEqual(len(wrong_prices(mixed, self.CLOSES)), 4)
        fixed, missing = reorder(mixed, self.CLOSES)
        self.assertEqual([v[4] for v in fixed.values()], [8.65, 11.18, 10.61, 2.60])
        self.assertIsNone(missing)

    def test_hopeless_report_is_not_guessed(self):
        self.assertIsNone(reorder(self.rows(a=1.0, b=2.0, c=3.0, d=4.0), self.CLOSES))

    def test_wrong_sister_company(self):
        self.assertEqual(sister("BSRM Steels", 105.6, self.CLOSES), "Bangladesh Steel Re-Rolling Mills")


class Live(unittest.TestCase):
    def test_prices(self):
        page = '<a href="displayCompany.php?name=BRACBANK" class="ab1"> BRACBANK </a> </td>' + "".join(f"<td>{v}</td>" for v in ("68.3", "68.4", "67.8", "68.2", "67.9", "0.4"))
        self.assertEqual(read_prices(page, True)["BRACBANK"], [68.3, 67.9])
        self.assertEqual(read_prices(page, False)["BRACBANK"], [68.2, 67.9])

    def test_prices_on_the_home_page(self):
        cell = "<a href=\"displayCompany.php?name={0}\" class='abhead' target='_top'> {0}{3}{1}{3}<img src='assets/imgs/tkup.gif' border='0'> <br> {2}&nbsp;&nbsp;&nbsp;&nbsp;0.35% </a> <br>"
        page = cell.format("GP", "231.80", "0.80", "&nbsp;&nbsp;&nbsp;") + cell.format("BRACBANK", "68.10", "-0.20", "&nbsp;") + cell.format("RECKITTBEN", "3,410.50", "0.00", "&nbsp;")
        self.assertEqual(live.read_ticker(page), {"GP": [231.8, 231.0], "BRACBANK": [68.1, 68.3], "RECKITTBEN": [3410.5, 3410.5]})

    def quick(self, traded):
        shown = {"prices": {f"S{n}": [10.0, 10.0] for n in range(20)}, "moves": [0, 0, 395], "dsex": {"minutes": [["10:00", 5690.0], ["10:57", 5700.0]]}}
        home = dt.datetime(2026, 12, 30, 11, 0)
        with mock.patch.object(live, "_race", return_value=(home, "page")), mock.patch.object(live, "read_ticker", return_value=traded), \
                mock.patch.object(live, "read_home", return_value={"moment": home, "value": 5710.0, "minutes": []}):
            return live.read_quick(shown)

    def test_untraded_shares_keep_their_price_during_the_day(self):
        home, prices, moves = self.quick({f"S{n}": [11.0 if n < 9 else 9.0, 10.0] for n in range(12)})
        self.assertEqual(home["minutes"], [["10:00", 5690.0], ["10:57", 5700.0], ["11:00", 5710.0]])  # a page cut short adds one point to the chart
        self.assertEqual((prices["S0"], prices["S11"], prices["S19"], moves), ([11.0, 10.0], [9.0, 10.0], [10.0, 10.0], [9, 3, 383]))

    def test_home_page_of_another_day_is_refused(self):
        self.assertRaises(ValueError, self.quick, {f"S{n}": [11.0, 12.0] for n in range(12)})

    def test_changed_page_is_refused(self):
        with self.assertRaises(ValueError):
            read_home("<html>something else</html>")


def daily(prices, start="2026-10-01"):
    """{day: [price, None]} on consecutive days."""
    first = dt.date.fromisoformat(start)
    return {(first + dt.timedelta(days=i)).isoformat(): [p, None] for i, p in enumerate(prices)}


class Returns(unittest.TestCase):
    INDEX = {d: 5000.0 for d in daily([0] * 120, "2026-09-15")}

    def test_a_dividend_is_part_of_the_return(self):
        rows = daily([10, 12, 11, 11])  # 1 taka paid on the third day
        value, paid, lost = returns.growth(rows, [{"on": "2026-10-03", "amount": 1.0, "exact": True}])
        self.assertAlmostEqual(value["2026-10-04"], 120.0)
        self.assertEqual((paid, lost), ([("2026-10-03", 1.0)], []))

    def test_a_dividend_without_a_fall_in_price_is_not_believed(self):
        _value, paid, lost = returns.growth(daily([10, 12, 12, 12]), [{"on": "2026-10-03", "amount": 2.0, "exact": True}])
        self.assertEqual((paid, len(lost)), ([], 1))

    def test_a_misprint_is_left_out(self):
        self.assertEqual([v[0] for v in returns.clean(daily([15.1, 15.2, 17.8, 15.3, 15.2])).values()], [15.1, 15.2, 15.3, 15.2])
        self.assertEqual(len(returns.clean(daily([15.1, 15.2, 12.8, 12.9, 12.8]))), 5)  # a fall that stays is real

    def held(self, find, second=None):
        prices = [10 + (i % 3) * 0.02 for i in range(40)] + [9.4 + (i % 3) * 0.02 for i in range(20)]
        rows = daily(prices)
        if second:
            for i, day in enumerate(rows):
                rows[day].append(second[0] if i < 40 else second[1])
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(returns, "DIVIDENDS", Path(folder) / "d.json"):
            returns.DIVIDENDS.write_text(json.dumps({"checked": "2026-10-01", "funds": {}}), encoding="utf-8")
            log = returns.settle({"UCB Taqwa Growth Fund": rows}, self.INDEX, find)
            shown, _notes = returns.build({"UCB Taqwa Growth Fund": rows}, self.INDEX, dt.date(2026, 11, 29))
        return log, shown["UCB Taqwa Growth Fund"]

    def test_an_unexplained_fall_holds_the_returns_back(self):
        log, shown = self.held(lambda *_: None)
        self.assertEqual((log, shown["held"], shown["returns"]), ([], "2026-11-10", {}))
        self.assertEqual(shown["price"][0], "2026-11-29")  # the price itself is still shown

    def test_a_fall_is_explained_only_by_a_dividend_that_fits(self):
        log, shown = self.held(lambda *_: (0.6, "a notice"))
        self.assertTrue(log and "held" not in shown and shown["dividends"] == [["2026-11-10", 0.6]])
        self.assertAlmostEqual(shown["returns"]["1m"][0], 0, delta=0.5)
        self.assertTrue(self.held(lambda *_: None, second=[1.0, 1.6])[0])  # the manager's own sum of dividends rose by 0.60
        self.assertFalse(self.held(lambda *_: None, second=[1.0, 2.6])[0])  # 1.60 does not fit a fall of 0.60

    def test_dates_as_the_managers_write_them(self):
        for text in ("2026-07-17", "17 Jul, 2026", "17-Jul-26", "17-July-26", "17/07/2026", "July 17, 2026"):
            self.assertEqual(nav.day(text), "2026-07-17", text)

    def test_every_listed_dividend_has_its_proof_and_its_fall_in_price(self):
        book, prices = json.loads(returns.DIVIDENDS.read_text(encoding="utf-8")), nav.load()
        for fund, listed in book["funds"].items():
            if not listed["dividends"]:
                continue
            _series, paid, lost = returns.follow(fund, returns.clean(prices[fund]), listed)
            self.assertEqual((len(paid), lost), (len(listed["dividends"]), []), fund)
            self.assertTrue(all(d["proof"] for d in listed["dividends"]), fund)

    def test_returns_match_what_the_managers_state(self):
        """CWT and Shanta state the simple return since launch: (price + all dividends - 10) / 10."""
        book, prices = json.loads(returns.DIVIDENDS.read_text(encoding="utf-8")), nav.load()
        for fund, rows in prices.items():
            stated = [r[2] for r in rows.values() if len(r) > 2]
            if stated:
                self.assertAlmostEqual(sum(d["amount"] for d in book["funds"][fund]["dividends"]), stated[-1], delta=0.011, msg=fund)


class SavedData(unittest.TestCase):
    def test_every_saved_quarter_is_believable(self):
        path = ROOT / "data" / "holdings.json"
        if not path.exists():
            self.skipTest("no data yet")
        for quarter, funds in json.loads(path.read_text(encoding="utf-8")).items():
            for fund, entry in funds.items():
                if entry["ok"]:
                    self.assertGreater(sum(v[3] for v in entry["rows"].values()), 10, f"{fund} {quarter}")
                    self.assertGreaterEqual(entry["cash"], 0)


if __name__ == "__main__":
    unittest.main()
