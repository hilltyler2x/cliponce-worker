"""Every moment his viewers clipped, plus the car crash, through the real pipeline (watch, second look, title, render)."""
import os, sys, json, subprocess
os.environ.pop("GITHUB_ACTIONS", None)
sys.path.insert(0, os.getcwd())
import own_streams as o
from cliponce import twitch, judge
from cliponce.common import OUT, today
u = twitch.get("/users", login=["hillty1er"])[0]
sh = int(os.environ["SHARD"]); q, rep, todo = [], [], []
T = [(2953000307, 3115, 0), (2953000307, 2998, 0), (2943424733, 3014, "we out"), (2934275468, 1103, 0), (2953000307, 3496, "demi sound"), (2953915125, 715, 0),
     (2953915125, 6740, "thill cant drive"), (2960463375, 4575, "Twin swinging like he fighting fr"), (2939748134, 6621, 0), (2934275468, 7080, 0), (2947282479, 8069, 0), (2939748134, 12339, "Lu said f u"), (2960463375, 1999, "wait wait wait"), (2934275468, 8526, "pedestrian beating thill car"), (2953915125, 8487, 0)]
for vid, a, w in T:
    todo.append((twitch.get("/videos", id=str(vid))[0], {"start": a, "end": a + 36, "at": a + 22, "viewer": w or "", "heard": None}))
print("TODO", len(todo), flush=True)
try:
    for v, c in todo[sh::5]:
        o.candidates = lambda *a, c=c: [c]
        o.scan({"id": "3e0e2f87-lab", "name": "Hillty1er"}, u, v, q, rep)
finally:
    judge.stop(); W = OUT / today() / "own"
    (W / "res.json").write_text(json.dumps({"q": q, "rep": rep}))
    for r in rep: print("REP", json.dumps(r))
    for r in q: print("CLIP", json.dumps(r))
    subprocess.run(f"cd {W} && tar cf /tmp/v{sh}.tar res.json *_tw_*.mp4 *_tw_*.jpg", shell=True)
    print(subprocess.run(f"gh release create ww{sh} --draft --title ww{sh} --notes lab /tmp/v{sh}.tar -R hilltyler2x/cliponce-worker", shell=True, capture_output=True, text=True))
