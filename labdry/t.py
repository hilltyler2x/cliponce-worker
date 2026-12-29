"""Throwaway: does the cut keep the lead-up, and do the titles fit the cut?"""
import sys, pathlib
sys.path.insert(0, ".")
import page_clips as P
from cliponce import judge, twitch, render
from cliponce.common import load
q = load("queue.json", [])
for i in sys.argv[1:]:
    c = twitch.get("/clips", id=i)[0]
    d = float(c["duration"]); f = render.download_section(c["url"], 0, d, pathlib.Path("out_lab") / i, timeout=240)
    v, cues, t = P.look(f, d, c["broadcaster_name"], q, [], i)
    s = v.get("second_look") or {}
    print("RES", i[:20], "len", d, "setup", v.get("setup_second"), "payoff", v.get("payoff_second"), "second look", s.get("first_second"), s.get("last_second"), "CUT", P.trim(d, v) if s else "", v["score"], v.get("special"), v["why_not"], "|", v["what_happens"], "|", t and (t["hook"], t["title"], t["take"]), flush=True)
judge.stop()
