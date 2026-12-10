"""Remake clips that are still waiting to post, so each one gets its own headline (and the facecam panel when the
stream shows the creator's face) instead of the old one-template "X did what?" text.

Only clips posted nowhere yet are touched. A few per run (default 3), newest first. Runs on GitHub Actions, free:
Whisper on the runner for the words, GitHub Models or the local writer for the text, OpenCV for the facecam."""
import os, sys, time
from cliponce.common import OUT, load, save, today, log
from cliponce import render, thumb
from cliponce.moments import EMOJI
from twitch_autopilot import package
from live import transcribe

ONLY = "3e0e2f87"  # the Hillty1er brand; no other brand's videos are redone
POSTED = ("youtube", "instagram", "facebook", "threads", "tiktok", "x")


def waiting(item):
    p = item.get("posted") or {}
    return (str(item.get("brand") or "").startswith(ONLY)  # Tyler 2026-12-06: only remake Hillty1er's clips
            and not item.get("held") and not item.get("rehead") and not item.get("desc") and item.get("url") and item.get("source")
            and "twitch.tv/videos/" in str(item.get("source")) and item.get("start") is not None
            and not any(p.get(k) and p.get(k) != "skip" for k in POSTED))


def main(limit=3):
    queue = load("queue.json", [])
    todo = [q for q in reversed(queue) if waiting(q)][:limit]
    if not todo:
        log("rehead: nothing waiting")
        return 0
    work = OUT / today() / "rehead"
    for item in todo:
        bid = item.get("brand") or "default"
        start, end = float(item["start"]), float(item["end"])
        name = item["id"] + "_h2"
        try:
            src = render.download_section(item["source"], start, end, work / "src" / name, timeout=400)
            length = end - start
            cues = transcribe(src)
            title = (item.get("why") or "").split(": ", 1)[-1] if "clip of this moment" in (item.get("why") or "") else ""
            pk = package(cues, item.get("creator") or item.get("handle") or "", item.get("game") or ("GTA 6" if bid == "default" else ""),
                         title, "", name, [q for q in queue if q is not item], bid, src, length, item.get("kind", ""))
            pname = thumb.pretty_name(item.get("creator") or item.get("handle"))
            ass = work / (name + ".ass")
            render.build_ass(cues, 0, length, pk["hook"], f"{pname} on Twitch", ass)
            out = render.render(src, ass, work / (name + ".mp4"), length, kind=item.get("kind", ""),
                                game=item.get("game") or ("GTA 6" if bid == "default" else "the game"),
                                brand="DailyGTA6Info" if bid == "default" else "", context=pk.get("line", ""), seed=name)
            cover = thumb.cover_for(src, work / (name + "_cover.jpg"), title, "", item.get("kind", ""), f"{pname} on Twitch",
                                    length, around=length / 2, hook=pk["hook"])
        except Exception as e:
            log("rehead failed:", item["id"], str(e)[-300:])
            item["rehead"] = "failed"
            continue
        lines = (item.get("caption") or "").split("\n")
        keep = [l for l in lines if l.startswith(("🎥", "#"))]
        item["caption"] = "\n".join([f"{pk['title']} {EMOJI.get(item.get('kind', ''), '🎮')}", pk["line"]] + keep)
        item.update(title=pk["title"][:95], hook=pk["hook"], desc=pk["line"], headline_by=pk["by"], namehook=True, rehead=True)
        if os.environ.get("GITHUB_ACTIONS"):
            from cliponce.publish import host
            tag = "clips-" + today()
            try:
                if cover:
                    item["thumb"] = host(cover, tag)
                item["url"] = host(out, tag)
                item.pop("sha1", None)  # new file
            except Exception as e:
                log("rehead: could not host:", e)
        log("rehead:", item["id"], "->", pk["hook"], "|", pk["title"])
        save("queue.json", queue)
    save("queue.json", queue)
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 3))
