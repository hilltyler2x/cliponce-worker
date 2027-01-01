"""Clips for the DailyGTA6Info page, every one watched before it may post.

Tyler, 2026-12-22, about a reel that promised a trick and showed a man walking to a scooter: "THIS IS A TERRIBLE CLIP".
1. Clips sent from the PC wait in the queue (`needs_watch`) until cliponce/page_judge.py has watched them. No clear payoff
   on screen, no post: the clip is held, never deleted. A good one gets a title that says what happens.
2. New clips: what viewers clipped in GTA 6 streams over the last days, most viewed first. Views only decide what is
   watched first, never what is good. The viewer's own clip is watched, then the same seconds are cut from the broadcast.
Runs in .github/workflows/page_clips.yml. No Claude, no paid service. Zero clips from a run is fine.

Streamer brands (config watch_brands, e.g. caseoh_; Tyler 2026-12-24 "that video is trash as well"): the same job with
PAGE_BRAND=<brand id> watches that brand's creators' viewer clips instead, any game or real life. Their clips made by the old
word-and-views picker are held and made again through this check, and every clip must show the streamer's face cam
("the streamer face should always be present")."""
import os, random, re, subprocess, sys, tempfile, time
from pathlib import Path

import numpy as np

from cliponce import dislikes, judge, page_judge, render, thumb, twitch
from cliponce.common import CONFIG, OUT, SKIP_CHANNELS, is_blocked, is_secondhand, load, log, run, safe_name, save, today
from live import transcribe
from post_queue import postable, posted_elsewhere
from twitch_autopilot import RISKY, short_game

CRUDE = re.compile(r"\b(suck(ing)? (my|his|your|it)|dicks?|cocks?|pussy|cum(ming)?|blow ?jobs?|horny|jerk(ing)? off)\b", re.I)  # it ends up in big captions
ASK = ("Rate this 1 to 10.", "Has this happened to you?", "What would you have done?", "Seen anything like this?")
META = ("instagram", "facebook", "threads")
ALL = ("instagram", "facebook", "threads", "youtube", "tiktok", "x")

# The brand this run works for. None: the DailyGTA6Info page.
BRAND = None


def main_page(q):
    """True when the queue item belongs to the brand this run works for."""
    return (q.get("brand") or "default") == (BRAND["id"] if BRAND else "default")


def pre():
    return BRAND["id"][:8] + ":" if BRAND else ""


def cap():
    return max([int(v or 0) for v in (BRAND.get("caps") or {}).values()] + [1]) if BRAND else CONFIG.get("twitch_per_streamer", 2)


def stock(queue):
    """Watched clips that are ready and not posted anywhere yet."""
    return sum(1 for q in queue if main_page(q) and q.get("picked_by") == "judge" and not posted_elsewhere(q.get("posted") or {}, "")
               and any(postable(q, p) for p in (ALL if BRAND else META)))


def seconds(f):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]).stdout.strip().rstrip(","))


def recent(queue):
    return [t for q in queue if main_page(q) for t in (q.get("hook"), q.get("title")) if t][-30:]


def look(f, length, creator, queue, report, cid):
    """(verdict, cues, title). title is None when the clip is turned down."""
    cues = transcribe(f)
    said = " ".join(x[2] for x in cues)
    if is_blocked(said) or RISKY.search(said) or CRUDE.search(said):
        return {"ok": False, "why_not": "adult or unsafe talk", "score": 0, "what_happens": "", "payoff": ""}, cues, None
    who, mine = page_judge.streamer(thumb.pretty_name(creator)) if BRAND else None, BRAND["id"] if BRAND else "default"
    v = page_judge.watch(f, length, cues, who, dislikes.bad_picks(mine))
    if v["ok"] and not BRAND:  # "What a waste of a video" (a viewer, 2026-12-26): a plain crash or death is not enough
        v["special"], v["why_not"] = page_judge.special(v["what_happens"])
        v["ok"] = not v["why_not"]
    t = page_judge.title(f, length, cues, v, thumb.pretty_name(creator), recent(queue), who, dislikes.bad_titles(mine),
                         None if BRAND else trim(length, v)) if v["ok"] else None
    if v["ok"] and not t:
        v.update(ok=False, why_not="no true title")
    log(f"{'YES' if v['ok'] else 'no '} {v['score']} {cid}: {v['what_happens'][:160]} | {v['payoff'][:90]} | {v['why_not'] or t['title']}")
    report.append({"id": cid, "ok": v["ok"], "score": v["score"], "what": v["what_happens"][:400], "special": v.get("special"), "payoff": v["payoff"][:120],
                   "why_not": v["why_not"], "title": (t or {}).get("title", ""), "at_time": int(time.time())})
    return v, cues, t


def caption(t, credit, game=""):
    if not BRAND:
        return f"{t['title']}\n{t['take']}\n🎥 Credit: {credit}\n#GTA6 #GTAVI #Gaming"
    from cliponce import headline
    tag = ("#" + re.sub(r"[^A-Za-z0-9]", "", game) + " ") if game and not headline.non_game(game) else ""
    return f"{t['title']}\n{t['take']}\n🎥 Credit: {credit}\n{tag}#Twitch #Gaming"


def real_life(game):
    """A streamer brand's clip that is not a game: the camera on the streamer can be the whole picture."""
    from cliponce import headline
    return bool(BRAND) and headline.non_game(game)


def face_check(queue):
    """Tyler 2026-12-24: "the streamer face should always be present". Watched clips still waiting that do not show
    the streamer's face cam are held (never deleted)."""
    for q in queue:
        if not (main_page(q) and q.get("url") and not q.get("held") and not q.get("panel_checked")
                and not posted_elsewhere(q.get("posted") or {}, "") and str(q.get("id", "")).find("_tw_") > 0):
            continue
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.mp4"
            try:
                run(["curl", "-sSL", "--fail", "-o", str(f), q["url"]], timeout=600)
                ok = render.face_in_panel(f)
                still = render.still_seconds(f)
            except Exception as e:
                log("face check failed", q["id"], str(e)[-150:])
                continue
        q.update(face_checked=True, air_checked=True, panel_checked=True)
        if not ok:
            q.update(held=True, why="Held: the streamer's face is not in it")
            log("held, no streamer face:", q["id"], "|", q.get("title"))
        elif still >= float(CONFIG.get("dead_air_max", 2.0)):
            q.update(held=True, why=f"Held: nothing happens on screen for {still:.0f} s")
            log("held, dead air:", q["id"], "|", q.get("title"))
    keep(queue)


def recheck_waiting(queue, report):
    """Clips of the GTA page that passed before page_judge.special existed and still have somewhere to post: same bar.
    Held, never deleted. What is already posted stays up."""
    for q in queue:
        proof = (q.get("reason") or {}).get("proof")
        if BRAND or not (main_page(q) and q.get("picked_by") == "judge" and proof) or q.get("held") or q.get("special_checked") \
                or time.time() - float(q.get("made_at") or 0) > 4 * 86400:
            continue
        what = next((m["what"] for m in report["moments"] if str(m.get("what") or "").startswith(proof)), proof)  # the queue keeps a cut one
        try:
            score, no = page_judge.special(what)
        except Exception as e:
            log("recheck failed", q["id"], str(e)[-150:])
            continue
        q["special_checked"] = True
        if no:
            q.update(held=True, why=f"Held: {no}"[:160])
        log("recheck", q["id"], score, "held" if no else "stays")
        keep(queue)


def hold_old_picks(queue):
    """A streamer brand's clips from the old picker that have not gone out anywhere: held, then made again here."""
    n, out = 0, {v.get("id") for v in load("posted_ledger.json", {}).values()}  # the PC's posts are only in the ledger
    for q in queue:
        if main_page(q) and q.get("picked_by") != "judge" and not q.get("held") and q.get("source") and q["id"] not in out \
                and str(q.get("id", "")).find("_tw_") > 0 and not posted_elsewhere(q.get("posted") or {}, ""):
            q.update(held=True, remake=True, why="Held: old picker, being watched again")
            n += 1
    if n:
        log(f"held {n} clips from the old picker to watch them again")
        keep(queue)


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
                q["watch_tries"] = q.get("watch_tries", 0) + 1
                log("could not watch", q["id"], str(e)[-200:], f"(try {q['watch_tries']} of 3)")
                if q["watch_tries"] >= 3:  # nobody could watch it, so it does not post
                    q.update(needs_watch=False, watch_checked=True, held=True, why="Held: could not be watched")
                keep(queue)
                continue
        q.update(needs_watch=False, watch_checked=True, special_checked=True, picked_by="judge", why=(f"{v['payoff']} ({v['score']}/10)" if v["ok"] else f"Held: {v['why_not']}")[:160])
        if v["ok"]:
            q.update(title=t["title"][:95], desc=t["take"], caption=caption(t, thumb.pretty_name(q.get("creator") or ""), q.get("game") or ""))
        else:
            q["held"] = True
        keep(queue)


def keep(queue):
    save("queue.json", queue)
    # Only our own files: this job runs for over an hour, its copies of the rest are old by now.
    subprocess.run([sys.executable, "sync_state.py", "page clips"], env={**os.environ, "SYNC_ONLY": "queue.json,seen.json"})


def trim(length, v):
    """12 to 40 seconds around the payoff: the lead-up, the payoff and the reaction."""
    c, at = v["second_look"], min(max(float(v["payoff_second"]), 1.0), length - 1)
    a = max(0.0, min(at - 5, max(float(c["first_second"]) - 1, at - 25)))
    b = min(length, max(at + 5, min(float(c["last_second"]) + 1, at + 12)))
    if v.get("setup_second") is not None:  # the GTA page: from where the story starts, at most 25 seconds before the payoff
        a = max(0.0, min(a, max(float(v["setup_second"]) - 1.5, at - 25)))
    if b - a < 12:
        a = max(0.0, b - 12)
        b = min(length, max(b, a + 12))
    return round(a, 2), round(min(b, a + 40), 2)


def sound(f, a, length, rate=4000):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a}", "-t", f"{length}", "-i", str(f), "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, timeout=120, check=True).stdout
    return np.diff(np.frombuffer(raw, np.int16).astype(np.float32))  # diff: less rumble, sharper match


def find_in(piece, whole, rate=4000):
    """(second in `whole` where `piece` starts, how alike they are from 0 to 1)."""
    n, m = len(piece), len(whole)
    if n < rate * 3 or m < n or not piece.any():
        return 0.0, 0.0
    size = 1 << (n + m).bit_length()
    corr = np.fft.irfft(np.fft.rfft(whole, size) * np.conj(np.fft.rfft(piece, size)), size)[:m - n + 1]
    power = np.concatenate([[0.0], np.cumsum(whole.astype(np.float64) ** 2)])
    alike = corr / np.sqrt(np.maximum(power[n:] - power[:m - n + 1], 1.0) * float((piece.astype(np.float64) ** 2).sum()))
    i = int(np.argmax(alike))
    return i / rate, float(alike[i])


def cut(src, a, length, out):
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{a:.3f}", "-i", str(src), "-t", f"{length:.3f}", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "16", "-c:a", "aac", "-b:a", "192k", str(out)], timeout=300)
    return out


def from_broadcast(c, f, dur, a, b, out):
    """The watched seconds, cut from the streamer's own broadcast and matched by sound. (file, start) or None.
    Viewer clips often have Twitch's captions burned in, the broadcast does not."""
    if not c.get("video_id") or c.get("vod_offset") is None:
        return None
    s = max(0.0, float(c["vod_offset"]) - dur + a - 25)  # vod_offset is where the viewer's clip ENDS
    try:
        wide = render.download_section(f"https://www.twitch.tv/videos/{c['video_id']}", s, s + b - a + 50, out.with_name(out.stem + "_wide"), timeout=240)
        at, alike = find_in(sound(f, a, b - a), sound(wide, 0, 200))
        log(f"broadcast match {alike:.2f} at {at:.1f}s (25 expected)")
        return (cut(wide, at, b - a, out), s + at) if alike > .5 else None
    except Exception as e:
        log("broadcast too slow or failed:", str(e)[-150:])
        return None


def key_moment(c):
    return pre() + (f"page:{c.get('video_id')}:{int((c.get('vod_offset') or 0) // 60)}" if c.get("video_id") else "page:" + c["id"])


def unseen(c, seen):
    """Not watched yet. config rewatch_clips: clips turned down by a mistake of ours, watched once more."""
    if c["id"] in (CONFIG.get("rewatch_clips") or []):
        return pre() + "again:" + c["id"] not in seen
    return not (pre() + "page:" + c["id"] in seen or key_moment(c) in seen or pre() + "tw:" + c["id"] in seen)


def brand_clips(seen):
    """Viewer clips of a streamer brand. Fresh ones first. Tyler, 2027-01-01: "if you dont post you must find an approved
    clip to post for every account" and "if you cant find anything new then find something old", so when the last days are used up the search goes further back. The bar stays the same."""
    out, have, again = [], set(), set(CONFIG.get("rewatch_clips") or [])
    for hours in CONFIG.get("brand_hours", [72, 336, 720, 2160, 8760]):
        got = [c for c in twitch.creator_clips(BRAND["creators"], hours, CONFIG.get("brand_min_views", 150)) if c["id"] not in have]
        have |= {c["id"] for c in got}
        left = [c for c in got if unseen(c, seen)]
        out += left
        log(f"last {hours} hours: {len(got)} more viewer clips, {len(left)} not watched yet")
        if len(out) >= CONFIG.get("page_watch_per_run", 16) and (hours >= 336 or not again):  # those are up to two weeks old
            break
    return sorted(out, key=lambda c: c["id"] not in again)


def new_clips(queue, seen, report, end):
    want = (cap() if BRAND else CONFIG.get("page_stock", 4)) - stock(queue)
    if want <= 0:
        log("enough good clips are waiting")
        return
    made, watched, per = 0, 0, {}
    for q in queue:
        if main_page(q) and q.get("created") == today():
            per[q.get("creator")] = per.get(q.get("creator"), 0) + 1
    clips = (brand_clips(seen) if BRAND else twitch.top_clips(CONFIG.get("page_hours", 72), min_views=CONFIG.get("page_min_views", 100)))
    log(len(clips), "viewer clips found")
    for c in clips:
        if made >= want or watched >= CONFIG.get("page_watch_per_run", 16) or time.time() > end:
            break
        cid, who, title = c["id"], c.get("broadcaster_name") or "", c.get("title") or ""
        moment = key_moment(c)
        if not unseen(c, seen) \
                or (c.get("view_count") or 0) < CONFIG.get("brand_min_views" if BRAND else "page_min_views", 100):
            continue
        if (c.get("language") or "en").split("-")[0] != "en" or is_blocked(title) or RISKY.search(title) \
                or who.lower() in SKIP_CHANNELS or is_secondhand(title, who) or per.get(who, 0) >= cap():
            continue
        if cid in (CONFIG.get("rewatch_clips") or []):
            seen[pre() + "again:" + cid] = today()
        seen[pre() + "page:" + cid] = seen[moment] = today()
        if c.get("vod_offset") is not None and dislikes.same_moment(BRAND["id"] if BRAND else "default", c.get("video_id"),
                                                                    float(c["vod_offset"]) - float(c.get("duration") or 30)):
            log("skipped, this moment was disliked:", cid)
            continue
        cgame = "GTA 6" if not BRAND else short_game(twitch.game_name(c.get("game_id")))
        watched += 1
        name, work = f"{today()}_tw_{safe_name(who.replace(' ', ''), 24)}_{cid[:20]}" + ("_" + BRAND["id"][:6] if BRAND else ""), OUT / today() / "page"
        try:
            dur = float(c.get("duration") or 30)
            f = render.download_section(c["url"], 0, dur, work / name, timeout=240)
            v, cues, t = look(f, dur, who, queue, report, cid)
            if not t:
                continue
            a, b = trim(dur, v)
            got = from_broadcast(c, f, dur, a, b, work / (name + "_vod.mp4"))
            if got:
                src, start, url = got[0], round(got[1], 1), f"https://www.twitch.tv/videos/{c['video_id']}"
            else:  # the viewer's clip, which already has its own captions
                src, start, url = cut(f, a, b - a, work / (name + "_cut.mp4")), a, c["url"]
            length = min(b - a, seconds(src))
            at, pname, ass = float(v["payoff_second"]) - a, thumb.pretty_name(who), work / (name + ".ass")
            render.build_ass(transcribe(src) if got else [], 0, length, t["hook"], f"{pname} on Twitch", ass)
            out = render.render(src, ass, work / (name + "_out.mp4"), length, kind="Highlight", game=cgame or "the game",
                                brand=BRAND["name"] if BRAND else "DailyGTA6Info",
                                seed=name, lines={"take": t["take"], "replay": t["look"], "question": random.Random(name).choice(ASK)}, peak=at, need_face=True,
                                real_life=real_life(cgame))
            out = Path(out).rename(work / (name + ".mp4")) if not (work / (name + ".mp4")).exists() else Path(out)
            cover = thumb.cover_for(src, work / (name + "_cover.jpg"), t["title"], "", "", f"{pname} on Twitch", length,
                                    around=min(max(at, 1), length - 1), hook=t["hook"])
        except Exception as e:
            log("clip failed:", name, str(e)[-300:])
            continue
        meta = {"id": name, "video_id": c.get("video_id"), "source": url, "creator": who, "handle": who.replace(" ", ""), "start": start,
                "end": start + length, "kind": "Highlight", "score": c.get("view_count"), "why": f"{v['payoff']} ({v['score']}/10)"[:160],
                "reason": {"type": "judge", "kind": "Highlight", "proof": v["what_happens"][:400], "score": v["score"]}, "picked_by": "judge",
                "watch_checked": True, "special_checked": True, "face_checked": True, "panel_checked": True, "caption": caption(t, f"{pname} (twitch.tv/{who.replace(' ', '').lower()})", cgame),
                "title": t["title"][:95],
                "desc": t["take"], "headline_by": "judge", "namehook": True, "created": today(), "made_at": int(time.time()), "fresh": True,
                "hook": t["hook"], "posted": {}, **({"brand": BRAND["id"], "game": cgame} if BRAND else {})}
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


def rerender_waiting(queue, end):
    """Tyler 2026-12-24: no pop-up cards, end cards or zoom-ins on any clip. Watched clips still waiting that were made
    with them are made again from the same seconds of the source, with the same title, the clean way."""
    out = {v.get("id") for v in load("posted_ledger.json", {}).values()}
    since = float(CONFIG.get("plain_edit_since") or CONFIG.get("popups_off_since") or 0)
    for q in queue:
        if time.time() > end:
            break
        # post_queue.hold_popup_clips holds these until they are made again here (popups_held); other holds stay held.
        if not (main_page(q) and q.get("picked_by") == "judge" and (not q.get("held") or q.get("popups_held"))
                and not q.get("plain_edit") and q.get("source")
                and q.get("hook") and float(q.get("made_at") or 0) < since and q["id"] not in out
                and not posted_elsewhere(q.get("posted") or {}, "")):
            continue
        work, name = OUT / today() / "page", q["id"] + "_clean"
        try:
            src = render.download_section(q["source"], float(q.get("start") or 0), float(q.get("end") or 30), work / (name + "_src"), timeout=400)
            length = min(float(q.get("end") or 30) - float(q.get("start") or 0), seconds(src))
            pname = thumb.pretty_name(q.get("creator") or "")
            ass = work / (name + ".ass")
            render.build_ass(transcribe(src), 0, length, q["hook"], f"{pname} on Twitch", ass)
            f = render.render(src, ass, work / (name + ".mp4"), length, kind="Highlight", game=q.get("game") or "GTA 6",
                              brand=BRAND["name"] if BRAND else "DailyGTA6Info", seed=name, need_face=True,
                              real_life=real_life(q.get("game")))
            cover = thumb.cover_for(src, work / (name + "_cover.jpg"), q.get("title") or "", "", "", f"{pname} on Twitch", length,
                                    around=length / 2, hook=q["hook"])
            if os.environ.get("GITHUB_ACTIONS"):
                from cliponce.publish import host
                q["url"] = host(f, "clips-" + today())
                if cover:
                    q["thumb"] = host(cover, "clips-" + today())
            q.update(clean_edit=True, plain_edit=True, face_checked=True, air_checked=True, panel_checked=True, made_at=int(time.time()))
            if q.get("popups_held"):  # False, not pop: sync_state.py merges keys, so a popped key comes back
                q.update(held=False, popups_held=False, why="")
            log("made again without pop-ups:", q["id"])
        except Exception as e:
            if isinstance(e, render.NoFace):
                q.update(held=True, why="Held: the streamer's face is not in it")
            elif isinstance(e, render.DeadAir):
                q.update(held=True, why="Held: nothing happens on screen for seconds")
            q.update(clean_edit=True, plain_edit=True)  # one try only
            q["popups_held"] = False  # a failed remake stays held, for its own reason or the pop-ups
            log("could not make it again:", q["id"], str(e)[-200:])
        keep(queue)


def remake(queue, report, end):
    """Old-picker clips of a streamer brand: the same part of the broadcast, watched and made again from scratch.
    A good one becomes a new clip (new title, face cam), the old one stays held."""
    for q in sorted([q for q in queue if main_page(q) and q.get("remake")], key=lambda q: -(q.get("made_at") or 0)):
        if time.time() > end:
            break
        q["remake"] = False
        who, work = q.get("creator") or "", OUT / today() / "page"
        s0 = max(0.0, float(q.get("start") or 0) - 4)
        dur = float(q.get("end") or s0 + 30) + 4 - s0
        name = q["id"] + "_w"
        try:
            f = render.download_section(q["source"], s0, s0 + dur, work / (name + "_src"), timeout=400)
            dur = min(dur, seconds(f))
            v, cues, t = look(f, dur, who, queue, report, q["id"])
            if not t:
                q["why"] = f"Held: {v.get('why_not') or 'no clear moment'}"[:160]
                keep(queue)
                continue
            a, b = trim(dur, v)
            src = cut(f, a, b - a, work / (name + "_cut.mp4"))
            length = min(b - a, seconds(src))
            at, pname, ass = float(v["payoff_second"]) - a, thumb.pretty_name(who), work / (name + ".ass")
            render.build_ass(transcribe(src), 0, length, t["hook"], f"{pname} on Twitch", ass)
            out = render.render(src, ass, work / (name + "_out.mp4"), length, kind="Highlight", game=q.get("game") or "the game",
                                brand=BRAND["name"], seed=name, lines={"take": t["take"], "replay": t["look"],
                                "question": random.Random(name).choice(ASK)}, peak=at, need_face=True,
                                real_life=real_life(q.get("game")))
            cover = thumb.cover_for(src, work / (name + "_cover.jpg"), t["title"], "", "", f"{pname} on Twitch", length,
                                    around=min(max(at, 1), length - 1), hook=t["hook"])
        except Exception as e:
            q["why"] = ("Held: the streamer's face is not in it" if isinstance(e, render.NoFace) else
                        "Held: nothing happens on screen for seconds" if isinstance(e, render.DeadAir) else "Held: could not be made again")[:160]
            log("remake failed:", q["id"], str(e)[-200:])
            keep(queue)
            continue
        handle = who.replace(" ", "")
        meta = {**{k: q.get(k) for k in ("video_id", "source", "creator", "handle", "game", "brand")}, "id": name,
                "start": round(s0 + a, 1), "end": round(s0 + a + length, 1), "kind": "Highlight", "picked_by": "judge",
                "why": f"{v['payoff']} ({v['score']}/10)"[:160], "watch_checked": True, "face_checked": True, "panel_checked": True,
                "reason": {"type": "judge", "kind": "Highlight", "proof": v["what_happens"][:400], "score": v["score"]},
                "caption": caption(t, f"{pname} (twitch.tv/{handle.lower()})", q.get("game") or ""), "title": t["title"][:95],
                "desc": t["take"], "headline_by": "judge", "namehook": True, "hook": t["hook"], "created": today(),
                "made_at": int(time.time()), "fresh": False, "posted": {}, "remade_from": q["id"]}
        if os.environ.get("GITHUB_ACTIONS"):
            from cliponce.publish import host
            if cover:
                meta["thumb"] = host(cover, "clips-" + today())
            meta["url"] = host(out, "clips-" + today())
        queue.append(meta)
        q["why"] = f"Held: made again as {name}"
        log("remade:", q["id"], "->", t["hook"], "|", t["title"])
        keep(queue)


def main():
    global BRAND
    end = time.time() + CONFIG.get("page_minutes", 75) * 60
    queue, seen, report = load("queue.json", []), load("seen.json", {}), load("page_moments.json", {"moments": []})
    bid = os.environ.get("PAGE_BRAND", "").strip()
    if bid:
        from cliponce.brands import load_brands
        BRAND = next((b for b in load_brands() if b.get("id") == bid), None)
        if not BRAND or BRAND.get("paused") or not BRAND.get("creators"):
            log("brand not found, paused or without creators:", bid)
            return
        if isinstance(BRAND["creators"], str):
            BRAND["creators"] = [c.strip() for c in BRAND["creators"].split(",") if c.strip()]
        log(f"--- {BRAND['name']}: watching clips of {', '.join(BRAND['creators'])}")
    try:
        if BRAND:
            hold_old_picks(queue)
        face_check(queue)
        recheck_waiting(queue, report)
        rerender_waiting(queue, end)
        if BRAND:
            remake(queue, report["moments"], end)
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
