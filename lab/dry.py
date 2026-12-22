"""Throwaway practice run of the main brand's picker: renders clips, posts and saves nothing."""
import os, sys, pathlib, subprocess, base64, threading, requests
for k in ("GITHUB_ACTIONS", "GH_TOKEN"): os.environ.pop(k, None)
sys.path.insert(0, ".")
import numpy as np
import twitch_autopilot as T
from cliponce import twitch, render
from cliponce.common import load, CONFIG
T.save = lambda *a, **k: None

def audio(p):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-ac", "1", "-ar", "4000", "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32)
def offsets():
    n = 0
    for c in twitch.top_clips(72):
        if n >= 4: break
        if not c.get("video_id") or c.get("vod_offset") is None or c["vod_offset"] < 100: continue
        try:
            d = pathlib.Path("out/off"); a = max(0, c["vod_offset"] - 70)
            v = audio(render.download_section(f"https://www.twitch.tv/videos/{c['video_id']}", a, a + 140, d / (c["id"][:12] + "_v"), timeout=120))
            k = audio(render.download_section(c["url"], 0, c["duration"], d / (c["id"][:12] + "_c")))
            m = len(v) + len(k); x = np.fft.irfft(np.fft.rfft(v, m) * np.conj(np.fft.rfft(k, m)), m)[:len(v)]
            print("OFFSET", c["id"][:20], "dur", c["duration"], "vod_offset minus real start =", round(c["vod_offset"] - (a + x.argmax() / 4000), 1), "peak", round(float(x.max() / (np.abs(x).mean() + 1)), 1), flush=True); n += 1
        except Exception as e: print("OFFSET failed", str(e)[-150:], flush=True)
th = threading.Thread(target=offsets); th.start()
orig = T.transcribe
def tr(p):
    c = orig(p); print("SAID", pathlib.Path(p).name[:60], "|", " ".join(x[2] for x in c)[:900], flush=True); return c
T.transcribe = tr
CONFIG["fresh_per_run"] = 4; CONFIG["proven_tries"] = 11; CONFIG["proven_stock"] = 99
q = load("queue.json", []); n = len(q)
T.run_brand({"id": "default", "legacy": True, "name": "DailyGTA6Info"}, load("seen.json", {}), q)
th.join()
for i in q[n:]:
    print("CLIP", i["id"], "|", i["score"], "|", i["title"], "|", i["hook"], "|", i["desc"], "|", i["why"], "|", i["viral"], i["viral_why"], round(i["end"] - i["start"]))
    f = next(pathlib.Path("out").rglob(i["id"] + ".mp4"), None)
    if f:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", "fps=1/3,scale=200:-1,tile=8x1", "-frames:v", "1", "-q:v", "6", "s.jpg"])
        print("SHEET", i["id"], base64.b64encode(open("s.jpg", "rb").read()).decode())
