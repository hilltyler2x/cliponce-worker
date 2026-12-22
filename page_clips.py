"""Clips for the DailyGTA6Info page, every one watched before it may post.

Tyler, 2026-12-22, about a reel that promised a trick and showed a man walking to a scooter: "THIS IS A TERRIBLE CLIP".
1. Clips sent from the PC wait in the queue (`needs_watch`) until cliponce/page_judge.py has watched them. No clear payoff
   on screen, no post: the clip is held, never deleted. A good one gets a title that says what happens.
2. New clips: what viewers clipped in GTA 6 streams over the last days, most viewed first. Views only decide what is
   watched first, never what is good. The viewer's own clip is watched, then the same seconds are cut from the broadcast.
Runs in .github/workflows/page_clips.yml. No Claude, no paid service. Zero clips from a run is fine."""
import os, sys, tempfile, time
from pathlib import Path

from cliponce import judge, page_judge, render, thumb, twitch
from cliponce.common import CONFIG, OUT, SKIP_CHANNELS, is_blocked, is_secondhand, load, log, run, safe_name, save, today
from cliponce.moments import EMOJI
from live import transcribe
from post_queue import postable, posted_elsewhere
from sync_state import main as push_state
from twitch_autopilot import RISKY

META = ("instagram", "facebook", "threads")


def main_page(q):
    return (q.get("brand") or "default") == "default"


def stock(queue):
    """Watched clips that are ready and not posted anywhere yet."""
    return sum(1 for q in queue if main_page(q) and q.get("picked_by") == "judge" and not posted_elsewhere(q.get("posted") or {}, "")
               and any(postable(q, p) for p in META))


def seconds(f):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]).stdout.strip().rstrip(","))


def recent(queue):
    return [t for q in queue if main_page(q) for t in (q.get("hook"), q.get("title")) if t][-30:]


def look(f, length, creator, queue, report, cid):
    """(verdict, cues, title). title is None when the clip is turned down."""
    cues = transcribe(f)
    said = " ".join(x[2] for x in cues)
    if is_blocked(said) or RISKY.search(said):
        return {"ok": False, "why_not": "adult or unsafe talk", "score": 0, "what_happens": "", "payoff": ""}, cues, None
    v = page_judge.watch(f, length, cues)
    t = page_judge.title(f, length, cues, v, thumb.pretty_name(creator), recent(queue)) if v["ok"] else None
    if v["ok"] and not t:
        v.update(ok=False, why_not="no true title")
    log(f"{'YES' if v['ok'] else 'no '} {v['score']} {cid}: {v['what_happens'][:160]} | {v['payoff'][:90]} | {v['why_not'] or t['title']}")
    report.append({"id": cid, "ok": v["ok"], "score": v["score"], "what": v["what_happens"][:200], "payoff": v["payoff"][:120],
                   "why_not": v["why_not"], "title": (t or {}).get("title", ""), "at_time": int(time.time())})
    return v, cues, t


def caption(t, credit):
    return f"{t['title']}\n{t['take']}\n🎥 Credit: {credit}\n#GTA6 #GTAVI #Gaming"


def watch_waiting(queue, report):
    """Clips from the PC: they are finished videos, so only the words of the post can still be changed."""
    for q in queue:
        if not (main_page(q) and q.get("needs_watch") and q.get("url")):
            continue
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.mp4"
            try:
                run(["curl", "-sSL", "--fail", "-o", str(f), q["url"]], timeout=600)
                v, _, t = look(f, seconds(f), q.get("creator") or "", queue, report, q["id"])
            except Exception as e:
                log("could not watch", q["id"], str(e)[-200:], "(tried again next run)")
                continue
        q.update(needs_watch=False, watch_checked=True, picked_by="judge", why=(f"{v['payoff']} ({v['score']}/10)" if v["ok"] else f"Held: {v['why_not']}")[:160])
        if v["ok"]:
            q.update(title=t["title"][:95], desc=t["take"], caption=caption(t, thumb.pretty_name(q.get("creator") or "")))
        else:
            q["held"] = True
        keep(queue)


def keep(queue):
    save("queue.json", queue)
    push_state("page clips")


def trim(length, v):
    """12 to 40 seconds around the payoff: the lead-up, the payoff and the reaction."""
    c, at = v["second_look"], min(max(float(v["payoff_second"]), 1.0), length - 1)
    a = max(0.0, min(at - 5, max(float(c["first_second"]) - 1, at - 25)))
    b = min(length, max(at + 5, min(float(c["last_second"]) + 1, at + 12)))
    if b - a < 12:
        a = max(0.0, b - 12)
        b = min(length, max(b, a + 12))
    return round(a, 2), round(min(b, a + 40), 2)


def new_clips(queue, seen, report, end):
    want = CONFIG.get("page_stock", 4) - stock(queue)
    if want <= 0:
        log("enough good clips are waiting")
        return
    made, watched, per = 0, 0, {}
    for q in queue:
        if main_page(q) and q.get("created") == today():
            per[q.get("creator")] = per.get(q.get("creator"), 0) + 1
    for c in twitch.top_clips(CONFIG.get("page_hours", 72)):
        if made >= want or watched >= CONFIG.get("page_watch_per_run", 16) or time.time() > end:
            break
        cid, who, title = c["id"], c.get("broadcaster_name") or "", c.get("title") or ""
        moment = f"page:{c.get('video_id')}:{int((c.get('vod_offset') or 0) // 60)}" if c.get("video_id") else "page:" + cid
        if "page:" + cid in seen or moment in seen or "tw:" + cid in seen or (c.get("view_count") or 0) < CONFIG.get("page_min_views", 100):
            continue
        if (c.get("language") or "en").split("-")[0] != "en" or is_blocked(title) or RISKY.search(title) \
                or who.lower() in SKIP_CHANNELS or is_secondhand(title, who) or per.get(who, 0) >= CONFIG.get("twitch_per_streamer", 2):
            continue
        seen["page:" + cid] = seen[moment] = today()
        watched += 1
        name, work = f"{today()}_tw_{safe_name(who.replace(' ', ''), 24)}_{cid[:20]}", OUT / today() / "page"
        try:
            dur = float(c.get("duration") or 30)
            f = render.download_section(c["url"], 0, dur, work / name, timeout=240)
            v, cues, t = look(f, dur, who, queue, report, cid)
            if not t:
                continue
            a, b = trim(dur, v)
            src, url, start = None, c["url"], a
            if c.get("video_id") and c.get("vod_offset") is not None:
                # Same seconds from the streamer's own broadcast. Twitch's vod_offset is where the viewer's clip ENDS.
                s = float(c["vod_offset"]) - dur + a
                try:
                    vod = f"https://www.twitch.tv/videos/{c['video_id']}"
                    src = render.download_section(vod, max(0, s), s + b - a, work / (name + "_vod"), timeout=240)
                    words = lambda cs: {w for x in cs for w in x[2].lower().split() if len(w) > 3}
                    got, wanted = words(transcribe(src)), words([x for x in cues if x[1] > a and x[0] < b])
                    if wanted and len(got & wanted) < len(wanted) * .4:
                        log("the broadcast cut does not match the watched clip, using the viewer clip")
                        src = None
                    else:
                        url, start = vod, max(0, s)
                except Exception as e:
                    log("broadcast cut too slow or failed, using the viewer clip:", str(e)[-150:])
            if src is None:
                src = work / (name + "_cut.mp4")
                run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a}", "-i", str(f), "-t", f"{b - a}", "-c:v", "libx264", "-preset", "veryfast",
                     "-crf", "16", "-c:a", "aac", "-b:a", "192k", str(src)], timeout=300)
            length = min(b - a, seconds(src))
            at, pname, ass = float(v["payoff_second"]) - a, thumb.pretty_name(who), work / (name + ".ass")
            render.build_ass(transcribe(src), 0, length, t["hook"], f"{pname} on Twitch", ass)
            out = render.render(src, ass, work / (name + "_out.mp4"), length, kind="Highlight", game="GTA 6", brand="DailyGTA6Info",
                                seed=name, lines={"take": t["take"], "replay": t["look"]}, peak=at)
            out = Path(out).rename(work / (name + ".mp4")) if not (work / (name + ".mp4")).exists() else Path(out)
            cover = thumb.cover_for(src, work / (name + "_cover.jpg"), t["title"], "", "", f"{pname} on Twitch", length,
                                    around=min(max(at, 1), length - 1), hook=t["hook"])
        except Exception as e:
            log("clip failed:", name, str(e)[-300:])
            continue
        meta = {"id": name, "video_id": c.get("video_id"), "source": url, "creator": who, "handle": who.replace(" ", ""), "start": start,
                "end": start + length, "kind": "Highlight", "score": c.get("view_count"), "why": f"{v['payoff']} ({v['score']}/10)"[:160],
                "reason": {"type": "judge", "kind": "Highlight", "proof": v["what_happens"][:150], "score": v["score"]}, "picked_by": "judge",
                "watch_checked": True, "caption": caption(t, f"{pname} (twitch.tv/{who.replace(' ', '').lower()})"), "title": t["title"][:95],
                "desc": t["take"], "headline_by": "judge", "namehook": True, "created": today(), "made_at": int(time.time()), "fresh": True,
                "hook": t["hook"], "posted": {}}
        if os.environ.get("GITHUB_ACTIONS"):
            from cliponce.publish import host
            if cover:
                meta["thumb"] = host(cover, "clips-" + today())
            meta["url"] = host(out, "clips-" + today())
        queue.append(meta)
        per[who] = per.get(who, 0) + 1
        made += 1
        log("clip ready:", name, "|", t["hook"], "|", t["title"])
        save("seen.json", seen)
        keep(queue)
    log(f"watched {watched} new clips, kept {made}")


def main():
    end = time.time() + CONFIG.get("page_minutes", 75) * 60
    queue, seen, report = load("queue.json", []), load("seen.json", {}), load("page_moments.json", {"moments": []})
    try:
        watch_waiting(queue, report["moments"])
        if twitch.has_keys():
            new_clips(queue, seen, report["moments"], end)
    finally:
        judge.stop()
        report["moments"] = report["moments"][-300:]
        save("page_moments.json", report)
        save("seen.json", seen)
        save("queue.json", queue)


if __name__ == "__main__":
    sys.exit(main())
