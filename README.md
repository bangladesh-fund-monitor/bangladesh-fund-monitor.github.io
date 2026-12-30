# Bangladesh Fund Monitor

A website that shows what 30 Bangladeshi mutual funds hold, buy and sell. It updates itself.

**How it works**

1. Every 3 hours, a job looks at each fund manager's website for new quarterly portfolio statements.
2. It reads them, including scanned ones, then checks each one: the rows must add up to the totals printed in the report, the whole fund must come to the report's own grand total, and every share must agree with the official DSE closing price that day. A report that fails, or cannot be checked because the closing prices are missing, is held back, and the site says so. Once a day it also looks for reports a manager has corrected or replaced.
3. When the exchange's price pages can be read, it refreshes share prices and the DSEX about every 5 minutes while the exchange is open.
4. The pages are rebuilt and published.

**Unit prices and returns**

With each report check, the site also collects the unit price (net asset value) that 29 of the 30 funds publish (`pipeline/nav.py`). ICL INCTL Shariah Fund publishes none, and Shahjalal shows only its latest price, so that history is built up here from 29 December 2026.

Returns count dividends as put back into the fund (`pipeline/returns.py`). VIPB, EDGE and Ekush publish a running figure with dividends, which is used. For the others each dividend is listed in `data/dividends.json` with the document that proves it. When a price falls much more than the market and no dividend explains it, the returns that reach back before that day are held back. The site then looks for the reason itself: it accepts a dividend only if the fall fits either the manager's own running figure (Shanta, CWT, LankaBangla) or a new dividend notice (IDLC, Shahjalal, LankaBangla). For ICL, UCB and Investit a new dividend has to be added to `data/dividends.json` by hand.

The exchange's index archive goes back two years. Older DSEX closes in `data/dsex.json` (weekly, from November 2016 to December 2024) are those LankaBangla prints beside its unit prices; they equal the exchange's on all 310 days both have.

GitHub starts timed jobs late, or skips some, when it is busy. So each run works out what is due (`pipeline/clock.py`), and while the exchange is open each run starts the next one. The timers in `update.yml` start the day (whichever runs in the 3½ hours before the opening waits for it), and take over if that chain is broken. To start an update by hand, open the Actions tab, choose "Update the site" and press "Run workflow".

A new quarter appears once 27 of the 30 funds have reported, or 75 days after the quarter ends.

**Share prices**

Prices are read from the exchange's older site, which moved to old.dse.com.bd on 29 December 2026. The reader names itself as a program and does not pretend to be a browser. Since the move the site has had some faults, and the reader allows for them:

- Its servers do not agree: one is stuck on 10 November 2025, and in the morning another still has the day before. The newest pages are used, and only when both price pages carry the same date and that date is not older than what is already known. Otherwise the last good prices stay, with their date and time.
- It is slow, and often answers with an error, when trading is busy. So after one full reading in the morning, prices during the day come from its home page alone, which carries the index and every share traded so far. An update gives up after 4 minutes and the next one tries again. New reports are not looked for while the exchange is open.
- Its open/closed label runs 6 hours late, so that is worked out from Dhaka time.
- Its closing price archive is slow, so closing prices are saved each evening in the last days of a quarter.

The newer site (www.dse.com.bd) answers some automated readers with "automated access to this site is not permitted", so it is not used.

The site shows share prices and the DSEX from the Dhaka Stock Exchange, for non-commercial use. DSE's copyright page asks for its written permission before its content is shown on another website. If it ever objects, one setting removes the prices: in Settings → Secrets and variables → Actions → Variables, add `DSE_DATA` with the value `limited`. The site then shows fund data and month-end index values only.

**Folders**

| Folder | What is in it |
|---|---|
| `site/` | The website (`index.html`, `style.css`, `app.js`) |
| `pipeline/` | Finding, reading and checking the reports |
| `data/` | Everything read so far |
| `tests/` | Checks that run before each report check |
| `.github/workflows/` | The schedule |

**Use it on your PC**

Double-click `Start Bangladesh Fund Monitor.bat` (needs Python 3.13). It opens the site and keeps it current: prices every 30 seconds while the market is open, new reports every 3 hours.

**If something stops updating:** open the Actions tab on GitHub and read the latest "Update the site" run. If there are none from today, press "Run workflow" there. `data/last_run.json` lists any report that was held and why. When a manager redesigns their website, the fix is usually in `pipeline/funds.py` (the page address) or `pipeline/sources.py` (how links are found).

**To add a fund:** add one line to `pipeline/funds.py`.

Figures come from reports published by the fund managers and from the Dhaka Stock Exchange. For learning only, not investment advice.
