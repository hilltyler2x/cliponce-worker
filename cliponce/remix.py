"""Our own edit on top of every finished vertical clip, so each post is clearly original work and not a repost.

Instagram's original content rules ask for "overlaid text that adds more than a description", "commentary or
perspective that wasn't in the original" and "creative graphics that re-contextualize the clip". Borders, credits,
watermarks and speed changes alone do not count. So every clip gets, on top of the captions and hook it already has:

1. OUR TAKE: a commentary card in our own words in the first seconds (a perspective, not a description).
2. A punch-in zoom plus a reaction sticker with a second comment at the loudest moment of the clip.
3. An instant replay of that moment, slowed down, with a LOOK AGAIN badge and a third comment.
4. A branded end card with a question for the viewers.
5. Small whoosh sounds made here (no outside audio, no voice).

Free and local: ffmpeg only (numpy if present, for finding the peak). No Claude, no AI service, no narration.
This one file is shared by the cloud worker (cliponce/remix.py) and the PC Clipper (F:\\Apps\\Clipper\\remix.py).
"""
import json, os, random, re, shutil, subprocess, tempfile
from pathlib import Path

W, H = 1080, 1920
REPLAY_SPEED = 0.65
OUTRO = 1.6
GAME = "{game}"

# Our commentary. Opinions and reactions only, never invented facts. {game} becomes the clip's game.
TAKES = {
    "glitch": ["Glitches like this rarely survive the next patch.", "Try this one before the next update lands.",
               "Nobody at the studio tested for this.", "This is why launch week is the best week.",
               "Somebody is going to abuse this all weekend."],
    "secret": ["Most players drive right past this.", "The details in {game} are getting ridiculous.",
               "You could play for months and never see this.", "Somebody spent weeks hiding this.",
               "This is the kind of detail nobody talks about."],
    "trick": ["Most people never figure this out.", "Small trick, huge difference.", "Wish we knew this on day one.",
              "This changes how you play.", "Save this for your next session."],
    "funny": ["Nobody could have planned this.", "The timing on this is perfect.", "This is peak {game} chaos.",
              "The reaction is the best part.", "We have watched this way too many times."],
    "cops": ["The cops in {game} do not play around.", "Every chase ends like this eventually.",
             "This escalated in seconds.", "That was way too close."],
    "crash": ["Physics in {game} are on another level.", "That crash looked expensive.", "Nobody walks away from that."],
    "scare": ["Nobody saw that coming.", "That jump scare got us too.", "The sound design sells this."],
    "any": ["This is why we watch the whole stream.", "Moments like this make the game.", "Wait till you see the replay.",
            "This one needs a second look.", "We did not expect this at all."],
}
STICKERS = {"glitch": ["HOW IS THIS LEGAL", "PATCH INCOMING", "BROKEN"], "secret": ["LOOK CLOSER", "RIGHT HERE", "SPOTTED IT"],
            "trick": ["THIS PART", "REMEMBER THIS", "SMART"], "funny": ["NO WAY", "PERFECT TIMING", "NOT READY"],
            "cops": ["TOO CLOSE", "HERE THEY COME"], "crash": ["OUCH", "FULL SEND"], "scare": ["JUMPED", "NOPE"],
            "any": ["THIS MOMENT", "WATCH THIS", "NO WAY"]}
REPLAY_LINES = {"glitch": "Watch exactly when it breaks.", "secret": "Look at the edge of the screen.",
                "trick": "Watch the timing here.", "funny": "Watch it one more time.", "cops": "Watch how fast that turned.",
                "crash": "Look at the impact.", "scare": "Watch the reaction.", "any": "Watch it one more time."}
QUESTIONS = ["Would you try this?", "Did you know about this?", "What would you have done?", "Rate this 1 to 10.",
             "Seen anything like this yet?", "Who should try this next?"]


def topic(kind):
    k = (kind or "").lower()
    for key, words in (("glitch", ("glitch", "bug", "broke", "exploit", "money")), ("secret", ("egg", "secret", "hidden", "detail", "rare", "find")),
                       ("trick", ("trick", "hack", "tip", "how to")), ("cops", ("cop", "police", "chase", "wanted")),
                       ("crash", ("crash", "wreck")), ("scare", ("scare", "jump", "rage", "horror")),
                       ("funny", ("funny", "laugh", "fail", "insane", "reaction"))):
        if any(w in k for w in words):
            return key
    return "any"


def pick_lines(kind, game="GTA 6", seed=None, take=None):
    rnd = random.Random(str(seed))
    t = topic(kind)
    g = (game or "the game").strip()
    from .headline import non_game
    if non_game(game if game != "the game" else ""):
        # Not gameplay (or the game is unknown): neutral commentary that names no game and claims no gameplay.
        pool = [x for x in TAKES["any"] + TAKES["funny"] + TAKES["scare"] if "game" not in x.lower() and "stream" not in x.lower() and "{" not in x]
        return {"take": take or rnd.choice(pool), "sticker": rnd.choice(STICKERS["any"]), "replay": REPLAY_LINES["any"],
                "question": rnd.choice(["What would you have done?", "Rate this 1 to 10.", "Seen anything like this?"]), "topic": "any"}
    f = lambda s: s.replace(GAME, g)
    return {"take": f(take or rnd.choice(TAKES[t] + TAKES["any"][:2])), "sticker": rnd.choice(STICKERS[t]),
            "replay": f(REPLAY_LINES[t]), "question": rnd.choice(QUESTIONS), "topic": t}


def _ff(ffmpeg):
    return ffmpeg or shutil.which("ffmpeg") or "ffmpeg"


def _probe(path, ffprobe):
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(path)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout or "{}")
    return float(j.get("format", {}).get("duration") or 0), any(s.get("codec_type") == "audio" for s in j.get("streams", []))


def find_peak(path, dur, ffmpeg, lo=2.0):
    """Loudest second of the clip (the reaction), not in the first 2 s or the last 1.5 s."""
    try:
        import numpy as np
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             capture_output=True, timeout=120).stdout
        a = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        if a.size < 8000 * 4:
            raise ValueError("short")
        rms = np.sqrt(np.convolve(a * a, np.ones(4000) / 4000, mode="same"))[::800]  # 0.1 s steps
        i0, i1 = int(lo * 10), int(max(lo + 0.5, dur - 1.5) * 10)
        seg = rms[i0:i1]
        if seg.size:
            return (i0 + int(seg.argmax())) / 10.0
    except Exception:
        pass
    return max(lo, dur * 0.55)


def _esc(s):
    return re.sub(r"[{}\\]", "", str(s or "")).replace("\n", " ").strip()


def _wrap(s, n=26):
    out, line = [], ""
    for w in s.split():
        if line and len(line) + 1 + len(w) > n:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        out.append(line)
    return "\\N".join(out[:3])


def _t(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def build_ass(path, D, peak, rlen, lines, brand, bubble_y, font, bold_font):
    T = D + rlen + OUTRO
    pop = "{\\fad(120,120)\\t(0,160,\\fscx106\\fscy106)\\t(160,300,\\fscx100\\fscy100)}"
    cx = W // 2
    ev = [
        # 1. OUR TAKE card
        f"Dialogue: 2,{_t(0.35)},{_t(min(D - 0.5, 4.6))},Tag,,0,0,0,,{{\\pos({cx},{bubble_y})\\fad(150,150)}} OUR TAKE ",
        f"Dialogue: 2,{_t(0.35)},{_t(min(D - 0.5, 4.6))},Bubble,,0,0,0,,{{\\an8\\pos({cx},{bubble_y + 44})}}{pop}{_wrap(_esc(lines['take']))}",
        *([f"Dialogue: 2,{_t(4.9)},{_t(min(peak - 0.4, 10.0))},Tag,,0,0,0,,{{\\pos({cx},{bubble_y})}} CONTEXT ",
           f"Dialogue: 2,{_t(4.9)},{_t(min(peak - 0.4, 10.0))},Bubble,,0,0,0,,{{\\an8\\pos({cx},{bubble_y + 44})}}{pop}{_wrap(_esc(lines['context']))}"]
          if lines.get("context") and min(peak - 0.4, 10.0) - 4.9 >= 2.0 else []),
        # 2. sticker at the peak
        *[f"Dialogue: 3,{_t(peak - 0.1)},{_t(min(D, peak + 1.6))},Sticker,,0,0,0,,{{\\pos({cx},{bubble_y + 60})\\frz4}}{pop}{_esc(lines['sticker'])}" for _ in [0] if lines["sticker"]],
        # 3. replay
        f"Dialogue: 3,{_t(D)},{_t(D + rlen)},Badge,,0,0,0,,{{\\pos({cx},{bubble_y})\\fad(100,100)}} LOOK AGAIN  {int(REPLAY_SPEED * 100)}% ",
        f"Dialogue: 2,{_t(D + 0.2)},{_t(D + rlen)},Bubble,,0,0,0,,{{\\an8\\pos({cx},{bubble_y + 44})}}{pop}{_wrap(_esc(lines['replay']))}",
        # 4. end card
        f"Dialogue: 4,{_t(D + rlen)},{_t(T)},Brand,,0,0,0,,{{\\pos({cx},{H // 2 - 150})\\fad(150,0)}}{_esc(brand).upper()}",
        f"Dialogue: 4,{_t(D + rlen)},{_t(T)},Ask,,0,0,0,,{{\\pos({cx},{H // 2 + 10})\\fad(150,0)}}{_wrap(_esc(lines['question']), 22)}",
        f"Dialogue: 4,{_t(D + rlen + 0.25)},{_t(T)},Follow,,0,0,0,,{{\\pos({cx},{H // 2 + 190})\\fad(150,0)}} FOLLOW FOR MORE ",
    ]
    Path(path).write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Tag,{bold_font},40,&H00101010,&H00FFFFFF,&H003DD2FF,&H003DD2FF,1,0,0,0,100,100,2,0,3,10,0,5,0,0,0,1
Style: Bubble,{font},50,&H00101010,&H00FFFFFF,&H00FFFFFF,&H64000000,1,0,0,0,100,100,0,0,3,18,0,8,0,0,0,1
Style: Sticker,{bold_font},92,&H00FFFFFF,&H00FFFFFF,&H00000000,&H8C000000,1,0,0,0,100,100,2,0,1,9,5,5,0,0,0,1
Style: Badge,{bold_font},44,&H00FFFFFF,&H00FFFFFF,&H008B3DFF,&H008B3DFF,1,0,0,0,100,100,3,0,3,12,0,5,0,0,0,1
Style: Brand,{bold_font},96,&H003DD2FF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,2,0,1,6,0,5,0,0,0,1
Style: Ask,{bold_font},76,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,6,0,5,0,0,0,1
Style: Follow,{font},46,&H00101010,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,3,0,3,16,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ev) + "\n", encoding="utf-8")


def remix(src, out, kind="", game="GTA 6", brand="", seed=None, take=None, context="", bubble_y=560, fonts_dir=None,
          font="DejaVu Sans", bold_font="Anton", ffmpeg=None, ffprobe=None, encode=None, log=print, own=None, peak=None, popups=False):
    """Turn a finished 1080x1920 clip into our edit. Returns the lines used (for the caption and logs).
    popups=False (Tyler, 2026-12-24: "these popping up too is a no"): no text cards, sticker, replay badge or end card.
    The punch-in at the payoff and the slowed replay stay, without any text on them."""
    ffmpeg = _ff(ffmpeg)
    ffprobe = ffprobe or (shutil.which("ffprobe") or str(Path(ffmpeg).with_name(Path(ffmpeg).name.replace("ffmpeg", "ffprobe"))))
    D, has_audio = _probe(src, ffprobe)
    if D < 6:
        raise ValueError(f"clip too short to remix ({D:.1f}s)")
    D = round(D - 0.05, 2)
    lines = pick_lines(kind, game, seed if seed is not None else Path(str(src)).stem, take)
    lines["context"] = re.sub(r"\s*[\u2012-\u2015\u2212]\s*", ", ", context or "")[:120]
    if own:  # comments written for this clip: no stock sticker or second card on top of them
        lines.update({"sticker": "", "context": "", **own})
    if peak is None:
        peak = find_peak(src, D, ffmpeg, lo=min(5.2, D * 0.4))
    peak = min(max(1.5, peak), D - 1.5)
    r0, r1 = max(0.5, peak - 1.4), min(D - 0.1, peak + 1.4)
    rlen = round((r1 - r0) / REPLAY_SPEED, 2)
    outro = OUTRO if popups else 0.0
    T = D + rlen + outro
    tmp = Path(tempfile.mkdtemp())
    try:
        build_ass(tmp / "r.ass", D, peak, rlen, lines, brand or "", bubble_y, font, bold_font)
        fd = str(fonts_dir) if fonts_dir and Path(fonts_dir).exists() else ""
        sub = "subtitles=r.ass" + (":fontsdir='" + fd.replace("\\", "/").replace(":", "\\:") + "'" if fd else "")
        if not popups:
            sub = "null"
        a, b = peak - 0.15, peak + 1.5
        z = f"(1+0.07*clip(min((t-{a:.2f})/0.18\\,({b:.2f}-t)/0.3)\\,0\\,1))"
        fc = (f"[0:v]fps=30,setsar=1,split=3[m0][r0][o0];"
              f"[m0]trim=0:{D},setpts=PTS-STARTPTS,scale=w='2*trunc({W}*{z}/2)':h='2*trunc({H}*{z}/2)':eval=frame,"
              f"crop={W}:{H},setsar=1[m];"
              f"[r0]trim={r0:.2f}:{r1:.2f},setpts=(PTS-STARTPTS)/{REPLAY_SPEED},"
              f"eq=saturation=1.25:contrast=1.08,vignette=PI/5,setsar=1[r];"
              + (f"[o0]trim=start={D - 0.06:.2f},setpts=PTS-STARTPTS,trim=end_frame=1,tpad=stop_mode=clone:stop_duration={OUTRO + 0.2},"
                 f"trim=0:{OUTRO},boxblur=24:3,eq=brightness=-0.32:saturation=0.6,setsar=1[o];"
                 f"[m][r][o]concat=n=3:v=1:a=0,{sub},format=yuv420p[v];" if popups else
                 f"[o0]nullsink;[m][r]concat=n=2:v=1:a=0,format=yuv420p[v];"))
        aud = "[0:a]" if has_audio else f"anullsrc=r=48000:cl=stereo,atrim=0:{D},"
        whoosh = lambda d: (f"anoisesrc=d=0.45:c=pink:a=0.5,highpass=f=500,lowpass=f=6000,afade=t=in:d=0.25,"
                            f"afade=t=out:st=0.25:d=0.2,volume=0.35,adelay={int(d * 1000)}|{int(d * 1000)}")
        if has_audio:
            fc += (f"[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[am0][ar0];"
                   f"[am0]atrim=0:{D},asetpts=PTS-STARTPTS[am];"
                   f"[ar0]atrim={r0:.2f}:{r1:.2f},asetpts=PTS-STARTPTS,atempo={REPLAY_SPEED},volume=0.9[ar];")
        else:
            fc += (f"anullsrc=r=48000:cl=stereo,atrim=0:{D}[am];anullsrc=r=48000:cl=stereo,atrim=0:{rlen}[ar];")
        if popups:
            fc += (f"anullsrc=r=48000:cl=stereo,atrim=0:{OUTRO}[ao];"
                   f"[am][ar][ao]concat=n=3:v=0:a=1[base];"
                   f"{whoosh(a)}[w1];{whoosh(D - 0.2)}[w2];{whoosh(D + rlen - 0.2)}[w3];"
                   f"[base][w1][w2][w3]amix=inputs=4:duration=first:normalize=0,alimiter=limit=0.95,"
                   f"aformat=channel_layouts=stereo,atrim=0:{T:.2f}[a]")
        else:
            fc += (f"[am][ar]concat=n=2:v=0:a=1[base];{whoosh(a)}[w1];{whoosh(D - 0.2)}[w2];"
                   f"[base][w1][w2]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.95,"
                   f"aformat=channel_layouts=stereo,atrim=0:{T:.2f}[a]")
        enc = encode or ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
        cmd = [ffmpeg, "-v", "error", "-y", "-i", str(Path(src).resolve()), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
               *enc, "-r", "30", "-movflags", "+faststart", str(tmp / "out.mp4")]
        r = subprocess.run(cmd, cwd=str(tmp), capture_output=True, text=True, timeout=1800)
        if r.returncode != 0 or not (tmp / "out.mp4").exists():
            raise RuntimeError("remix ffmpeg failed: " + (r.stderr or "")[-600:])
        shutil.move(str(tmp / "out.mp4"), str(out))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"remix: punch-in at {peak:.1f}s, replay {rlen:.1f}s" + (f", take '{lines['take']}', end card {brand}" if popups else ", no pop-ups"))
    return dict(lines, peak=peak, length=T)
