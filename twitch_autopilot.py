"""Cloud autopilot for Twitch: find the GTA 6 moments live audiences reacted to most, cut them from
the streamer's own VOD, caption them and queue them. Originals only, every clip credits the streamer."""
import datetime as dt, json, os, sys, time
from cliponce.common import OUT, CONFIG, load, save, today, safe_name, log, is_blocked, is_secondhand, SKIP_CHANNELS
from cliponce import render, twitch, thumb, headline, reason as payoff, viral
from cliponce.moments import kind_of, score_text, EMOJI
import re
RISKY = re.compile(r"\b(want the ban|get(ting)? banned|bann?able|tos|dancer|dancing for|twerk\w*|thong|bikini|boobs?|cleavage|sexy|hooker|escort|prostitut\w*|tatas|titt(y|ies)|steamy|nsfw|clothes off)\b|\b18\+", re.I)
from live import transcribe

HYPE_KIND = [("😂", "Funny moment"), ("🤣", "Funny moment"), ("💀", "Funny moment"), ("lmao", "Funny moment"), ("yap", "Funny moment"), ("lol", "Funny moment"), ("funny", "Funny moment"), ("bro", "Funny moment"), ("dead", "Funny moment"),
             ("glitch", "Glitch"), ("bug", "Glitch"), ("secret", "Hidden secret"), ("easter", "Easter egg"),
             ("hidden", "Hidden detail"), ("trick", "Trick"), ("first", "First ever"), ("insane", "Insane moment"),
             ("crazy", "Insane moment"), ("wtf", "Insane moment"), ("no way", "Insane moment")]


def kind_for(title):
    t = (title or "").lower()
    for k, label in HYPE_KIND:
        if k in t:
            return label
    k = kind_of(t)
    return k if k != "Crazy detail" else "Insane moment"


def package(cues, who, game, clip_title, stream_title, seed, queue, bid, src, length, kind, why=None):
    """This clip's own hook, title and one-line description, written from what happens in it (free, no Claude).
    `why` is the clip's payoff (cliponce/reason.py): the title is built on it."""
    h = headline.make(cues, creator=who, game=game, clip_title=clip_title, stream_title=stream_title, seed=seed,
                      recent=headline.recent_for(queue, bid), video=src, length=length, kind=kind, reason=why)
    log(f"headline ({h['by']}): {h['hook']} | {h['title']}")
    return h


def short_game(game):
    g = (game or "").strip()
    # 2026-12-11: no "GTA 6" fallback. A clip whose game is unknown must not be titled as GTA 6
    # ("How CaseOh lost the cops in GTA 6" was a Just Chatting clip of real street video).
    return {"grand theft auto vi": "GTA 6", "grand theft auto v": "GTA 5"}.get(g.lower(), g)


STOCK_TITLE = re.compile(r"[|\[\]🔴🚨]|(^|\s)!\w+|\bday \d+\b|^highlight from\b", re.I)


def proven_clips(fresh):
    """Moments from the last few days that viewers already proved: many views on the viewer clip, most viewed first.

    2026-12-22: a month after launch, a 3-hour-old GTA 6 clip almost never has 150 views yet, so the "be first" pass
    found nothing on most runs (Dec 20: 0 clips from 52 runs) while clips with 500 to 50,000 views went unused.
    The bar here is higher than for fresh ones, and every clip still has to pass the same payoff, viral and safety checks."""
    clips = [c for c in twitch.top_clips(CONFIG.get("proven_hours", 72)) if (c.get("view_count") or 0) >= CONFIG.get("proven_min_views", 500)]
    have = {c["id"] for c in fresh}
    titles = [(c.get("broadcaster_id"), c.get("title")) for c in clips]
    out = []
    for c in clips:
        if c["id"] in have:
            continue
        t = c.get("title") or ""
        # Twitch fills in the stream's own title when the viewer writes none: it says nothing about the moment.
        if STOCK_TITLE.search(t) or titles.count((c.get("broadcaster_id"), t)) > 1:
            if is_blocked(t) or RISKY.search(t):
                continue
            t = ""
        out.append({**c, "title": t, "_proven": True})
    return out


def waiting(queue, bid):
    """Clips of this brand that are ready and not posted anywhere yet."""
    from post_queue import postable
    return sum(1 for q in queue if (q.get("brand") or "default") == bid and not posted_somewhere(q)
               and any(postable(q, p) for p in ("instagram", "facebook", "threads")))


def posted_somewhere(q):
    from post_queue import posted_elsewhere
    return posted_elsewhere(q.get("posted") or {}, "")


def main():
    if not twitch.has_keys():
        log("twitch: no TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET saved yet, skipping")
        return
    from cliponce.brands import load_brands
    seen, queue = load("seen.json", {}), load("queue.json", [])
    for brand in load_brands():
        if brand.get("paused"):
            log(f"{brand['name']}: paused, no new clips")
            continue
        if not brand.get("legacy") and not brand.get("game") and not brand.get("creators"):
            log(f"{brand['name']}: no game or creators set yet, skipping")
            continue
        try:
            run_brand(brand, seen, queue)
        except Exception as e:
            log(f"{brand['name']}: autopilot failed: {e}")
        if not brand.get("legacy") and brand.get("creators"):
            try:
                run_vods(brand, seen, queue)
            except Exception as e:
                log(f"{brand['name']}: past streams failed: {e}")


def run_brand(brand, seen, queue):
    legacy = brand.get("legacy")
    bid = "default" if legacy else brand["id"]
    pre = "" if legacy else bid[:8] + ":"  # seen keys per brand, so two brands can use the same moment
    names = [g.strip() for g in (brand.get("game") or "").split(",") if g.strip()]
    # One game set on the brand: every clip is that game. Blank or several: each clip uses its own Twitch category.
    game = (short_game(names[0]) if len(names) == 1 else "") if not legacy else "GTA 6"
    games = None if legacy else (names or None)
    creators = None if legacy else (brand.get("creators") or None)
    tag = "#" + re.sub(r"[^A-Za-z0-9]", "", game) if game else "#Gaming"
    log(f"--- {brand['name']}: {game}{' from ' + ', '.join(creators) if creators else ''}")
    # Runs every 30 minutes. Goal: be FIRST. Only moments from the last few hours, ranked by how fast
    # viewers are piling onto them (views per hour), big creators first, a couple per run.
    todays = [q for q in queue if q.get("created") == today() and str(q.get("id", "")).find("_tw_") > 0 and (q.get("brand") or "default") == bid]
    per_day = CONFIG.get("clips_per_day", 10) if legacy else max(list((brand.get("caps") or {}).values()) + [1]) + 2
    target = max(0, min(CONFIG.get("fresh_per_run", 2), per_day - len(todays)))
    made = 0
    per_streamer, min_views = CONFIG.get("twitch_per_streamer", 2), CONFIG.get("twitch_min_views", 80)
    min_vph = CONFIG.get("twitch_min_views_per_hour", 60)
    used = {}
    for q in todays:
        used[q.get("creator", "")] = used.get(q.get("creator", ""), 0) + 1
    work = OUT / today()
    now = time.time()
    clips = twitch.top_clips(CONFIG.get("fresh_hours", 3) * (1 if legacy or not creators else 8), games=games, creators=creators)
    stock = CONFIG.get("proven_stock", 3) if legacy else 0
    if stock and waiting(queue, bid) < stock:
        try:
            clips += proven_clips(clips)
        except Exception as e:
            log("twitch: proven moments lookup failed:", e)
    for c in clips:
        try:
            age_h = max(0.25, (now - dt.datetime.strptime(c["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()) / 3600)
        except Exception:
            age_h = 3
        c["_age_h"], c["_vph"] = age_h, (c.get("view_count") or 0) / age_h
    prio = [x.lower() for x in (CONFIG.get("twitch_priority", []) if legacy else (creators or []))]
    clips.sort(key=lambda c: (1 if c.get("_proven") else 0, 0 if (c.get("broadcaster_name") or "").lower().replace(" ", "") in prio else 1, -(c.get("view_count") or 0) if c.get("_proven") else -c["_vph"]))
    tries = 0
    log(f"twitch: {len(clips)} {game} clips from the last {CONFIG.get('fresh_hours', 3)} h, making up to {target}")
    for c in clips:
        if made >= target:
            break
        cid, who, title = c["id"], c.get("broadcaster_name") or "", c.get("title") or ""
        # The game actually on screen: the brand's game, else this clip's own Twitch category (never a guess).
        cgame = game or short_game(twitch.game_name(c.get("game_id")))
        ctag = "#" + re.sub(r"[^A-Za-z0-9]", "", cgame) if cgame and not headline.non_game(cgame) else "#Gaming"
        key = pre + "tw:" + cid
        vodkey = pre + f"twvod:{c.get('video_id')}:{int((c.get('vod_offset') or 0) // 60)}"
        # Many viewers clip the same moment; while the VOD offset is not known yet, group by streamer and 3 minutes.
        momkey = pre + f"twmom:{c.get('broadcaster_id')}:{(c.get('created_at') or '')[:15]}{int((c.get('created_at') or '0000000000000000')[15:16] or 0) // 3}"
        if key in seen or vodkey in seen or momkey in seen:
            continue
        if not (creators and (c.get("broadcaster_name") or "").lower().replace(" ", "") in prio) and \
                not c.get("_proven") and ((c.get("view_count") or 0) < min_views or c["_vph"] < min_vph):
            continue
        langs = CONFIG.get("twitch_languages", ["en"])
        if langs and (c.get("language") or "en").split("-")[0] not in langs:
            continue
        if is_blocked(title) or RISKY.search(title) or who.lower() in SKIP_CHANNELS or is_secondhand(title, who):
            continue
        # Stay well away from a part of a stream we already held back (same VOD, within 30 minutes).
        if c.get("video_id") and any(h.get("video_id") == c["video_id"] and abs((h.get("start") or 0) - (c.get("vod_offset") or 0)) < 1800
                                     for h in queue if h.get("held")):
            continue
        if used.get(who, 0) >= per_streamer:
            continue
        if c.get("_proven"):
            # Only top up the waiting stock, and look at a few per run so the job never runs into its time limit.
            if waiting(queue, bid) >= stock or tries >= CONFIG.get("proven_tries", 5):
                break
            tries += 1
        seen[key] = seen[vodkey] = seen[momkey] = today()
        handle = who.replace(" ", "")
        dur = float(c.get("duration") or 30)
        name = f"{today()}_tw_{safe_name(handle, 24)}_{cid[:20]}" + ("" if legacy else "_" + bid[:6])
        try:
            src = None
            if c.get("video_id") and c.get("vod_offset") is not None:
                # vod_offset is where the viewer's clip ENDS in the broadcast, not where it starts (checked by matching
                # the sound of 13 clips, 2026-12-22). Before that every cut began right after the moment.
                start = max(0, float(c["vod_offset"]) - dur - 6)
                end = start + min(dur + 12, 66)
                src_url = f"https://www.twitch.tv/videos/{c['video_id']}"
                try:
                    # A VOD of a stream that is still live can be very slow; don't let one clip stall the run.
                    src = render.download_section(src_url, start, end, work / "src" / name, timeout=240)
                except Exception as e:
                    log("VOD cut too slow or failed, using the viewer clip of this moment:", str(e)[-200:])
            if src is None:
                start, end, src_url = 0, min(dur, 58), c["url"]
                src = render.download_section(src_url, 0, end, work / "src" / name)
            length = end - start
            cues = transcribe(src)
            said = " ".join(x[2] for x in cues)
            if is_blocked(said) or RISKY.search(said):
                log("skipped, adult or unsafe talk in the clip:", title)
                continue
            # 2026-12-14 (Tyler): every clip needs a reason. No payoff we can name in the moment, no clip.
            why = payoff.find(cues, title, "", views=c.get("view_count") or 0, vph=c["_vph"],
                              strong_views=min_views * 4, strong_vph=min_vph * 4)
            if not why:
                log("skipped, no clear payoff in the moment:", who, "|", title[:60])
                continue
            # 2026-12-17 (Tyler): only the moments that can go viral, cut down to their best part.
            vs, vnote = viral.score(cues, why, views=c.get("view_count") or 0, vph=c["_vph"])
            # Older moments all have many views, so the views alone must not carry one over the line: a filler word
            # ("missed", "crazy") plus views is not a payoff the title can honestly name.
            if not viral.good_enough(vs) or (c.get("_proven") and vs < CONFIG.get("proven_viral_min", 34)):
                log(f"skipped, viral score {vs} too low ({vnote}):", who, "|", title[:60])
                continue
            src, cues, length, cut_off, at = viral.tighten(src, cues, length, why, near=max(0.0, float(c["vod_offset"]) - dur - start) if src_url != c["url"] else None)
            start, end = start + cut_off, start + cut_off + length
            kind = why["kind"]
            quote = max((x[2] for x in cues), key=len, default="")[:90]
            pname = thumb.pretty_name(who)
            pk = package(cues, who, cgame, title, "", cid, queue, bid, src, length, kind, why)
            hook = pk["hook"]
            ass = work / (name + ".ass")
            render.build_ass(cues, 0, length, hook, f"{pname} on Twitch", ass)
            out = render.render(src, ass, work / (name + ".mp4"), length, kind=kind, game=cgame or "the game",
                                brand=brand.get("name") or "", context=pk.get("line", ""), seed=name)
        except Exception as e:
            log("twitch render failed:", e)
            continue
        quote = max((x[2] for x in cues), key=len, default="")[:90]
        cap = "\n".join(x for x in [f"{pk['title']} {EMOJI.get(kind, '🎮')}", pk["line"],
                                   f"🎥 Credit: {pname} (twitch.tv/{handle.lower()})", ("#GTA6 #GTAVI #Twitch #Gaming" if legacy else f"{ctag} #Twitch #Gaming")] if x)
        meta = {"id": name, "video_id": c.get("video_id"), "source": src_url, "creator": who, "handle": handle,
                "start": start, "end": end, "kind": kind, "score": c.get("view_count"),
                "why": f"{why['kind']}: {why['proof']} ({c['_age_h']:.1f} h old)"[:160], "reason": why, "viral": vs, "viral_why": vnote,
                "caption": cap, "title": pk["title"][:95], "desc": pk["line"], "headline_by": pk["by"], "namehook": True,
                "created": today(), "made_at": int(time.time()), "fresh": not c.get("_proven"), "hook": hook, "posted": {}, **({} if legacy else {"brand": bid, "game": cgame})}
        cover = thumb.cover_for(src, work / (name + "_cover.jpg"), title, quote, kind, f"{pname} on Twitch",
                                length, around=at, hook=hook)
        if os.environ.get("GITHUB_ACTIONS"):
            from cliponce.publish import host
            try:
                if cover:
                    meta["thumb"] = host(cover, "clips-" + today())
                meta["url"] = host(out, "clips-" + today())
            except Exception as e:
                log("could not host clip:", e)
        queue.append(meta)
        used[who] = used.get(who, 0) + 1
        made += 1
        log("clip ready:", name, kind, c.get("view_count"), "views |", title)
        save("seen.json", seen)
        save("queue.json", queue)
    save("seen.json", seen)
    save("queue.json", queue)
    log(f"done: {made} new Twitch clips")


def _secs(d):
    """Twitch video duration like '3h2m10s' -> seconds."""
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", d or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0


def run_vods(brand, seen, queue):
    """Past streams: for each followed creator, go through their saved Twitch broadcasts (newest first),
    find the moments viewers clipped (or, with few viewer clips, the loudest reactions in the audio),
    and cut them from the broadcast. Fills whatever is left of the brand's daily clip budget, a few per run,
    so a backlog of old streams turns into a steady stream of posts."""
    from link_job import peaks
    bid, pre = brand["id"], brand["id"][:8] + ":"
    names = [g.strip() for g in (brand.get("game") or "").split(",") if g.strip()]
    game = short_game(names[0]) if len(names) == 1 else ""  # past streams: the moment's game is unknown otherwise
    tag = "#" + re.sub(r"[^A-Za-z0-9]", "", game) if game else "#Gaming"
    per_day = max(list((brand.get("caps") or {}).values()) + [1]) + 2
    todays = [q for q in queue if q.get("created") == today() and (q.get("brand") or "default") == bid]
    target = max(0, min(CONFIG.get("vod_per_run", 2), per_day - len(todays)))
    if not target:
        log(f"{brand['name']}: past streams, daily budget already used")
        return
    pending = load("vod_moments.json", {})
    mine = [m for m in pending.get(bid, []) if (pre + f"twvod:{m['video_id']}:{int(m['offset'] // 60)}") not in seen]
    work = OUT / today()
    if len(mine) < target:
        # Scan one more broadcast we have not looked at yet.
        users = twitch.get("/users", login=[c.lower() for c in brand["creators"]][:100])
        for u in users:
            vids = twitch.get("/videos", user_id=u["id"], type="archive", first=20)
            fresh = [v for v in vids if (pre + "vodscan:" + v["id"]) not in seen and _secs(v.get("duration")) >= 300]
            if not fresh:
                continue
            v = fresh[0]
            seen[pre + "vodscan:" + v["id"]] = today()
            dur = _secs(v.get("duration"))
            marks = []
            try:
                end = (dt.datetime.strptime(v["created_at"], "%Y-%m-%dT%H:%M:%SZ") + dt.timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
                for c in twitch.get("/clips", broadcaster_id=u["id"], started_at=v["created_at"], ended_at=end, first=100):
                    if str(c.get("video_id")) == str(v["id"]) and c.get("vod_offset") is not None and not is_blocked(c.get("title")):
                        marks.append({"offset": float(c["vod_offset"]), "len": float(c.get("duration") or 25), "title": c.get("title") or "",
                                      "views": c.get("view_count") or 0, "why": f"{c.get('view_count')} views on a viewer clip"})
            except Exception as e:
                log("past stream clip lookup failed:", e)
            if len(marks) < 3:
                # Few viewer clips: listen for the biggest reactions (last 4 hours of the broadcast at most).
                try:
                    a = max(0.0, dur - 4 * 3600)
                    aud = work / "vodaudio" / v["id"]
                    aud.parent.mkdir(parents=True, exist_ok=True)
                    from cliponce.common import run as sh, ytdlp_base
                    sh(ytdlp_base() + ["-f", "audio_only/ba/worst", "-o", str(aud) + ".%(ext)s", "--download-sections", f"*{a:.0f}-{dur:.0f}",
                                       f"https://www.twitch.tv/videos/{v['id']}"], timeout=1500)
                    for t, _, r in peaks(sorted(aud.parent.glob(v["id"] + ".*"))[0], a)[:8]:
                        marks.append({"offset": max(0.0, t - 12), "len": 26, "title": v.get("title") or "", "views": 0, "loud": r, "why": f"big reaction ({r}x louder than usual)"})
                except Exception as e:
                    log("past stream audio scan failed:", str(e)[-200:])
            marks.sort(key=lambda m: -m["views"])
            kept = []
            for m in marks:
                if all(abs(m["offset"] - k["offset"]) > 60 for k in kept):
                    kept.append(m)
            for m in kept[:10]:
                m.update({"video_id": v["id"], "who": u.get("display_name") or u["login"], "vtitle": v.get("title") or ""})
            mine += kept[:10]
            log(f"{brand['name']}: past stream {v['id']} ({v.get('title', '')[:60]}): {len(kept[:10])} moments")
            break
    made = 0
    for m in list(mine):
        if made >= target:
            break
        mine.remove(m)
        vodkey = pre + f"twvod:{m['video_id']}:{int(m['offset'] // 60)}"
        if vodkey in seen:
            continue
        seen[vodkey] = today()
        who, handle = m["who"], m["who"].replace(" ", "")
        title = m["title"] or m["vtitle"]
        name = f"{today()}_tw_{safe_name(handle, 24)}_v{m['video_id']}_{int(m['offset'])}_{bid[:6]}"
        src_url = f"https://www.twitch.tv/videos/{m['video_id']}"
        start = max(0.0, m["offset"] - 6)
        end = start + min(m["len"] + 12, 58)
        try:
            src = render.download_section(src_url, start, end, work / "src" / name, timeout=400)
            length = end - start
            cues = transcribe(src)
            said = " ".join(x[2] for x in cues)
            if is_blocked(said) or RISKY.search(said) or RISKY.search(title):
                log("skipped, adult or unsafe talk in the clip:", title)
                continue
            if not m["views"] and len(said.split()) < 4:
                log("skipped, quiet moment:", name)
                continue
            # A loud spike or a viewer clip only backs up a payoff; the moment itself has to have one.
            why = payoff.find(cues, m["title"] if m["views"] else "", m["vtitle"], views=m["views"], loud=m.get("loud") or 0,
                              strong_views=CONFIG.get("twitch_min_views", 80) * 2)
            if not why:
                log("skipped, no clear payoff in the moment:", name, "|", (m["title"] or "")[:60])
                continue
            vs, vnote = viral.score(cues, why, views=m["views"], loud=m.get("loud") or 0)
            if not viral.good_enough(vs):
                log(f"skipped, viral score {vs} too low ({vnote}):", name, "|", (m["title"] or "")[:60])
                continue
            src, cues, length, cut_off, at = viral.tighten(src, cues, length, why, near=m["offset"] - start)
            start, end = start + cut_off, start + cut_off + length
            kind = why["kind"]
            quote = max((x[2] for x in cues), key=len, default="")[:90]
            pname = thumb.pretty_name(who)
            pk = package(cues, who, game, m["title"] if m["views"] else "", m["vtitle"], name, queue, bid, src, length, kind, why)
            hook = pk["hook"]
            ass = work / (name + ".ass")
            render.build_ass(cues, 0, length, hook, f"{pname} on Twitch", ass)
            out = render.render(src, ass, work / (name + ".mp4"), length, kind=kind, game=game or "the game",
                                brand=brand.get("name") or "", context=pk.get("line", ""), seed=name)
        except Exception as e:
            log("past stream render failed:", str(e)[-300:])
            continue
        cap = "\n".join(x for x in [f"{pk['title']} {EMOJI.get(kind, '🎮')}", pk["line"],
                                   f"🎥 {pname} (twitch.tv/{handle.lower()})", f"{tag} #Twitch #Gaming"] if x)
        meta = {"id": name, "video_id": m["video_id"], "source": src_url, "creator": who, "handle": handle,
                "start": start, "end": end, "kind": kind, "score": m["views"], "why": f"Past stream, {why['kind']}: {why['proof']}"[:160], "reason": why, "viral": vs, "viral_why": vnote,
                "caption": cap, "title": pk["title"][:95], "desc": pk["line"], "headline_by": pk["by"], "namehook": True,
                "created": today(), "made_at": int(time.time()), "fresh": False, "hook": hook, "posted": {}, "brand": bid, "game": game, "past": True}
        cover = thumb.cover_for(src, work / (name + "_cover.jpg"), title, quote, kind, f"{pname} on Twitch", length, around=at, hook=hook)
        if os.environ.get("GITHUB_ACTIONS"):
            from cliponce.publish import host
            try:
                if cover:
                    meta["thumb"] = host(cover, "clips-" + today())
                meta["url"] = host(out, "clips-" + today())
            except Exception as e:
                log("could not host clip:", e)
        queue.append(meta)
        made += 1
        log("past stream clip ready:", name, kind, "|", title[:80])
        save("seen.json", seen)
        save("queue.json", queue)
    pending[bid] = mine[:60]
    save("vod_moments.json", pending)
    save("seen.json", seen)
    save("queue.json", queue)
    log(f"{brand['name']}: {made} past stream clips")


if __name__ == "__main__":
    sys.exit(main())
