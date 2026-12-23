"""Gold (XAUUSD) Top-Down 4H -> 2H -> 1H Line-Chart Break & Retest alerts."""
import json, os, pathlib, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

STATE = pathlib.Path("last_signal.txt")
SL = 15.0        # 150 pips
TP = 30.0        # 300 pips
SWING_LEN = 2    # bars on each side to define a line-chart swing peak/valley
ZONE_PAD = 2.0   # +/- $ buffer around broken 1H close level (grey box width)
KENYA = timedelta(hours=3)

INTERVAL_DELTA = {
    "1h": timedelta(hours=1),
    "2h": timedelta(hours=2),
    "4h": timedelta(hours=4),
}

def send(text):
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
    urllib.request.urlopen(url, data, timeout=30).read()

def candles(interval="1h", outputsize=200):
    """Returns list of (close_time, high, low, close, open) in ascending UTC order."""
    q = urllib.parse.urlencode({
        "symbol": "XAU/USD",
        "interval": interval,
        "outputsize": outputsize,
        "timezone": "UTC",
        "order": "ASC",
        "apikey": os.environ["TWELVE_KEY"],
    })
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=30) as r:
        data = json.load(r)
    if data.get("status") != "ok":
        raise SystemExit(f"Data error ({interval}): " + str(data.get("message")))
    step = INTERVAL_DELTA[interval]
    rows = []
    for c in data["values"]:
        opened = datetime.strptime(c["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        rows.append((opened + step, float(c["high"]), float(c["low"]), float(c["close"]), float(c["open"])))
    return rows

def find_swings(closes, length=SWING_LEN):
    """Line-chart (close-only) swing highs and swing lows."""
    highs, lows = [], []
    for i in range(length, len(closes) - length):
        window = closes[i - length : i + length + 1]
        if closes[i] == max(window) and closes[i] > closes[i - 1]:
            highs.append((i, closes[i]))
        if closes[i] == min(window) and closes[i] < closes[i - 1]:
            lows.append((i, closes[i]))
    return highs, lows

def latest_breakout(closed_rows, length=SWING_LEN):
    """Returns the most recent close-based breakout: dict with dir ('BUY'/'SELL'), level, bar_idx, time."""
    closes = [r[3] for r in closed_rows]
    highs, lows = find_swings(closes, length)
    if not highs and not lows:
        return None

    last_bo = None
    hi_ptr, lo_ptr = 0, 0
    active_hi, active_lo = None, None

    for i in range(length * 2, len(closed_rows)):
        # Only use swings that are fully confirmed before bar i
        while hi_ptr < len(highs) and highs[hi_ptr][0] + length <= i:
            active_hi = highs[hi_ptr][1]
            hi_ptr += 1
        while lo_ptr < len(lows) and lows[lo_ptr][0] + length <= i:
            active_lo = lows[lo_ptr][1]
            lo_ptr += 1

        c = closes[i]
        prev_c = closes[i - 1]

        if active_hi is not None and prev_c <= active_hi and c > active_hi:
            last_bo = {"dir": "BUY", "level": active_hi, "idx": i, "time": closed_rows[i][0]}
            active_hi = None  # consume level so we don't re-trigger on the same high
        elif active_lo is not None and prev_c >= active_lo and c < active_lo:
            last_bo = {"dir": "SELL", "level": active_lo, "idx": i, "time": closed_rows[i][0]}
            active_lo = None

    return last_bo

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

def news_blocks(releases, now, bo_time):
    today = [t for t, _ in releases or [] if (t.astimezone(timezone.utc) + KENYA).date() == (now + KENYA).date()]
    if not today:
        return False
    return any(t > now for t in today) or bo_time <= max(today)

def detect_setup(now, releases):
    rows_4h = candles("4h", 150)
    rows_2h = candles("2h", 150)
    rows_1h = candles("1h", 200)

    c4 = [r for r in rows_4h if r[0] <= now]
    c2 = [r for r in rows_2h if r[0] <= now]
    c1 = [r for r in rows_1h if r[0] <= now]

    # Step 1: 4H recent breakout sets the bias
    bo4 = latest_breakout(c4)
    if not bo4:
        return None
    bias = bo4["dir"]
    opposite = "SELL" if bias == "BUY" else "BUY"

    # Step 2: 2H recent breakout must be the opposing trap/sweep
    bo2 = latest_breakout(c2)
    if not bo2 or bo2["dir"] != opposite:
        return None

    # Step 3: 1H breakout in the 4H bias direction
    bo1 = latest_breakout(c1)
    if not bo1 or bo1["dir"] != bias:
        return None

    if news_blocks(releases, now, bo1["time"]):
        return None

    # Build the retest zone around the broken 1H line-chart level
    zone_low = bo1["level"] - ZONE_PAD
    zone_high = bo1["level"] + ZONE_PAD
    entry = bo1["level"]

    # Check if any 1H bar after the breakout has tapped back into the zone
    reached = None
    for j in range(bo1["idx"] + 1, len(rows_1h)):
        high, low = rows_1h[j][1], rows_1h[j][2]
        if low <= zone_high and high >= zone_low:
            reached = rows_1h[j][0] - INTERVAL_DELTA["1h"]
            break

    return {
        "dir": bias,
        "bo4_level": bo4["level"],
        "bo2_level": bo2["level"],
        "zone_low": zone_low,
        "zone_high": zone_high,
        "entry": entry,
        "time": bo1["time"],
        "reached": reached,
        "now": rows_1h[-1][3],
    }

def message(s):
    side = s["dir"]
    d = 1 if side == "BUY" else -1
    e = s["entry"]
    if s["reached"] is None:
        title = f"{side} SETUP: WAIT FOR RETEST"
        when = f"1H BO: {s['time'] + KENYA:%a %H:%M} Kenya"
    else:
        title = f"{side} SETUP: RETEST REACHED"
        when = f"Tapped in the {s['reached'] + KENYA:%H:%M} candle (Kenya)"

    return (
        f"XAUUSD (4H->2H->1H Breaker)\n"
        f"{title}\n"
        f"4H BO ({side}): {s['bo4_level']:.2f}\n"
        f"2H Trap: {s['bo2_level']:.2f}\n"
        f"Zone: {s['zone_low']:.2f} - {s['zone_high']:.2f}\n"
        f"Est. Entry: {e:.2f}\n"
        f"SL: {e - d * SL:.2f} (150 pips)\n"
        f"TP: {e + d * TP:.2f} (300 pips)\n"
        f"{when}\n"
        f"Price now: {s['now']:.2f}"
    )

def main():
    now = datetime.now(timezone.utc)
    events = news()
    s = detect_setup(now, events)
    sent = STATE.read_text().split() if STATE.exists() else []

    if events is None:
        note = "\n\nNews check unavailable: look at a calendar"
    else:
        near = [e for e in events if -timedelta(minutes=30) <= e[0] - now <= timedelta(hours=4)]
        note = "\n\nNEWS WARNING\n" + listing(near) if near else ""

    key = None
    if s:
        key = s["time"].isoformat() + ("|entry" if s["reached"] else "|setup")
    fresh = s is not None and now - (s["reached"] or s["time"]) < timedelta(hours=3)

    # Heads-up about an hour before each high-impact US release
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
        if s:
            send("Gold status\n\n" + message(s) + note)
        else:
            send("Gold status\n\nNo 4H->2H->1H setup active." + note)
            return
    elif fresh and key not in sent:
        send(message(s) + note)
    else:
        return

    if key not in sent:
        STATE.write_text("\n".join((sent + [key])[-20:]))

if __name__ == "__main__":
    main()
