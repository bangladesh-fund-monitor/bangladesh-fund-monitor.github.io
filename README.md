# Bangladesh Fund Monitor

A website that shows what 30 Bangladeshi mutual funds hold, buy and sell. It updates itself.

**How it works**

1. Every 3 hours, a job looks at each fund manager's website for new quarterly portfolio statements.
2. It reads them, including scanned ones, then checks each one twice: the rows must add up to the totals printed in the report, and every share must agree with the official DSE closing price that day. A report that fails, or cannot be checked because the closing prices are missing, is held back, and the site says so.
3. When the exchange's price pages can be read, it refreshes share prices and the DSEX every 5 minutes while the exchange is open. The optional relay in `relay/` brings this under a minute.
4. The pages are rebuilt and published.

A new quarter appears once 27 of the 30 funds have reported, or 75 days after the quarter ends.

**Share prices**

On 29 December 2026 the exchange's older site (old.dsebd.org), which prices are read from, began serving an expired security certificate, so prices are missing until that is repaired. The certificate check must stay on. The newer site (www.dse.com.bd) carries the same figures, but it answers some automated readers with "automated access to this site is not permitted" and its terms ask for written permission, so it is not used unless the exchange agrees.

The site shows share prices and the DSEX from the Dhaka Stock Exchange, for non-commercial use. DSE's copyright page asks for its written permission before its content is shown on another website. If it ever objects, one setting removes the prices: in Settings → Secrets and variables → Actions → Variables, add `DSE_DATA` with the value `limited`. The site then shows fund data and month-end index values only.

**Folders**

| Folder | What is in it |
|---|---|
| `site/` | The website (`index.html`, `style.css`, `app.js`) |
| `pipeline/` | Finding, reading and checking the reports |
| `data/` | Everything read so far |
| `relay/` | Optional: brings price delay under a minute |
| `tests/` | Checks that run before each report check |
| `.github/workflows/` | The schedule |

**Use it on your PC**

Double-click `Start Bangladesh Fund Monitor.bat` (needs Python 3.13). It opens the site and keeps it current: prices every 30 seconds while the market is open, new reports every 3 hours.

**If something stops updating:** open the Actions tab on GitHub and read the latest "Update the site" run. `data/last_run.json` lists any report that was held and why. When a manager redesigns their website, the fix is usually in `pipeline/funds.py` (the page address) or `pipeline/sources.py` (how links are found).

**To add a fund:** add one line to `pipeline/funds.py`.

Figures come from reports published by the fund managers and from the Dhaka Stock Exchange. For learning only, not investment advice.
