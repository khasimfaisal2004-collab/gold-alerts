"""Telegram alert when the 9 EMA crosses the 20 EMA on closed 30M gold candles."""
import json, os, pathlib, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = pathlib.Path("last_signal.txt")

def send(text):
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
    urllib.request.urlopen(url, data, timeout=30).read()

def ema(values, length):
    k, out = 2 / (length + 1), [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out

def candles():
    q = urllib.parse.urlencode({"symbol": "XAU/USD", "interval": "30min", "outputsize": 300,
                                "timezone": "UTC", "order": "ASC", "apikey": os.environ["TWELVE_KEY"]})
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=30) as r:
        data = json.load(r)
    if data.get("status") != "ok":
        raise SystemExit("Data error: " + str(data.get("message")))
    now = datetime.now(timezone.utc)
    rows = []
    for c in data["values"]:
        opened = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        closed = opened + timedelta(minutes=30)
        if closed <= now:  # ignore the candle still forming
            rows.append((closed, float(c["close"])))
    return rows

def main():
    rows = candles()
    closes = [c for _, c in rows]
    fast, slow = ema(closes, 9), ema(closes, 20)

    if os.environ.get("TEST") == "true":
        send(f"Test OK. Last closed gold price {closes[-1]:.2f}, 9 EMA {fast[-1]:.2f}, 20 EMA {slow[-1]:.2f}")

    last_sent = STATE.read_text().strip() if STATE.exists() else ""
    # Look back a few candles so a late or skipped run can still report a cross
    for i in range(len(rows) - 4, len(rows)):
        closed, price = rows[i]
        sell = fast[i - 1] >= slow[i - 1] and fast[i] < slow[i]
        buy = fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]
        stamp = closed.isoformat()
        age = datetime.now(timezone.utc) - closed
        if (sell or buy) and stamp > last_sent and age < timedelta(hours=2):
            send(f"{'SELL' if sell else 'BUY'} cross XAUUSD 30M\nPrice at close: {price:.2f}\n"
                 f"Candle closed {closed:%H:%M} UTC ({int(age.total_seconds() // 60)} min ago)")
            STATE.write_text(stamp)
            last_sent = stamp

main()
