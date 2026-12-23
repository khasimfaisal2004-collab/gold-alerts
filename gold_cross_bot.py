"""Gold alerts: 1H setups, plus 30M re-entries in the same direction."""
import json, os, pathlib, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = pathlib.Path("last_signal.txt")
MAX_AGE_MIN = 60   # "in play" only if this fresh
MAX_MOVE = 5.0     # and price within this many dollars
KENYA = timedelta(hours=3)

def send(text):
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
    urllib.request.urlopen(url, data, timeout=30).read()

def ema(values, length):
    k, out = 2 / (length + 1), [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out

def candles(interval, size):
    q = urllib.parse.urlencode({"symbol": "XAU/USD", "interval": interval, "outputsize": 300,
                                "timezone": "UTC", "order": "ASC", "apikey": os.environ["TWELVE_KEY"]})
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=30) as r:
        data = json.load(r)
    if data.get("status") != "ok":
        raise SystemExit("Data error: " + str(data.get("message")))
    now = datetime.now(timezone.utc)
    rows = []
    for c in data["values"]:
        opened = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        if opened + size <= now:  # closed candles only
            rows.append((opened + size, float(c["close"])))
    return rows

def analyse(rows):
    """Return (time, price, is_sell_side, just_crossed) for each closed candle."""
    closes = [c for _, c in rows]
    fast, slow = ema(closes, 9), ema(closes, 20)
    return [(rows[i][0], rows[i][1], fast[i] < slow[i], (fast[i] < slow[i]) != (fast[i - 1] < slow[i - 1]))
            for i in range(21, len(rows))]

def find_setups(hour, half):
    events = [(t, p, sell, "SETUP") for t, p, sell, crossed in hour if crossed]
    for t, p, sell, crossed in half:
        if not crossed:
            continue
        past = [h for h in hour if h[0] <= t]  # 1H candles closed by then
        if not past or past[-1][2] != sell:
            continue  # against the 1H direction
        starts = [h[0] for h in past if h[3]]
        if starts and starts[-1] < t:  # the 1H setup came first
            events.append((t, p, sell, "RE-ENTRY"))
    return sorted(events)

def describe(event, hour, half):
    t, price, sell, kind = event
    latest = half[-1][1]
    age = (datetime.now(timezone.utc) - t).total_seconds() / 60
    still = hour[-1][2] == sell and (kind == "SETUP" or half[-1][2] == sell)
    live = still and age <= MAX_AGE_MIN and abs(latest - price) <= MAX_MOVE
    return (f"{'SELL' if sell else 'BUY'} {kind} {'IN PLAY' if live else 'HAS PLAYED'}\n"
            f"Level: {price:.2f}\n"
            f"Time: {t + KENYA:%a %H:%M} Kenya\n"
            f"Price now: {latest:.2f}")

def main():
    hour = analyse(candles("1h", timedelta(hours=1)))
    half = analyse(candles("30min", timedelta(minutes=30)))
    events = find_setups(hour, half)
    now = datetime.now(timezone.utc)

    shown = None  # already included in the status message
    if os.environ.get("TEST") == "true":
        today = [e for e in events if (e[0] + KENYA).date() == (now + KENYA).date()]
        shown = today[-1] if today else None
        send("Gold status\n\n" + (describe(today[-1], hour, half) if today
                                  else f"No setup today. Price {half[-1][1]:.2f}"))

    last_sent = STATE.read_text().strip() if STATE.exists() else ""
    for event in events:
        stamp = event[0].isoformat()
        if stamp > last_sent and now - event[0] < timedelta(hours=2):
            if event != shown:
                send("XAUUSD\n" + describe(event, hour, half))
            STATE.write_text(stamp)
            last_sent = stamp

if __name__ == "__main__":
    main()
