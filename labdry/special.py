"""Throwaway: runs the new third question on clips the page already made. Reads only."""
import json, os, pathlib, subprocess, sys, time
sys.path.insert(0, ".")
from live import transcribe
from cliponce import judge, page_judge
from cliponce.common import load
from page_clips import seconds
todo = [q for q in load("queue.json", []) if (q.get("brand") or "default") == "default" and q.get("picked_by") == "judge" and q.get("url") and "_tw_" in q["id"]]
for k, q in enumerate(todo):
    if k % 9 != int(sys.argv[1]): continue
    f = pathlib.Path("c.mp4"); subprocess.run(["curl", "-sSfL", "-o", str(f), q["url"]], check=True)
    s = time.time(); v = {"what_happens": q["reason"]["proof"], "payoff": q["why"].rsplit(" (", 1)[0]}
    no = page_judge.special(f, seconds(f), transcribe(f), v)
    print("SP", json.dumps({"id": q["id"], "title": q["title"], "no": no, "named": page_judge.named(q["title"], q["creator"]), "sec": round(time.time() - s), **v["special"]}), flush=True)
judge.stop()
