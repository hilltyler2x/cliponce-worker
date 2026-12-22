"""Website link job: clip the newest broadcast or video behind a Twitch link, or any video link (YouTube, TikTok,
Google Drive, Dropbox, Frame.io, a direct file ...) pasted for a brand on the account page.

Started by the ClipOnce website (workflow_dispatch with job_id, url, count). Writes its progress and
results to state/jobs/<job_id>.json, which the website reads back.
Twitch channel link -> newest broadcast (the current one when live). VOD link -> that VOD. Clip link -> that clip.
Moments come from viewer-made Twitch clips of that broadcast when Twitch keys are saved, otherwise from
the loudest crowd / streamer reactions in the audio. Captions by Whisper, credit to the streamer.
With JOB_BRAND set (account page "Clip a video link"), the finished clips are also queued for that brand's
accounts, with optional campaign details from JOB_EXTRA: required tags, hashtags, caption text, credit name.
YouTube often blocks GitHub's servers: then the job waits for Tyler's PC (state/pc_link_jobs.json, read by
F:\\Apps\\Clipper\\pc_links.py), which downloads the video and starts this job again with the file."""
import array, json, os, re, subprocess, sys
from cliponce.common import OUT, STATE, log, run, ytdlp_base, safe_name, today, is_blocked
from cliponce import render, thumb, twitch
from cliponce.moments import score_text, EMOJI
from live import transcribe
from twitch_autopilot import kind_for

JOB = re.sub(r"[^A-Za-z0-9-]", "", os.environ.get("JOB_ID", "test"))[:40] or "test"
URL = os.environ.get("JOB_URL", "").strip()
COUNT = max(1, min(int(os.environ.get("JOB_COUNT", "3") or 3), 6))
BRAND = re.sub(r"[^A-Za-z0-9-]", "", os.environ.get("JOB_BRAND", ""))[:40]
try:
    EXTRA = json.loads(os.environ.get("JOB_EXTRA") or "{}") or {}
except Exception:
    EXTRA = {}
CAMPAIGN = bool(EXTRA.get("tags") or EXTRA.get("hashtags") or EXTRA.get("caption"))


def campaign_tags():
    """The campaign's own @tags and #hashtags, plus #AD: Vyro and the FTC require the ad disclosure on every post."""
    words = [w for w in " ".join((EXTRA.get("tags") or []) + (EXTRA.get("hashtags") or [])).split() if w]
    if not any(w.lower() in ("#ad", "#ads", "#sponsored") for w in words + str(EXTRA.get("caption", "")).split()):
        words.append("#AD")
    return words
MAX_SOURCE = 3 * 3600
PRE, POST, MAXLEN = 18, 14, 45
JOBS = STATE / "jobs"


def write(status, **kw):
    JOBS.mkdir(parents=True, exist_ok=True)
    data = {"id": JOB, "url": URL, "status": status, **kw}
    (JOBS / f"{JOB}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    if os.environ.get("GITHUB_ACTIONS"):
        subprocess.run(f"git add state/jobs && git commit -qm 'job {JOB} {status}' && "
                       "for i in 1 2 3 4; do git pull -q --rebase -X theirs && git push -q && break; sleep 3; done",
                       shell=True)


def meta(url):
    r = run(ytdlp_base() + ["-J", "--skip-download", "--playlist-items", "1", url], check=False, timeout=180)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "")[-300:])
    d = json.loads(r.stdout)
    if d.get("_type") == "playlist":
        d = (d.get("entries") or [None])[0]
        if not d:
            raise RuntimeError("no broadcasts found on that channel")
        if not d.get("duration"):
            d = meta(d.get("url") or d.get("webpage_url"))
    return d


def flat(url):
    r = run(ytdlp_base() + ["-J", "--flat-playlist", "--playlist-end", "30", url], check=False, timeout=180)
    if r.returncode != 0:
        return []
    try:
        return json.loads(r.stdout).get("entries") or []
    except Exception:
        return []


LIVE_SECONDS = int(os.environ.get("JOB_LIVE_SECONDS", "900"))


def resolve(url):
    """Return (source info, kind). kind: clip, vod, live (info has local 'file') or clips (info has 'clips')."""
    if not re.search(r"(^|\.)twitch\.tv", url):
        if not BRAND:
            raise ValueError("Only Twitch links work in the cloud right now.")
        return any_video(url), "file"
    if "/clip/" in url or "clips.twitch.tv" in url:
        return meta(url), "clip"
    if re.search(r"/videos/\d+", url):
        return meta(url), "vod"
    ch = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", url).group(1)
    vods = flat(f"https://www.twitch.tv/{ch}/videos?filter=archives&sort=time")
    if vods:
        return meta(vods[0].get("url") or f"https://www.twitch.tv/videos/{vods[0]['id'].lstrip('v')}"), "vod"
    live = run(ytdlp_base() + ["-J", "--skip-download", f"https://www.twitch.tv/{ch}"], check=False, timeout=120)
    if live.returncode == 0:
        info = json.loads(live.stdout)
        if info.get("is_live"):
            write("running", step=f"{ch} is live with no saved broadcasts, recording the next {LIVE_SECONDS // 60} minutes", creator=ch)
            f = OUT / "jobs" / JOB / "live.ts"
            f.parent.mkdir(parents=True, exist_ok=True)
            cmd = " ".join(f"'{c}'" for c in ytdlp_base() + ["-f", "best[height<=1080]/best", "-o", "-", f"https://www.twitch.tv/{ch}"])
            subprocess.run(f"{cmd} | ffmpeg -loglevel error -y -i - -t {LIVE_SECONDS} -c copy '{f}'", shell=True, timeout=LIVE_SECONDS + 300)
            if f.exists() and f.stat().st_size > 1_000_000:
                info["file"], info["duration"] = str(f), LIVE_SECONDS
                return info, "live"
    clips = [c for c in flat(f"https://www.twitch.tv/{ch}/clips?filter=clips&range=7d") if c.get("url")]
    clips.sort(key=lambda c: -(c.get("view_count") or 0))
    if clips:
        return {"uploader": ch, "title": f"{ch}'s top Twitch moments this week", "webpage_url": f"https://www.twitch.tv/{ch}",
                "clips": clips[:COUNT]}, "clips"
    raise RuntimeError(f"{ch} has no saved broadcasts or clips to work from, and is not live right now.")


def cut_local(f, start, end, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    out = dest.with_suffix(".mp4")
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", f, "-t", f"{end - start:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-c:a", "aac", out], timeout=600)
    return out


def clip_markers(info):
    """Viewer clips of this exact broadcast, as (offset seconds, title, views)."""
    if not twitch.has_keys():
        return []
    try:
        login = (info.get("uploader_id") or info.get("uploader") or "").lower()
        users = twitch.get("/users", login=login)
        if not users:
            return []
        vid = str(info.get("id", "")).lstrip("v")
        out = []
        for c in twitch.get("/clips", broadcaster_id=users[0]["id"], first=100):
            if str(c.get("video_id")) == vid and c.get("vod_offset") is not None and not is_blocked(c.get("title")):
                out.append((float(c["vod_offset"]) - float(c.get("duration") or 20) * 0.4, c.get("title") or "", c.get("view_count") or 0))
        return sorted(out, key=lambda x: -x[2])
    except Exception as e:
        log("twitch clip lookup failed:", e)
        return []


def loud_markers(info, work):
    """Loudest reaction spikes in the broadcast audio (last 4 hours at most)."""
    dur = float(info.get("duration") or 0)
    a = max(0.0, dur - 4 * 3600) if dur else 0.0
    aud = work / "audio"
    args = ["-f", "audio_only/ba/worst", "-o", str(aud) + ".%(ext)s"]
    if dur:
        args += ["--download-sections", f"*{a:.0f}-{dur:.0f}"]
    run(ytdlp_base() + args + [info["webpage_url"]], timeout=3000)
    return peaks(sorted(work.glob("audio.*"))[0], a)


def peaks(f, a=0.0):
    """Reaction spikes in a media file's audio, as (seconds, '', strength)."""
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(f), "-ac", "1", "-ar", "1000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    s = array.array("h", raw[: len(raw) // 2 * 2])
    sec = [(sum(x * x for x in s[i:i + 1000]) / 1000) ** 0.5 for i in range(0, len(s) - 999, 1000)]
    if len(sec) < 60:
        return []
    win = [sum(sec[i:i + 3]) / 3 for i in range(len(sec) - 2)]
    peaks = []
    for i in range(60, len(win) - 10):
        ctx = sorted(win[max(0, i - 120):i])
        base = ctx[len(ctx) // 2] or 1
        peaks.append((win[i] / base, i))
    peaks.sort(reverse=True)
    out = []
    for ratio, i in peaks:
        if ratio < 1.6 or len(out) >= COUNT * 4:
            break
        if all(abs(i - j) > 90 for _, j in out):
            out.append((ratio, i))
    return [(a + i, "", round(r, 2)) for r, i in out]


class NeedPC(Exception):
    """The site blocked GitHub's servers (YouTube's bot check): Tyler's PC downloads it instead."""


BOT_CHECK = re.compile(r"sign in to confirm|not a bot|confirm you.re not|HTTP Error 429|403: Forbidden|login required|cookies", re.I)


def any_video(url):
    """Download a whole video from any link yt-dlp knows, or a direct video file. Returns info with a local 'file'."""
    work = OUT / "jobs" / JOB
    work.mkdir(parents=True, exist_ok=True)
    write("running", step="Downloading the video")
    tmpl = str(work / "source.%(ext)s")
    r = run(ytdlp_base() + ["-J", "--skip-download", "--no-playlist", url], check=False, timeout=180)
    info = {}
    if r.returncode == 0:
        try:
            info = json.loads(r.stdout)
        except Exception:
            info = {}
        if info.get("_type") == "playlist":
            info = (info.get("entries") or [{}])[0] or {}
        if info.get("is_live"):
            raise RuntimeError("That video is live right now. Paste it again once the stream has ended.")
        if float(info.get("duration") or 0) > MAX_SOURCE:
            raise RuntimeError("That video is over 3 hours long. Paste a shorter video.")
        d = run(ytdlp_base() + ["--no-playlist", "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                                "--merge-output-format", "mp4", "-o", tmpl, url], check=False, timeout=3600)
        if d.returncode != 0:
            if re.search(r"(^|\.)(youtube\.com|youtu\.be)$", host_of(url)) and BOT_CHECK.search(d.stderr or ""):
                raise NeedPC(d.stderr[-200:])
            raise RuntimeError("Could not download that video: " + (d.stderr or "").strip().splitlines()[-1][-200:] if (d.stderr or "").strip() else "Could not download that video.")
    else:
        err = (r.stderr or "")
        if re.search(r"(^|\.)(youtube\.com|youtu\.be)$", host_of(url)) and BOT_CHECK.search(err):
            raise NeedPC(err[-200:])
        # Not a page yt-dlp knows: maybe a direct link to a video file (Dropbox ?dl=1, a file host, a Frame.io download link).
        dest = work / "source.bin"
        c = run(["curl", "-sSL", "--fail", "--max-filesize", str(6 * 1024 ** 3), "-A", "Mozilla/5.0", "-o", str(dest), url], check=False, timeout=3600)
        if c.returncode != 0 or not dest.exists() or dest.stat().st_size < 200_000:
            raise RuntimeError("That link is not a video ClipOnce can download. For Frame.io, open the link, press Download and "
                               "paste that download link, or share the file from Google Drive or Dropbox.")
        info = {"title": "", "webpage_url": url}
    files = [f for f in sorted(work.glob("source.*")) if f.suffix not in (".part", ".json", ".ytdl")]
    if not files:
        raise RuntimeError("The download produced no video file.")
    f = files[0]
    probe = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(f)], check=False)
    try:
        pj = json.loads(probe.stdout)
        dur = float(pj["format"]["duration"])
        has_video = any(st.get("codec_type") == "video" for st in pj.get("streams", []))
    except Exception:
        dur, has_video = 0, False
    if not has_video or dur < 5:
        raise RuntimeError("That link did not give a video file ClipOnce can read.")
    if dur > MAX_SOURCE:
        raise RuntimeError("That video is over 3 hours long. Paste a shorter video.")
    info.update(file=str(f), duration=dur, webpage_url=info.get("webpage_url") or url)
    drop_pc_upload(url)
    return info


def drop_pc_upload(url):
    """The PC uploads blocked YouTube videos to a release of this PUBLIC repo only so this job can fetch them.
    Delete that copy as soon as we have it, so nobody else can download the full source video."""
    m = re.match(r"https://github\.com/hilltyler2x/cliponce-worker/releases/download/(pclinks-[\w-]+)/([^/?#]+)$", url or "")
    if not m or not os.environ.get("GITHUB_ACTIONS"):
        return
    r = run(["gh", "release", "delete-asset", m.group(1), m.group(2), "-y"], check=False, timeout=120)
    log("removed the PC's source upload" if r.returncode == 0 else f"could not remove the PC's source upload: {(r.stderr or '')[-200:]}")


def host_of(url):
    m = re.match(r"https?://([^/:?#]+)", url or "")
    return (m.group(1).lower() if m else "")


def site_name(url):
    h = host_of(url)
    for k, v in (("youtube", "YouTube"), ("youtu.be", "YouTube"), ("tiktok", "TikTok"), ("instagram", "Instagram"),
                 ("twitch", "Twitch"), ("kick.com", "Kick"), ("x.com", "X"), ("twitter", "X")):
        if k in h:
            return v
    return ""


def file_markers(info):
    """Best moments in a whole downloaded video: transcript highlights, chapter starts and the loudest reactions."""
    from cliponce import moments
    f, dur = info["file"], float(info.get("duration") or 0)
    marks = []
    cues = transcribe(f) if dur <= 90 * 60 else []
    if cues:
        for m in moments.pick(cues, info.get("chapters") or [], dur, n=COUNT * 2, threshold=3):
            marks.append((m["start"] + PRE, m.get("title") or "", 3.0 + m["score"] / 10))
    for t, _, r in peaks(f):
        if all(abs(t - x[0]) > 60 for x in marks):
            marks.append((t, "", r))
    if len(marks) < COUNT and dur > 60:
        step = dur / (COUNT + 1)
        for i in range(1, COUNT + 1):
            t = step * i
            if all(abs(t - x[0]) > 45 for x in marks):
                marks.append((t, "", 1.0))
    if not marks:
        marks.append((PRE, "", 1.0))  # a short video: one clip from the start
    marks.sort(key=lambda x: -x[2])
    return marks


def queue_for_brand(clips, info, who):
    """Put the finished clips in the brand's posting queue (same schedule, caps and duplicate ledger as autopilot)."""
    if not BRAND or not clips:
        return 0
    from cliponce.common import load, save
    import hashlib, time
    queue = load("queue.json", [])
    have = {q.get("id") for q in queue}
    n = 0
    for c in clips:
        cid = f"{today()}_link_{JOB[:8]}_{c['start']}"
        if cid in have:
            continue
        item = {"id": cid, "url": c["url"], "thumb": c.get("thumb", ""), "creator": who, "handle": who, "kind": c["kind"],
                "source": "" if CAMPAIGN else (EXTRA.get("source_url") or info.get("webpage_url", URL)), "caption": c["caption"], "title": c["title"][:95],
                "desc": c.get("desc", ""), "hook": c.get("hook", ""), "namehook": True, "why": "From a link you pasted: " + (info.get("title") or URL)[:100],
                "created": today(), "made_at": int(time.time()), "fresh": True, "posted": {}, "link_job": JOB,
                **({} if BRAND == "default" else {"brand": BRAND, "game": ""})}
        if CAMPAIGN:
            # Paid campaign (e.g. Vyro): name it so Tyler's PC can list the live posts to submit, tag the campaign's
            # accounts for real (Instagram user tags, YouTube @mentions) and post only where campaigns pay.
            words = campaign_tags()
            item.update(campaign=(EXTRA.get("campaign") or EXTRA.get("source_title") or info.get("title") or URL)[:120],
                        campaign_source=EXTRA.get("source_url") or info.get("webpage_url", URL),
                        campaign_tags=words, ig_user_tags=[w[1:] for w in words if w.startswith("@") and len(w) > 1])
            item["posted"].update(x="skip", threads="skip")
        if c.get("sha1"):
            item["sha1"] = c["sha1"]
        if c.get("reason"):
            item["reason"] = c["reason"]
        queue.append(item)
        n += 1
    save("queue.json", queue)
    log(f"queued {n} clip(s) for brand {BRAND}")
    return n


def wait_for_pc():
    """Hand a YouTube link to Tyler's PC: it downloads the video and starts this job again with the file."""
    from cliponce.common import load, save
    import time
    jobs = load("pc_link_jobs.json", [])
    if not any(j.get("id") == JOB for j in jobs):
        jobs.append({"id": JOB, "url": URL, "count": COUNT, "brand": BRAND, "extra": EXTRA, "at": int(time.time())})
    save("pc_link_jobs.json", jobs[-50:])


GTA6 = re.compile(r"gta ?(6|vi)\b|grand theft auto vi\b", re.I)


def main():
    write("running", step="Downloading the video" if BRAND and "twitch.tv" not in URL else "Finding the newest broadcast")
    work = OUT / "jobs" / JOB
    work.mkdir(parents=True, exist_ok=True)
    try:
        info, kind = resolve(URL)
        who = (EXTRA.get("credit") or info.get("uploader") or info.get("channel") or info.get("uploader_id") or
               ("" if kind == "file" else "streamer"))
        handle = re.sub(r"\s+", "", who)
        title = info.get("title") or ""
        if kind == "clip":
            marks = [(min(float(info.get("duration") or 30), MAXLEN) / 2, title, 0)]
        elif kind == "clips":
            marks = [(i, c.get("title") or "", c.get("view_count") or 0) for i, c in enumerate(info["clips"])]
        elif kind == "live":
            marks = peaks(info["file"])
        elif kind == "file":
            write("running", step=f"Finding the best moments in “{(title or 'your video')[:60]}”", source=info.get("webpage_url"), creator=who)
            marks = file_markers(info)
        else:
            write("running", step=f"Finding the best moments in “{title[:60]}”", source=info.get("webpage_url"), creator=who)
            marks = clip_markers(info)
            if len(marks) < COUNT:
                marks += [m for m in loud_markers(info, work) if all(abs(m[0] - x[0]) > 60 for x in marks)]
        if not marks:
            raise RuntimeError("No standout moments found in that " + ("video." if kind == "file" else "broadcast."))
        clips, tried = [], 0
        for t, ctitle, strength in marks:
            if len(clips) >= COUNT or tried >= COUNT * 3:
                break
            tried += 1
            write("running", step=f"Cutting clip {len(clips) + 1} of {COUNT}", source=info.get("webpage_url"), creator=who, clips=clips)
            src_url = info.get("webpage_url") or URL
            if kind == "clip":
                start, end = 0.0, min(float(info.get("duration") or 30), MAXLEN)
            elif kind == "clips":
                c = info["clips"][int(t)]
                src_url, start, end = c["url"], 0.0, min(float(c.get("duration") or 30), MAXLEN)
            else:
                start = max(0.0, t - PRE)
                end = min(start + PRE + POST, float(info.get("duration") or 1e9))
            name = f"{JOB[:8]}_{safe_name(handle or 'video', 20)}_{int(start)}"
            try:
                if kind == "clips":
                    name = f"{JOB[:8]}_{safe_name(handle, 20)}_c{int(t)}"
                src = (cut_local(info["file"], start, end, work / "src" / name) if kind in ("live", "file")
                       else render.download_section(src_url, start, end, work / "src" / name))
                cues = transcribe(src)
                words = " ".join(c[2] for c in cues)
                from cliponce import reason as payoff
                pay = payoff.find(cues, ctitle, title, views=strength if kind == "clips" else 0,
                                  loud=strength if (kind in ("vod", "live") and not ctitle) else 0)
                if kind in ("vod", "live") and not pay:
                    # 2026-12-14 (Tyler): every clip needs a reason. A loud spike with no payoff in it is skipped.
                    log("no clear payoff, skipping", start)
                    continue
                k = pay["kind"] if pay else kind_for(ctitle + " " + words + " " + title)
                at = None
                if pay:
                    # 2026-12-17 (Tyler): keep only the best part of the moment, so it hits fast and holds viewers.
                    from cliponce import viral
                    src, cues, L, off, at = viral.tighten(src, cues, end - start, pay)
                    start, end = start + off, start + off + L
                quote = thumb._dedupe(max((c[2] for c in cues), key=len, default=""))[:90]
                from cliponce import headline
                pk = headline.make(cues, creator=handle, game="", clip_title=ctitle, stream_title=title, seed=name,
                                   recent=[c.get("hook") for c in clips] + [c.get("title") for c in clips], video=src,
                                   length=end - start, kind=k, stream=kind != "file", reason=pay)
                pname, hook = (thumb.pretty_name(handle) if handle else ""), pk["hook"]
                where = "Twitch" if kind != "file" else site_name(src_url)
                credit = (f"{pname} on {where}" if pname and where else pname or where or "")
                ass = work / (name + ".ass")
                render.build_ass(cues, 0, end - start, hook, credit, ass)
                # Campaign clips carry no end card of ours or the brand's (campaigns forbid other logos and watermarks).
                out = render.render(src, ass, work / (name + ".mp4"), end - start, kind=k, game="the game",
                                    brand="" if CAMPAIGN else EXTRA.get("brand_name", ""), context=pk.get("line", ""), seed=name)
                link = out.name
                cover = thumb.cover_for(src, work / (name + "_cover.jpg"), ctitle, quote, k, credit,
                                        end - start, around=at if at is not None else ((end - start) / 2 if kind == "clips" or kind == "clip" else min(PRE, end - start)), hook=hook)
                poster = cover.name if cover else ""
                if os.environ.get("GITHUB_ACTIONS"):
                    from cliponce.publish import host
                    link = host(out, "jobs-" + today())
                    if cover:
                        poster = host(cover, "jobs-" + today())
                if CAMPAIGN:
                    # Only what the campaign asks for: no hashtags or tags of our own.
                    cap = "\n".join(x for x in [pk["title"], pk["line"], EXTRA.get("caption", ""), " ".join(campaign_tags())] if x)
                elif kind == "file":
                    cap = "\n".join(x for x in [f"{pk['title']} {EMOJI.get(k, '🎬')}", pk["line"],
                                               f"🎥 Credit: {pname}" if pname else "", "#Clips"] if x)
                else:
                    cap = "\n".join(x for x in [f"{pk['title']} {EMOJI.get(k, '🎮')}", pk["line"],
                                               f"🎥 Credit: {pname} (twitch.tv/{handle.lower()})", "#Twitch #Clips" + (" #GTA6" if GTA6.search(title) else "")] if x)
                why = (f"From the chapter “{ctitle}”" if ctitle else
                       f"Biggest reaction: “{quote}”" if quote else "Biggest reaction in the video") if kind == "file" else None
                clips.append({"url": link, "thumb": poster, "kind": k, "reason": pay, "hook": hook, "title": pk["title"], "desc": pk["line"], "start": round(start), "end": round(end), "caption": cap,
                              "why": why or (f"{pay['kind']}: {pay['proof']}" if pay else None) or (f"Viewers clipped this moment: “{ctitle}”" if ctitle else
                                      f"Biggest reaction in the stream: “{quote}”" if quote else "Biggest reaction in the stream")[:140]})
            except Exception as e:
                log("clip failed:", e)
        if not clips:
            raise RuntimeError("Could not cut any clips from that " + ("video." if kind == "file" else "broadcast."))
        # Job file first (its commit pulls the newest state), then the brand queue, saved by sync_state.py (SYNC_ONLY).
        write("done", source=info.get("webpage_url"), creator=who, title=title, clips=clips, queued=len(clips) if BRAND else 0)
        try:
            queue_for_brand(clips, info, who)
        except Exception as e:
            log("queueing for the brand failed:", e)
    except NeedPC as e:
        log("cloud download blocked, handing to the PC:", e)
        write("running", step="YouTube blocked the cloud download, so your PC is fetching the video (it must be on). Clipping starts as soon as it has it")
        wait_for_pc()
    except Exception as e:
        log("job failed:", e)
        write("failed", error=str(e)[:300])


if __name__ == "__main__":
    sys.exit(main())
