"""Gold alerts from 1H candles: setup, estimated entry, stop loss and target."""
import json, os, pathlib, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = pathlib.Path("last_signal.txt")
SL = 15.0     # 150 pips
TP = 30.0     # 300 pips
NEAR = 1.0    # "close enough" to the entry line (10 pips)
ENGULF_BARS = 2  # engulfing candle may be this many candles before or after the cross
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
    """(close time, high, low, close, open); the last one may still be forming."""
    q = urllib.parse.urlencode({"symbol": "XAU/USD", "interval": "1h", "outputsize": 300,
                                "timezone": "UTC", "order": "ASC", "apikey": os.environ["TWELVE_KEY"]})
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=30) as r:
        data = json.load(r)
    if data.get("status") != "ok":
        raise SystemExit("Data error: " + str(data.get("message")))
    rows = []
    for c in data["values"]:
        opened = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        rows.append((opened + HOUR, float(c["high"]), float(c["low"]), float(c["close"]), float(c["open"])))
    return rows

def engulfing(prev, cur, sell):
    """Strong candle in the setup direction: bigger body than the one before,
    closing beyond that candle's low (sell) or high (buy)."""
    high, low = prev[1], prev[2]
    o, c = cur[4], cur[3]
    bigger = abs(c - o) > abs(prev[3] - prev[4])
    if sell:
        return c < o and bigger and c < low
    return c > o and bigger and c > high

def news_blocks(releases, now, cross_time):
    """On a news day: nothing before the release, and the cross must come after it."""
    today = [t for t, _ in releases or [] if (t.astimezone(timezone.utc) + KENYA).date() == (now + KENYA).date()]
    if not today:
        return False
    return any(t > now for t in today) or cross_time <= max(today)

def latest_setup(rows, now, releases):
    closed = [r for r in rows if r[0] <= now]
    closes = [r[3] for r in closed]
    fast, slow = ema(closes, 9), ema(closes, 20)
    for i in range(len(closed) - 1, 20, -1):  # newest cross
        sell = fast[i] < slow[i]
        if sell != (fast[i - 1] < slow[i - 1]):
            break
    else:
        return None
    if news_blocks(releases, now, closed[i][0]):
        return None
    near = [k for k in range(i - ENGULF_BARS, min(i + ENGULF_BARS + 1, len(closed)))
            if engulfing(closed[k - 1], closed[k], sell)
            and not news_blocks(releases, now, closed[k][0])]  # news days: it must come after the release too
    if not near:
        return None
    start = i if near[0] <= i else near[0]  # candle where both conditions are met
    setup = {"time": closed[start][0], "sell": sell, "entry": fast[-1], "reached": None, "now": rows[-1][3]}
    for j in range(start + 1, len(rows)):  # first pullback to the 9 EMA after the cross
        level = fast[j - 1]
        high, low = rows[j][1], rows[j][2]
        if (high >= level - NEAR) if sell else (low <= level + NEAR):
            setup["reached"], setup["entry"] = rows[j][0] - HOUR, level
            break
    return setup

def news():
    """High-impact US releases this week; None if the calendar can't be read."""
    req = urllib.request.Request("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return [(datetime.fromisoformat(e["date"]), e["title"]) for e in json.load(r)
                    if e["country"] == "USD" and e["impact"] == "High"]
    except Exception as err:
        print("News error:", err)
        return None

def listing(events):
    return "\n".join(f"{t.astimezone(timezone.utc) + KENYA:%H:%M} Kenya: {name}" for t, name in events)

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
    events = news()
    s = latest_setup(candles(), now, events)
    sent = STATE.read_text().split() if STATE.exists() else []

    if events is None:
        note = "\n\nNews check unavailable: look at a calendar"
    else:
        near = [e for e in events if -timedelta(minutes=30) <= e[0] - now <= timedelta(hours=4)]
        note = "\n\nNEWS WARNING\n" + listing(near) if near else ""

    key = None
    if s:
        key = s["time"].isoformat() + ("|entry" if s["reached"] else "|setup")
    fresh = s is not None and now - (s["reached"] or s["time"]) < timedelta(hours=2)

    # heads-up about an hour before each release
    soon = [e for e in events or [] if timedelta() < e[0] - now <= timedelta(minutes=65)]
    for e in soon:
        tag = "news|" + e[0].astimezone(timezone.utc).isoformat()
        if tag not in sent:
            send("NEWS COMING\n" + listing([x for x in soon if x[0] == e[0]]) + "\nAvoid new entries around it.")
            sent.append(tag)
            STATE.write_text("\n".join(sent[-20:]))

    if os.environ.get("TEST") == "true":
        today = [e for e in events or [] if (e[0].astimezone(timezone.utc) + KENYA).date() == (now + KENYA).date()]
        if events is not None:
            note = "\n\nHigh-impact US news today:\n" + (listing(today) or "None")
        if s and (s["time"] + KENYA).date() == (now + KENYA).date():
            send("Gold status\n\n" + message(s) + note)
        else:
            send("Gold status\n\nNo setup today." + note)
            return
    elif fresh and key not in sent:
        send(message(s) + note)
    else:
        return

    if key not in sent:
        STATE.write_text("\n".join((sent + [key])[-20:]))

if __name__ == "__main__":
    main()
