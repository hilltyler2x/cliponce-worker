"""Manual check: remake two waiting clips locally on a runner (no hosting, no state changes) and save stills."""
import json, subprocess, sys
from pathlib import Path
from cliponce import render, headline, thumb
from live import transcribe

out = Path("trial"); out.mkdir(exist_ok=True)
q = json.load(open("state/queue.json"))
items = [x for x in q if "twitch.tv/videos/" in str(x.get("source")) and (x.get("brand") or "") .startswith("3e0e2f87")][-3:]
recent = []
for it in items:
    s, e = float(it["start"]), float(it["end"])
    src = render.download_section(it["source"], s, e, out / "src" / it["id"], timeout=400)
    cues = transcribe(src)
    print("SAID:", " ".join(c[2] for c in cues)[:400])
    pk = headline.make(cues, creator=it["creator"], game=it.get("game") or "", seed=it["id"], recent=recent, video=src, length=e - s)
    recent += [pk["hook"], pk["title"]]
    print("HEADLINE:", json.dumps(pk))
    cam = render.detect_facecam(src, e - s)
    print("FACECAM:", cam)
    ass = out / (it["id"] + ".ass")
    render.build_ass(cues, 0, e - s, pk["hook"], thumb.pretty_name(it["creator"]) + " on Twitch", ass)
    mp4 = render.render(src, ass, out / (it["id"] + ".mp4"), e - s)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", "8", "-i", str(mp4), "-frames:v", "1", "-vf", "scale=540:-2", str(out / (it["id"] + ".jpg"))])
