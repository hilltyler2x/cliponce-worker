"""Throwaway: runs page_clips.py on one clip but posts, uploads and pushes nothing."""
import base64, os, subprocess, sys
sys.path.insert(0, ".")
os.environ.pop("GITHUB_ACTIONS", None)
import page_clips as p
from cliponce.common import CONFIG, save
WANT = ["ProudHomely", "AdorableElated", "BumblingDark", "CrackyDarling", "SpeedyDirty", "ColorfulTalented", "KawaiiTriangular"][int(sys.argv[1])]
p.push_state = lambda *a: None
CONFIG["page_minutes"], CONFIG["page_stock"] = 40, 99
top = p.twitch.top_clips
p.twitch.top_clips = lambda h: [c for c in top(96) if c["id"].startswith(WANT)]
save("queue.json", []); save("seen.json", {})
p.main()
for x in p.load("queue.json", []):
    print("ITEM", {k: x.get(k) for k in ("id", "title", "hook", "desc", "why", "source", "start", "end")}, flush=True)
for f in sorted(p.OUT.glob("*/page/*.mp4")):
    if f.stem.endswith(("_vod", "_cut", "_wide", "_out")): continue
    L = p.seconds(f)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", f"fps={12/L:.4f},scale=300:-1,tile=6x2", "-frames:v", "1", "-q:v", "5", "s.jpg"])
    print("SHEET", f.stem, round(L, 1), base64.b64encode(open("s.jpg", "rb").read()).decode(), flush=True)
