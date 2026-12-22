import os, sys, json, glob, subprocess, time
sys.path.insert(0, os.getcwd())
import numpy as np, requests
from cliponce import judge, reactions, twitch
from cliponce.common import run, ytdlp_base
R = "hilltyler2x/cliponce-worker"
def pcm(f):
    r = subprocess.run(["ffmpeg","-loglevel","error","-i",f,"-ac","1","-ar","4000","-f","s16le","-"],capture_output=True).stdout
    x = np.frombuffer(r, np.int16).astype(float); return x - x.mean()
sh, n = int(os.environ["SHARD"]), 3
if sh == 9:   # where does a viewer clip really sit in the broadcast?
    u = twitch.get("/users", login=["hillty1er"])[0]
    for c in twitch.get("/clips", broadcaster_id=u["id"], first=100):
        if c.get("vod_offset") is None: continue
        o, L = c["vod_offset"], c["duration"]; a = max(0, o - 90)
        try:
            run(ytdlp_base() + ["-f", "worst", "-o", "/tmp/c.mp4", "--force-overwrites", c["url"]], timeout=200)
            run(ytdlp_base() + ["-f", "audio_only/Audio_Only/worst", "--download-sections", f"*{a}-{o+90}", "--force-overwrites", "-o", "/tmp/v.mp4", f"https://www.twitch.tv/videos/{c['video_id']}"], timeout=300)
            x, y = pcm("/tmp/c.mp4"), pcm("/tmp/v.mp4"); N = len(x) + len(y)
            k = np.fft.irfft(np.fft.rfft(y, N) * np.conj(np.fft.rfft(x, N)), N)[:len(y)]
            print("OFF", c["title"], "len", L, "clip starts at offset", round(a + k.argmax() / 4000 - o, 1), "peak", round(k.max() / k.std(), 1), flush=True)
        except Exception as e: print("OFF", c["title"], str(e)[-150:])
    sys.exit()
for s in (0, 1, 3):
    d = f"/tmp/l{s}"; os.makedirs(d, exist_ok=True)
    i = subprocess.run(["gh","api",f"repos/{R}/releases?per_page=30","--jq",f'.[]|select(.name=="lab{s}")|.assets[0].id'],capture_output=True,text=True).stdout.split()[0]
    subprocess.run(f'gh api -H "Accept: application/octet-stream" repos/{R}/releases/assets/{i} | tar x -C {d}', shell=True, check=True)
todo = [(s, r) for s in (0, 1, 3) for r in json.load(open(f"/tmp/l{s}/res.json")) if "v" in r and (s == 0 or r["n"][:2] in (("08","09") if s == 1 else ("02",)))]
for s, r in todo[sh::n]:
    f = f"/tmp/l{s}/{r['n']}.mp4"; L = float(run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",f]).stdout)
    cues = []
    for l in r["said"].split("\n"):
        if l.startswith("["): t, x = l[1:].split("s] ", 1); cues.append((float(t), float(t) + 2, x, []))
    t0 = time.time()
    try:
        v = judge.watch(f, L, cues, reactions.listen(f), r["viewer"]); t1 = time.time()
        c = judge.confirm(f, L, cues, v) if v["score"] >= 5 else None
        ti = judge.title(f, L, cues, v, "Hillty1er", [], r["viewer"]) if c and c["ok"] else None
        print("TUNE", json.dumps({"n": r["n"], "viewer": r["viewer"], "v": v, "c": c, "ti": ti, "t": [round(t1 - t0), round(time.time() - t1)]}), flush=True)
    except Exception as e: print("TUNE-ERR", r["n"], str(e)[-300:], flush=True)
judge.stop()
