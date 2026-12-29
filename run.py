"""Run Bangladesh Fund Monitor on this computer, always up to date. Start it with "Start Bangladesh Fund Monitor.bat".

Prices: every 30 seconds while the exchange is open, every 10 minutes otherwise.
Fund reports: checked when it starts, then every 3 hours.
"""
import datetime as dt
import functools
import http.server
import subprocess
import sys
import threading
import time
import webbrowser

from pipeline import live
from pipeline.cache import ROOT

PORT = 8770


def say(text):
    print(f"{dt.datetime.now():%H:%M:%S}  {text}", flush=True)


def prices():
    while True:
        wait = 600
        try:
            result, _ = live.refresh()
            say(f"DSEX {result['dsex']['value']:,.2f} ({result['dsex']['pct']:+.2f}%), market {'open' if result['open'] else 'closed'}, exchange time {result['label']}")
            wait = 30 if result["open"] else 600
        except Exception as exc:
            say(f"Prices not available just now: {exc}")
            wait = 60
        # be ready for the opening bell: Sunday to Thursday from 9:55 in Dhaka
        now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=6)
        if now.weekday() in (6, 0, 1, 2, 3) and dt.time(9, 55) <= now.time() <= dt.time(14, 45):
            wait = min(wait, 30)
        time.sleep(wait)


def reports():
    while True:
        say("Checking the fund managers for new reports...")
        done = subprocess.run([sys.executable, "-m", "pipeline.build"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        say("Reports are up to date." if done.returncode == 0 else "The report check did not finish: " + (done.stderr.strip().splitlines() or ["unknown reason"])[-1])
        time.sleep(3 * 3600)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Quiet, directory=str(ROOT / "site")))
    for job in (prices, reports):
        threading.Thread(target=job, daemon=True).start()
    say(f"Bangladesh Fund Monitor is running at http://localhost:{PORT}  (close this window to stop)")
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://localhost:{PORT}")
    server.serve_forever()
