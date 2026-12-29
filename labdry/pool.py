"""Throwaway: how many clips are there past the first 100, and do any pass? Posts nothing, saves nothing."""
import sys, time, collections, pathlib
sys.path.insert(0, ".")
import page_clips as P
from cliponce import judge, twitch, page_judge, render
from cliponce.common import load, is_blocked, is_secondhand
n, end = int(sys.argv[1]), time.time() + 48 * 60
queue, seen = load("queue.json", []), load("seen.json", {})
cl = twitch.top_clips(72, min_views=30)
new, moments = [], set()
for c in cl:
    m = f"page:{c.get('video_id')}:{int((c.get('vod_offset') or 0) // 60)}" if c.get("video_id") else "page:" + c["id"]
    if "page:" + c["id"] in seen or m in seen or m in moments or "tw:" + c["id"] in seen: continue
    if (c.get("language") or "en")[:2] != "en" or is_blocked(c["title"]) or P.RISKY.search(c["title"]) or c["broadcaster_name"].lower() in P.SKIP_CHANNELS or is_secondhand(c["title"], c["broadcaster_name"]): continue
    moments.add(m); new.append(c)
if n == 0:
    print("POOL all", len(cl), "100th", cl[99]["view_count"], {v: (sum(c["view_count"] >= v for c in cl), sum(c["view_count"] >= v for c in new)) for v in (300, 200, 150, 100, 75, 50, 30)}, flush=True)
    a = {c["created_at"][:10] for c in cl}; print("POOL days", collections.Counter(c["created_at"][:10] for c in new if c["view_count"] >= 100), flush=True)
    new = [c for c in cl if c["id"].startswith("AttractiveExcitedPuppy")] + new
P.recent(queue)
for c in ([new[0]] + new[1::18] if n == 0 else new[n::18]):
    if time.time() > end or c["view_count"] < 60: break
    try:
        f = render.download_section(c["url"], 0, float(c["duration"]), pathlib.Path("out_lab") / c["id"], timeout=240)
        t0 = time.time(); v, cues, t = P.look(f, float(c["duration"]), c["broadcaster_name"], queue, [], c["id"])
        face = render.face_in_panel(f) if False else ""
        print("RES", "PASS" if t else "no", v["score"], v.get("special"), c["view_count"], c["broadcaster_name"], c["url"], "|", v["what_happens"], "|", v["why_not"], "|", t and (t["hook"], t["title"]), round(time.time() - t0), flush=True)
    except Exception as e: print("ERR", c["id"], str(e)[-150:], flush=True)
judge.stop()
