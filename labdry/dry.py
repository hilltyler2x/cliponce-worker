"""Throwaway: runs page_clips.py for real but posts, uploads and pushes nothing. Prints what it made."""
import base64, os, subprocess, sys
sys.path.insert(0, ".")
os.environ.pop("GITHUB_ACTIONS", None)
import page_clips as p
from cliponce.common import CONFIG, load, save
p.push_state = lambda *a: None
CONFIG["page_minutes"], CONFIG["page_stock"] = 60, 3
q = load("queue.json", [])
pc = [x for x in q if x.get("from_pc") and x.get("url")][-2:]
for x in pc: x["needs_watch"] = True; x.pop("picked_by", None)
old = {x["id"] for x in q}
save("queue.json", q)
p.main()
for x in load("queue.json", []):
    if x["id"] in {y["id"] for y in pc} or x["id"] not in old:
        print("ITEM", {k: x.get(k) for k in ("id", "needs_watch", "held", "title", "hook", "desc", "caption", "why", "source", "start", "end")}, flush=True)
for f in sorted(p.OUT.glob("*/page/*.mp4")):
    if f.stem.endswith(("_vod", "_cut")): continue
    L = p.seconds(f)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", f"fps={12/L:.4f},scale=300:-1,tile=6x2", "-frames:v", "1", "-q:v", "5", "s.jpg"])
    print("SHEET", f.stem, round(L, 1), base64.b64encode(open("s.jpg", "rb").read()).decode(), flush=True)
