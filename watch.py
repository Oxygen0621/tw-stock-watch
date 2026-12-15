#!/usr/bin/env python3
"""00878 intraday band watcher, one poll per run (GitHub Actions). stdlib only."""
import json, os, sys, math, datetime, urllib.request
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Taipei")
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
UA = {"User-Agent": "Mozilla/5.0"}
THR, MAXN = 1.5, 6
OPEN, CLOSE = datetime.time(9, 0), datetime.time(13, 35)
UP, DOWN, FLAT = 0xC62828, 0x1B7A3A, 0x374151

def log(m): print(f"[{datetime.datetime.now(TZ):%H:%M:%S}] {m}", flush=True)
def get(url): return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10).read())
def num(s):
    try:
        v = float(s); return v if v > 0 else None
    except (TypeError, ValueError): return None

def quote_mis():
    r = get("https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_00878.tw|tse_t00.tw&json=1&delay=0")
    out = {}
    for x in r["msgArray"]:
        p = num(x.get("z")) or num((x.get("b") or "").split("_")[0])
        out[x["c"]] = dict(price=p, prev=num(x.get("y")), date=x.get("d"), time=(x.get("t") or "")[:5])
    s, i = out["00878"], out["t00"]
    if not (s["price"] and s["prev"] and i["price"] and i["prev"]): raise ValueError("MIS incomplete")
    return s, i

def quote_yahoo(sym):
    r = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=1mo")["chart"]["result"][0]
    m = r["meta"]; t = datetime.datetime.fromtimestamp(m["regularMarketTime"], TZ); d = t.strftime("%Y%m%d")
    bars = [(datetime.datetime.fromtimestamp(ts, TZ).strftime("%Y%m%d"), c)
            for ts, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []) if c]
    prev = next((c for bd, c in reversed(bars) if bd < d), None)
    if prev is None: raise ValueError("no prior bar")
    return dict(price=m["regularMarketPrice"], prev=prev, date=d, time=t.strftime("%H:%M"))

def quote():
    try: return quote_mis()
    except Exception as e:
        log(f"MIS failed: {type(e).__name__}, fallback Yahoo")
        return quote_yahoo("00878.TW"), quote_yahoo("%5ETWII")

def band_of(pct):
    k = math.floor(abs(pct) / THR + 1e-9)
    return None if k < 1 else round(math.copysign(k * THR, pct), 4)

def evaluate(st, today, pct):
    if st.get("date") != today:
        st.clear(); st.update(date=today, bands=[], alerts=0)
    b = band_of(pct)
    if b is None or b in st["bands"] or st["alerts"] >= MAXN: return None
    for j in range(1, round(abs(b) / THR) + 1):
        v = round(math.copysign(j * THR, b), 4)
        if v not in st["bands"]: st["bands"].append(v)
    st["alerts"] += 1
    return b

def sg(v): return f"{v:+.2f}".replace("-", "−")

def embed(p):
    pct = p["pct"]; color = UP if pct > 0 else DOWN if pct < 0 else FLAT
    arrow = "📈" if pct > 0 else "📉" if pct < 0 else "➖"
    prev = p["taiex_prev"]
    return {"title": f"{arrow} 00878", "url": "https://tw.stock.yahoo.com/quote/00878.TW", "color": color,
            "description": f"## {p['price']:.2f}\n{sg(p['change'])} 元（{sg(pct)}%），昨收 {p['prev_close']:.2f}",
            "fields": [{"name": "加權指數", "inline": False,
                        "value": f"{sg(p['taiex'] - prev)} 點（{sg(p['taiex_pct'])}%），現 {p['taiex']:,.2f}"}]}

def send(e):
    tok = os.environ["DISCORD_BOT_TOKEN"].strip(); cid = os.environ["DISCORD_CHANNEL_ID"].strip()
    req = urllib.request.Request(f"https://discord.com/api/v10/channels/{cid}/messages",
        data=json.dumps({"embeds": [e]}).encode(), method="POST",
        headers={"Authorization": "Bot " + tok, "Content-Type": "application/json",
                 "User-Agent": "DiscordBot (https://grokbot.local, 1.0) liuqi"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r: return r.status
    except urllib.error.HTTPError as ex: return ex.code

def main():
    a = sys.argv[1:]; dry = "--dry-run" in a; anytime = "--anytime" in a
    fake = float(a[a.index("--fake-pct") + 1]) if "--fake-pct" in a else None
    t = datetime.datetime.now(TZ); today = t.strftime("%Y%m%d")
    if not anytime and not (t.weekday() < 5 and OPEN <= t.time() <= CLOSE):
        log("outside trading hours, no-op"); return
    s, i = quote()
    log(f"quote 00878 {s['price']} prev {s['prev']} date {s['date']} time {s['time']}; TAIEX {i['price']}")
    if s["date"] != today and not anytime:
        log("quote date != today (holiday / stale), no-op"); return
    st = {}
    try: st = json.load(open(STATE, encoding="utf-8"))
    except Exception: pass
    pin = st.get("pin") if st.get("date") == today else None
    if not pin: pin = dict(s=s["prev"], i=i["prev"])
    if abs(s["prev"] - pin["s"]) / pin["s"] > 0.002 or abs(i["prev"] - pin["i"]) / pin["i"] > 0.002:
        log("prev mismatch, using pinned"); s["prev"], i["prev"] = pin["s"], pin["i"]
    ch = s["price"] - s["prev"]; pct = ch / s["prev"] * 100
    if fake is not None: pct = fake
    ipct = (i["price"] - i["prev"]) / i["prev"] * 100
    old = json.dumps(st, sort_keys=True)
    b = evaluate(st, today, pct); st["pin"] = pin
    if b is None:
        log(f"ok 00878 {s['price']:.2f} {pct:+.2f}% TAIEX {ipct:+.2f}% (no new band)")
    else:
        p = dict(price=s["price"], change=ch, pct=pct, prev_close=s["prev"], taiex=i["price"], taiex_pct=ipct, taiex_prev=i["prev"])
        log(f"ALERT band {b:+} 00878 {s['price']:.2f} {pct:+.2f}%")
        if dry: log("dry-run: embed would be " + json.dumps(embed(p), ensure_ascii=False)); return
        code = send(embed(p)); log(f"Discord status {code}")
        if code not in (200, 201):
            log("send failed; state not saved so next run retries"); sys.exit(1)
    if not dry and json.dumps(st, sort_keys=True) != old:
        json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1); log("state updated")

main()
