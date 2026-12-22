"""Every moment his viewers clipped, plus the car crash, through the real pipeline (watch, second look, title, render)."""
import os, sys, json, subprocess
os.environ.pop("GITHUB_ACTIONS", None)
sys.path.insert(0, os.getcwd())
import own_streams as o
from cliponce import twitch, judge
from cliponce.common import OUT, today
u = twitch.get("/users", login=["hillty1er"])[0]
sh = int(os.environ["SHARD"]); q, rep, todo = [], [], []
for v in twitch.get("/videos", user_id=u["id"], type="archive", first=60):
    try: m = o.viewer_moments(v, u["id"])
    except Exception as e: print("ERR", v["id"], e); m = []
    if v["id"] == "2953915125": m.append({"start": 715, "end": 751, "at": 737, "viewer": "", "heard": None})
    todo += [(v, c) for c in m]
print("TODO", len(todo), flush=True)
try:
    for v, c in todo[sh::4]:
        o.candidates = lambda *a, c=c: [c]
        o.scan({"id": "3e0e2f87-lab", "name": "Hillty1er"}, u, v, q, rep)
finally:
    judge.stop(); W = OUT / today() / "own"
    (W / "res.json").write_text(json.dumps({"q": q, "rep": rep}))
    for r in rep: print("REP", json.dumps(r))
    for r in q: print("CLIP", json.dumps(r))
    subprocess.run(f"cd {W} && tar cf /tmp/v{sh}.tar res.json *_tw_*.mp4 *_tw_*.jpg", shell=True)
    print(subprocess.run(f"gh release create vv{sh} --draft --title vv{sh} --notes lab /tmp/v{sh}.tar -R hilltyler2x/cliponce-worker", shell=True, capture_output=True, text=True))
