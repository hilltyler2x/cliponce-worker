"""Clips for a streamer's own small channel (Tyler's Hillty1er / Tylers Live).

Tyler, 2026-12-21: calm talking got clipped, titles did not match, and chat is too small to tell what is good. So:
1. Shortlist: moments his regulars clipped themselves (one person pressing "clip" counts, views do not), plus the
   strongest laughing and shouting heard in the whole broadcast (cliponce/reactions.py), plus the best lines found by
   reading everything that was said (judge.skim).
2. A free local model watches every one of them (cliponce/judge.py). No clear payoff, no clip. A stream can give zero.
3. The title is written from what was seen, then checked against the clip. No true title, no clip.
4. The clean look: readable title, no subtitles or cards (cliponce/clean.py).
5. Clips post by themselves (Tyler 2026-12-22: "Auto post"). When in doubt a moment is skipped: own_min_score 7.5 plus the
second look. Setting config own_needs_ok to true makes new clips wait for his Post button instead.
Runs in .github/workflows/own_streams.yml, started by the ticker every 3 hours, never in the posting job. No Claude, no paid service."""
import datetime as dt, os, sys, time

import live
from cliponce import clean, dislikes, judge, reactions, render, thumb, twitch
from cliponce.brands import load_brands
from cliponce.common import CONFIG, OUT, is_blocked, load, log, run, safe_name, save, today, ytdlp_base
from twitch_autopilot import RISKY, _secs

OWN = CONFIG.get("own_channels", {})
POST_ON = ("youtube", "tiktok", "instagram", "facebook", "threads", "x")


def waiting(queue, bid):
    """New-style clips of this brand that have not been posted anywhere yet, the ones waiting for his OK too."""
    return [q for q in queue if q.get("brand") == bid and q.get("picked_by") == "judge"
            and not any((q.get("posted") or {}).get(p) for p in POST_ON)]


def viewer_moments(vod, user_id):
    """Moments of this broadcast that a viewer clipped, with a little room around them."""
    dur, vid = _secs(vod["duration"]), vod["id"]
    out = []
    end = (dt.datetime.strptime(vod["created_at"], "%Y-%m-%dT%H:%M:%SZ") + dt.timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for c in twitch.get("/clips", broadcaster_id=user_id, started_at=vod["created_at"], ended_at=end, first=100):
        if str(c.get("video_id")) != str(vid) or c.get("vod_offset") is None or is_blocked(c.get("title")) or RISKY.search(c.get("title") or ""):
            continue
        # Twitch's vod_offset is where the clip ENDS in the broadcast (checked by matching the sound of 13 clips,
        # 2026-12-22). Reading it as the start cut the video right after the moment people clipped.
        n = min(float(c.get("duration") or 25), 60)
        a, b = max(0.0, float(c["vod_offset"]) - n), float(c["vod_offset"])
        if any(abs(b - m["at"]) < 40 for m in out):
            continue
        out.append({"start": max(0.0, a - 4), "end": min(dur, b + 5), "at": b, "viewer": c.get("title") or "", "heard": None})
    return out


def candidates(vod, user_id, work, known=()):
    """[{start, end, at, viewer, heard}] worth watching in one broadcast. `known`: seconds that were watched before."""
    dur, vid = _secs(vod["duration"]), vod["id"]
    out = [] if known else viewer_moments(vod, user_id)
    more = CONFIG.get("own_deep", 3) if known else 1  # second time around: the next best moments, not the same ones
    tmpl = work / f"{vid}_audio"
    run(ytdlp_base() + ["-f", "audio_only/Audio_Only/ba/worst", "-o", str(tmpl) + ".%(ext)s", f"https://www.twitch.tv/videos/{vid}"], timeout=2700)
    f = next(iter(work.glob(f"{vid}_audio.*")))
    try:
        heard = reactions.shortlist(reactions.listen(f), CONFIG.get("own_listen_top", 8) * more)
        said = judge.skim(live.transcribe(f), CONFIG.get("own_skim_top", 10) * more)
        for m in said + heard:
            if not any(c["start"] - 10 < m["at"] < c["end"] + 10 for c in out) and not any(abs(m["at"] - k) < 15 for k in known):
                out.append({"start": max(0.0, m["at"] - 22), "end": min(dur, m["at"] + 14), "at": m["at"], "viewer": "", "heard": m})
    finally:
        f.unlink(missing_ok=True)
    return out


def section(vid, a, b, dest, height):
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(ytdlp_base() + ["-f", f"b[height<={height}]/bv*[height<={height}]+ba/b", "--download-sections", f"*{a:.1f}-{b:.1f}",
                        "--force-keyframes-at-cuts", "--merge-output-format", "mp4", "-o", str(dest), f"https://www.twitch.tv/videos/{vid}"], timeout=600)
    return dest


def trim(c, cues, v, look):
    """[start, end] in the source, 12 to 38 s: opens on a sentence shortly before the payoff, ends just after the reaction."""
    L = c["end"] - c["start"]
    at = min(max(float(v["payoff_second"]), 3.0), L - 2)
    s = max(0.0, min(at - 9, max(look["first_second"] - 2, at - 22)))
    s = max([x[0] - .2 for x in cues if x[0] <= s + 5 and x[0] >= s] + [s])
    e = min(L, max(at + 4, min(float(look["last_second"]) + 1, at + 8)))     # long enough for the reaction, no dead tail
    e = min(L, next((x[1] + .6 for x in cues if x[0] <= e < x[1] and x[1] - e < 5), e))
    if e - s < 12:
        s = max(0.0, e - 12)
    return round(s, 2), round(min(e, s + 38), 2)


def free_mem():
    try:
        return f"{int(open('/proc/meminfo').read().split('MemAvailable:')[1].split()[0]) / 1e6:.1f} GB free"
    except Exception:
        return "?"


def scan(brand, user, vod, queue, report, known=(), end=None):
    bid, who, vid = brand["id"], user["display_name"], vod["id"]
    work = OUT / today() / "own"
    work.mkdir(parents=True, exist_ok=True)
    good = []
    for c in candidates(vod, user["id"], work, known):
        if end and time.time() > end:  # the job is stopped after 350 minutes, and then nothing is saved
            log("out of time, the rest of this stream is skipped")
            break
        tag = f"{vid} {int(c['start'])}s"
        try:
            f = section(vid, c["start"], c["end"], work / f"{vid}_{int(c['start'])}.mp4", 480)
            cues = live.transcribe(f)
            said = " ".join(x[2] for x in cues)
            if is_blocked(said) or RISKY.search(said):
                continue
            v = judge.watch(f, c["end"] - c["start"], cues, reactions.listen(f), c["viewer"], dislikes.bad_picks(bid))
        except Exception as e:
            log("could not judge", tag, str(e)[-300:])
            continue
        look = None
        if v["score"] >= CONFIG.get("own_min_score", 7):
            try:
                look = judge.confirm(f, c["end"] - c["start"], cues, v, bool(c["viewer"]), dislikes.bad_picks(bid))
            except Exception as e:
                log("second look failed", tag, str(e)[-200:])
            log("second look:", look)
        log(f"judge {v['score']} {tag} {c['viewer']!r}: {v['what_happens'][:160]} | payoff: {v['payoff'][:100]} | {free_mem()}")
        report.append({"vod": vid, "at": int(c["at"]), "start": int(c["start"]), "score": v["score"], "viewer": c["viewer"], "what": v["what_happens"][:200], "payoff": v["payoff"][:120], "second_look": bool(look and look["ok"]), "why_not": (look or {}).get("why_not", ""), "at_time": int(time.time())})
        if look and look["ok"]:
            good.append((v["score"], c, cues, v, look))
    good.sort(key=lambda g: -g[0])
    made = 0
    for sc, c, cues, v, look in good:
        if made >= CONFIG.get("own_per_stream", 4):
            break
        s, e = trim(c, cues, v, look)
        a, b = c["start"] + s, c["start"] + e
        name = f"{today()}_tw_{safe_name(who, 24)}_o{vid}_{int(a)}_{bid[:6]}"
        try:
            src = render.download_section(f"https://www.twitch.tv/videos/{vid}", a, b, work / "src" / name, timeout=600)
            cut = live.transcribe(src)
            recent = [t for q in queue if q.get("brand") == bid for t in (q.get("hook"), q.get("title")) if t][-30:]
            t = judge.title(src, b - a, cut, v, thumb.pretty_name(who), recent, c["viewer"], dislikes.bad_titles(bid))
            if not t:
                log("no title we can stand behind, skipped:", name)
                continue
            out = clean.render(src, work / (name + ".mp4"), t["hook"], b - a)
            cover = thumb.cover_for(src, work / (name + "_cover.jpg"), t["title"], "", "", "", b - a, around=min(max(c["at"] - a, 1), b - a - 1), hook=t["hook"])
        except Exception as ex:
            log("own clip failed:", name, str(ex)[-300:])
            continue
        meta = {"id": name, "video_id": vid, "source": f"https://www.twitch.tv/videos/{vid}", "creator": who, "handle": user["login"],
                "start": a, "end": b, "kind": "Stream moment", "score": sc, "why": f"{v['payoff']} (judge {sc}/10)"[:160],
                "reason": {"type": "judge", "kind": "Stream moment", "proof": v["what_happens"][:150], "score": sc}, "picked_by": "judge",
                "caption": f"{t['title']}\n{t['line']}\n🎥 twitch.tv/{user['login']}\n#Twitch #Gaming #Streamer", "title": t["title"], "desc": t["line"] or t["title"],
                "headline_by": "judge", "namehook": True, "created": today(), "made_at": int(time.time()), "fresh": False, "hook": t["hook"],
                "posted": {}, "brand": bid, "game": "", "past": True}
        if CONFIG.get("own_needs_ok"):
            meta["held"], meta["needs_ok"] = True, True
        if os.environ.get("GITHUB_ACTIONS"):
            from cliponce.publish import host
            if cover:
                meta["thumb"] = host(cover, "clips-" + today())
            meta["url"] = host(out, "clips-" + today())
        queue.append(meta)
        made += 1
        log("own clip ready:", name, "|", t["hook"], "|", t["title"])
    return made


def main():
    seen, queue, report = load("seen.json", {}), load("queue.json", []), load("own_moments.json", {"moments": []})
    had = {q.get("id") for q in queue}
    t0 = time.time()
    try:
        for brand in load_brands():
            login = next((v for k, v in OWN.items() if not k.startswith("_") and str(brand.get("id") or "").startswith(k)), None)
            if not login or brand.get("paused"):
                continue
            left = len(waiting(queue, brand["id"]))
            if left >= CONFIG.get("own_keep_ready", 8):
                log(f"{brand['name']}: {left} good clips already waiting to post")
                continue
            user = twitch.get("/users", login=[login])[0]
            on_air = bool(twitch.get("/streams", user_id=user["id"]))
            vods = twitch.get("/videos", user_id=user["id"], type="archive", first=60)[1 if on_air else 0:]
            todo = [v for v in vods if "own:" + v["id"] not in seen and _secs(v.get("duration")) >= 600]
            # Tyler, 2027-01-01: "if you dont post you must find an approved clip to post for every account". When every
            # stream has been watched, go through them once more and look at three times as many moments. Same bar.
            deep = not todo
            if deep:
                todo = [v for v in vods if "own2:" + v["id"] not in seen and _secs(v.get("duration")) >= 600]
            if not todo:
                log(f"{brand['name']}: every saved stream has been watched twice")
                continue
            # Newest first, but take turns among the newest 3: if one stream keeps crashing the runner, it cannot block the rest.
            vod = todo[int(os.environ.get("GITHUB_RUN_NUMBER") or 0) % min(3, len(todo))]
            log(f"--- {brand['name']}: watching {vod['id']} ({vod['duration']}, {vod['created_at'][:10]})")
            known = [m["at"] for m in report["moments"] if m.get("vod") == vod["id"]] if deep else []
            made = scan(brand, user, vod, queue, report["moments"], known or ([-99] if deep else []), t0 + 290 * 60)
            seen[("own2:" if deep else "own:") + vod["id"]] = today()
            log(f"{brand['name']}: {made} clips from this stream, {len(todo) - 1} streams still to watch")
    finally:
        judge.stop()
    report["moments"] = report["moments"][-1000:]
    save("own_moments.json", report)
    save("seen.json", seen)
    # This job runs for up to 2 hours: hand sync_state.py only the new clips, so it never puts back old copies of the rest.
    save("queue.json", [q for q in queue if q.get("id") not in had] if os.environ.get("GITHUB_ACTIONS") else queue)


if __name__ == "__main__":
    sys.exit(main())
