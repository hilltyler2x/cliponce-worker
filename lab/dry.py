"""Throwaway practice run of the main brand's picker: renders clips, posts and saves nothing."""
import os, sys, shutil, pathlib
for k in ("GITHUB_ACTIONS", "GH_TOKEN"): os.environ.pop(k, None)
sys.path.insert(0, ".")
import twitch_autopilot as T
from cliponce.common import load, CONFIG
T.save = lambda *a, **k: None
CONFIG["fresh_per_run"] = 6; CONFIG["proven_tries"] = 12; CONFIG["proven_stock"] = 99
q = load("queue.json", []); n = len(q)
T.run_brand({"id": "default", "legacy": True, "name": "DailyGTA6Info"}, load("seen.json", {}), q)
os.makedirs("dry", exist_ok=True)
for i in q[n:]:
    print("CLIP", i["id"], "|", i["score"], "|", i["title"], "|", i["hook"], "|", i["desc"], "|", i["why"], "|", i["viral"], round(i["end"] - i["start"]))
    f = next(pathlib.Path("out").rglob(i["id"] + ".mp4"), None)
    if f: shutil.copy(f, "dry/")
