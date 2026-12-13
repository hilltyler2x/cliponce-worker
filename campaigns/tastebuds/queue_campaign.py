"""Queue the 5 approved Tastebuds campaign clips (files from the public release campaign-tastebuds) for the
HeyTyClips brand. The PC (brand_feed.py) picks up YouTube Shorts + TikTok; the cloud posts Instagram once connected.
Facebook, Threads and X are skipped: the campaign only counts TikTok, YouTube Shorts and IG Reels."""
import json, time
from pathlib import Path

BRAND = "fd5a8834-74c2-4ee2-ab08-67979715dcfc"
REL = "https://github.com/hilltyler2x/cliponce-worker/releases/download/campaign-tastebuds/"
SRC = "https://www.youtube.com/watch?v=3KTT5gaJoag"
clips = json.load(open(Path(__file__).with_name("clips.json"), encoding="utf-8"))
q = json.load(open("state/queue.json", encoding="utf-8"))
have = {x.get("id") for x in q}
now = int(time.time())
for n, c in enumerate(clips):
    cid = "2026-12-13_campaign_" + c["id"]
    if cid in have:
        continue
    cap = "\n".join([c["hook"], "Clip from Tastebuds: I Asked MrBeast To Cook In His Kitchen", "@tastebuds #mrbeastpartner #AD"])
    q.append({"id": cid, "creator": "tastebuds", "handle": "tastebuds", "kind": "Funny moment", "source": SRC,
              "start": c["start"], "end": c["end"], "caption": cap, "title": c["hook"][:95], "hook": c["hook"],
              "desc": "Clip from Tastebuds: I Asked MrBeast To Cook In His Kitchen", "headline_by": "hand",
              "campaign": "vyro-tastebuds", "created": "2026-12-13", "made_at": now + n, "game": "",
              "brand": BRAND, "posted": {"facebook": "skip", "threads": "skip", "x": "skip"},
              "url": REL + cid + ".mp4", "thumb": REL + cid + "_cover.jpg"})
    print("queued", cid)
json.dump(q, open("state/queue.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
