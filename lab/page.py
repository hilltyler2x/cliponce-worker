"""Throwaway: does the page check turn down bad clips and keep good ones? Reads only, posts and saves nothing."""
import base64, json, os, pathlib, subprocess, sys, time
SH, OF = int(sys.argv[1]), int(sys.argv[2])
sys.path.insert(0, ".")
from live import transcribe
from cliponce import judge, page_judge, render, twitch, thumb
from cliponce.common import load, log, is_blocked, is_secondhand
from twitch_autopilot import RISKY
W = pathlib.Path("out/lab"); W.mkdir(parents=True, exist_ok=True)
jobs = [("POSTED", i["id"], i["url"], i["creator"], i["title"]) for i in load("queue.json", []) if (i.get("brand") or "default") == "default" and i.get("url")
        and (i.get("made_at", 0) > 1797350000) ]
jobs.sort(key=lambda j: "Speedy" not in j[1])
n = 0
for c in twitch.top_clips(72):
    t = c.get("title") or ""
    if (c.get("language") or "en")[:2] != "en" or is_blocked(t) or RISKY.search(t) or is_secondhand(t, c["broadcaster_name"]): continue
    jobs.append(("NEW", c["id"], c["url"], c["broadcaster_name"], f"{t} ({c['view_count']} views)")); n += 1
    if n >= 24: break
end = time.time() + 45 * 60
for k, (kind, cid, url, who, t) in enumerate(jobs):
    if k % OF != SH or time.time() > end: continue
    try:
        f = W / f"{k}.mp4"
        if kind == "NEW": f = render.download_section(url, 0, 60, f)
        else: subprocess.run(["curl", "-sSfL", "-o", str(f), url], check=True)
        L = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout)
        cues = transcribe(f); s = time.time(); v = page_judge.watch(f, L, cues)
        ti = page_judge.title(f, L, cues, v, thumb.pretty_name(who)) if v["ok"] else None
        print("RES", json.dumps({"kind": kind, "id": cid, "old": t, "v": v, "title": ti, "sec": round(time.time() - s), "said": " ".join(x[2] for x in cues)[:300]}), flush=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", f"fps={8/L:.4f},scale={170 if kind!='NEW' else 230}:-1,tile=8x1", "-frames:v", "1", "-q:v", "6", "s.jpg"])
        print("SHEET", cid, base64.b64encode(open("s.jpg", "rb").read()).decode(), flush=True)
    except Exception as e: print("ERR", cid, str(e)[-300:], flush=True)
judge.stop()
