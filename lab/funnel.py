"""Throwaway: why do GTA 6 clips get skipped, per time window? Reads Twitch only, saves nothing."""
import sys, time, datetime as dt, collections
sys.path.insert(0, ".")
import twitch_autopilot as T
from cliponce import twitch, common
now = time.time()
seen = common.load("seen.json", {})
gid = twitch.game_ids()[0]
def page(h, a=0, pages=3):
    f = lambda x: (dt.datetime.utcnow() - dt.timedelta(hours=x)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, cur = [], None
    for _ in range(pages):
        import requests
        p = dict(game_id=gid, started_at=f(h), ended_at=f(a), first=100, **({"after": cur} if cur else {}))
        j = requests.get(twitch.API + "/clips", headers=twitch._headers(), params=p, timeout=30).json()
        out += j.get("data", []); cur = (j.get("pagination") or {}).get("cursor")
        if not cur: break
    return out
for a, h in ((0, 3), (3, 6), (6, 12), (12, 24), (24, 36), (36, 60), (60, 84)):
    c = collections.Counter(); ok = []
    cl = page(h, a)
    for x in cl:
        x["age"] = max(.25, (now - dt.datetime.strptime(x["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()) / 3600)
        v, who, t = x["view_count"], x["broadcaster_name"], x["title"]
        r = "lang " if not (x["language"] or "en").startswith("en") else "views<150" if v < 150 else \
            "blocked/risky/secondhand" if common.is_blocked(t) or T.RISKY.search(t) or common.is_secondhand(t, who) else \
            "already used" if "tw:" + x["id"] in seen else "vph<60" if v / x["age"] < 60 else "PASS"
        c[r] += 1
        if r in ("PASS", "vph<60"): ok.append((v, round(x["age"], 1), who, t[:70], r, x["duration"], x.get("vod_offset") is not None))
    print(f"== {a}-{h}h ago: {len(cl)} clips", dict(c))
    for o in sorted(ok, reverse=True)[:14]: print("   ", o)
