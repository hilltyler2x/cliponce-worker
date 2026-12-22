"""Practice run of own_streams on one broadcast: nothing is queued or hosted."""
import os, sys, json, subprocess
os.environ.pop("GITHUB_ACTIONS", None)
sys.path.insert(0, os.getcwd())
import own_streams as o
from cliponce import twitch, judge
from cliponce.common import OUT, today
u = twitch.get("/users", login=["hillty1er"])[0]
v = twitch.get("/videos", id=os.environ["VOD"])[0]
q, rep = [], []
try:
    print("MADE", o.scan({"id": "3e0e2f87-lab", "name": "Hillty1er"}, u, v, q, rep))
finally:
    judge.stop()
    W = OUT / today() / "own"
    (W / "res.json").write_text(json.dumps({"q": q, "rep": rep}))
    for r in rep: print("REP", json.dumps(r))
    for r in q: print("CLIP", json.dumps(r))
    keep = [f"{r['vod']}_{int(r['start'])}.mp4" for r in rep if r["score"] >= 5]
    subprocess.run(f"cd {W} && tar cf /tmp/dry{v['id']}.tar res.json *_tw_*.mp4 *_tw_*.jpg {' '.join(keep)}", shell=True)
    print(subprocess.run(f"gh release create dryb-{v['id']} --draft --title dryb{v['id']} --notes lab /tmp/dry{v['id']}.tar -R hilltyler2x/cliponce-worker", shell=True, capture_output=True, text=True))
