"""Gold alerts from 1H candles: setup, estimated entry, stop loss and target."""
import json, os, pathlib, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = pathlib.Path("last_signal.txt")
SL = 15.0     # 150 pips
TP = 30.0     # 300 pips
NEAR = 1.0    # "close enough" to the entry line (10 pips)
KENYA = timedelta(hours=3)
HOUR = timedelta(hours=1)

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
    """(close time, high, low, close); the last one may still be forming."""
    q = urllib.parse.urlencode({"symbol": "XAU/USD", "interval": "1h", "outputsize": 300,
                                "timezone": "UTC", "order": "ASC", "apikey": os.environ["TWELVE_KEY"]})
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=30) as r:
        data = json.load(r)
    if data.get("status") != "ok":
        raise SystemExit("Data error: " + str(data.get("message")))
    rows = []
    for c in data["values"]:
        opened = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        rows.append((opened + HOUR, float(c["high"]), float(c["low"]), float(c["close"])))
    return rows

def latest_setup(rows, now):
    closed = [r for r in rows if r[0] <= now]
    closes = [r[3] for r in closed]
    fast, slow = ema(closes, 9), ema(closes, 20)
    for i in range(len(closed) - 1, 20, -1):  # newest cross
        sell = fast[i] < slow[i]
        if sell != (fast[i - 1] < slow[i - 1]):
            break
    else:
        return None
    setup = {"time": closed[i][0], "sell": sell, "entry": fast[-1], "reached": None, "now": rows[-1][3]}
    for j in range(i + 1, len(rows)):  # first pullback to the 9 EMA after the cross
        level = fast[j - 1]
        _, high, low, _ = rows[j]
        if (high >= level - NEAR) if sell else (low <= level + NEAR):
            setup["reached"], setup["entry"] = rows[j][0] - HOUR, level
            break
    return setup

def message(s):
    side = "SELL" if s["sell"] else "BUY"
    d = -1 if s["sell"] else 1
    if s["reached"] is None:
        title = f"{side} SETUP: WAIT FOR ENTRY"
        when = f"Setup: {s['time'] + KENYA:%a %H:%M} Kenya"
    else:
        title = f"{side} SETUP: ENTRY REACHED"
        when = f"Reached in the {s['reached'] + KENYA:%H:%M} candle (Kenya)"
    e = s["entry"]
    return (f"XAUUSD\n{title}\nEntry about: {e:.2f}\nSL: {e - d * SL:.2f}\nTP: {e + d * TP:.2f}\n"
            f"{when}\nPrice now: {s['now']:.2f}")

def main():
    now = datetime.now(timezone.utc)
    s = latest_setup(candles(), now)
    sent = STATE.read_text().split() if STATE.exists() else []

    key = None
    if s:
        key = s["time"].isoformat() + ("|entry" if s["reached"] else "|setup")
    fresh = s is not None and now - (s["reached"] or s["time"]) < timedelta(hours=2)

    if os.environ.get("TEST") == "true":
        if s and (s["time"] + KENYA).date() == (now + KENYA).date():
            send("Gold status\n\n" + message(s))
        else:
            send("Gold status\n\nNo setup today.")
            return
    elif fresh and key not in sent:
        send(message(s))
    else:
        return

    if key not in sent:
        STATE.write_text("\n".join((sent + [key])[-10:]))

if __name__ == "__main__":
    main()
