"""What an update should do now, and when the next one should start.

GitHub starts timed jobs late, or skips them, when it is busy. So every run works out for itself what is due,
and through the trading day each run starts the next one. The timers in update.yml only get the day going.

Run:  python -m pipeline.clock <event> <auto>   (prints the answers for the workflow)
"""
import datetime as dt
import json
import os
import sys

from .cache import ROOT

FIRST, SHUT, SETTLED = dt.time(10, 1), dt.time(14, 30), dt.time(15, 12)  # Dhaka: first prices, close, final prices
STEP = 5                              # minutes between price updates, the fastest GitHub allows
AHEAD = dt.timedelta(hours=3, minutes=30)  # a run this close to the opening waits for it; GitHub's timers can be hours late
REPORTS = dt.timedelta(hours=2, minutes=50)


def trading_day(day):
    return day.weekday() in (6, 0, 1, 2, 3)  # Sunday to Thursday


def reports_due(now, checked):
    """Whether to look for new reports: about every 3 hours, and once after the day's final prices are out.

    Not while the exchange is open, unless it has been a long time: it would hold up the prices for several minutes.
    """
    settled = dt.datetime.combine(now.date(), dt.time(15, 10))
    if checked and trading_day(now.date()) and FIRST <= now.time() < SHUT:
        return now - checked >= dt.timedelta(hours=8)
    return checked is None or now - checked >= REPORTS or trading_day(now.date()) and checked < settled <= now


def next_run(now, as_of=None):
    """When the next update should start, or None to leave it to the timers. `as_of` is the time of the latest prices."""
    at = lambda time: dt.datetime.combine(now.date(), time)
    if not trading_day(now.date()) or now >= at(SETTLED):
        return None
    if now < at(FIRST):
        return at(FIRST) if at(FIRST) - now <= AHEAD else None
    if now >= at(dt.time(11, 0)) and as_of and as_of.date() != now.date():
        return None  # an hour after the usual opening there are still no prices for today: a holiday
    if now >= at(SHUT):
        return at(SETTLED)
    return now.replace(minute=now.minute - now.minute % STEP, second=0, microsecond=0) + dt.timedelta(minutes=STEP)


def _moment(path, key):
    try:
        return dt.datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))[key])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def main():
    event, auto = (sys.argv[1:] + ["", ""])[:2]
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=6)
    asked = event == "push" or event == "workflow_dispatch" and auto != "true"  # someone changed the site or pressed the button
    busy = trading_day(now.date()) and FIRST <= now.time() < SHUT  # then only the pages and prices are renewed, whoever asks
    full = asked and not busy or reports_due(now, _moment(ROOT / "data" / "last_run.json", "checked"))
    then = next_run(now, _moment(ROOT / "site" / "live.json", "asOf")) if os.environ.get("DSE_DATA", "full") == "full" else None
    print(f"prices_only={'false' if full else 'true'}")
    print(f"until={int((then - dt.timedelta(hours=6)).replace(tzinfo=dt.timezone.utc).timestamp()) if then else ''}")


if __name__ == "__main__":
    main()
