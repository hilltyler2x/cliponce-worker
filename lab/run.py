import sys, os, json, requests, subprocess, time
sys.path.insert(0, os.getcwd())
from pathlib import Path
from cliponce import twitch, reactions, judge, render
from cliponce.common import run, ytdlp_base, log
from live import transcribe
W = Path("out/lab"); W.mkdir(parents=True, exist_ok=True)
sh = lambda c: subprocess.run(c, shell=True, capture_output=True, text=True)
u = twitch.get("/users", login=["hillty1er"])[0]
jobs = []
for c in twitch.get("/clips", broadcaster_id=u["id"], first=100):
    if c.get("vod_offset") is not None:
        jobs.append(("viewer", c["video_id"], max(0, c["vod_offset"] - 6), c["duration"] + 10, c["title"], None))
jobs += [("bad", "2954824254", 3249, 38, "", None), ("bad", "2949064957", 11414, 38, "", None),
         ("bad", "2936532118", 18259, 38, "", None), ("bad", "2960463375", 1127, 38, "", None)]
SH = int(os.environ["SHARD"])
if SH: jobs = []
for vid in ("2960463375", "2953915125", "2947282479")[SH-1:SH] if SH else ():
    t0 = time.time()
    run(ytdlp_base() + ["-f", "audio_only/Audio_Only/ba/worst", "-o", str(W / (vid + ".%(ext)s")), f"https://www.twitch.tv/videos/{vid}"], timeout=2400)
    f = next(W.glob(vid + ".*")); t1 = time.time()
    sec = reactions.listen(f); log("audio", vid, "download", round(t1 - t0), "listen", round(time.time() - t1))
    f.unlink()
    for m in reactions.shortlist(sec, 10):
        jobs.append(("heard", vid, max(0, m["at"] - 24), 36, "", m))
out = []
for k, (src, vid, a, L, title, m) in enumerate(jobs):
    n = f"{k:02d}_{src}_{vid}_{int(a)}"
    try:
        p = W / (n + ".mp4")
        run(ytdlp_base() + ["-f", "b[height<=480]/worst", "--download-sections", f"*{a}-{a+L}", "--force-keyframes-at-cuts", "-o", str(p), f"https://www.twitch.tv/videos/{vid}"], timeout=400)
        t0 = time.time(); cues = transcribe(p); sec = reactions.listen(p); t1 = time.time()
        v = judge.watch(p, L, cues, sec)
        r = {"n": n, "viewer": title, "heard": m, "v": v, "said": judge.transcript(cues), "snd": judge._heard(sec), "t": [round(t1 - t0), round(time.time() - t1)]}
    except Exception as e:
        r = {"n": n, "viewer": title, "error": str(e)[-400:]}
    out.append(r); print("RES", json.dumps(r), flush=True)
(W / "res.json").write_text(json.dumps(out))
sh("cd out/lab && tar cf ../lab$SHARD.tar *.mp4 res.json")
print(sh("gh release create lab-hillty$SHARD --draft --title lab$SHARD --notes lab out/lab$SHARD.tar -R hilltyler2x/cliponce-worker"))
