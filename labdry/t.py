"""Throwaway: the clips that were lost at the title step."""
import sys, pathlib
sys.path.insert(0, ".")
import page_clips as P
from cliponce import judge, twitch, render
from cliponce.common import load
q = load("queue.json", [])
for i in sys.argv[1:]:
    c = twitch.get("/clips", id=i)[0]
    f = render.download_section(c["url"], 0, float(c["duration"]), pathlib.Path("out_lab") / i, timeout=240)
    v, cues, t = P.look(f, float(c["duration"]), c["broadcaster_name"], q, [], i)
    print("RES", i, v["score"], v.get("special"), v["why_not"], t, flush=True)
judge.stop()
