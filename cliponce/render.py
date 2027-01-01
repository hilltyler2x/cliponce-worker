"""Download only the needed part of a video and render a 1080x1920 clip with captions and credit."""
import re
import subprocess
from pathlib import Path
from .common import run, ytdlp_base, FONTS, log

W, H = 1080, 1920


def ass_time(t):
    t = max(0, t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def esc(s):
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


TOP, GAME_H = 330, 1260          # hook band on top, gameplay fills the middle, credit band below
YELLOW, PINK = "&H003DD2FF&", "&H008B3DFF&"
PUNCH = re.compile(r"^(insane|crazy|wtf|no|never|first|secret|hidden|glitch|broke|caught|died|dead|how|why|what|police|cops|chase|crash|rage|scared|bro|lol|funny|wait|fastest|best|worst)\W*$", re.I)


def _noemoji(t):
    return re.sub(r"[^\u0000-\uFFFF]|[\u2600-\u27BF\uFE0F]", "", t or "").strip()


def build_ass(cues, start, end, header, credit, path):
    """Pro layout text: a big 2-line hook on top, bold 3-word captions with the spoken word lit up,
    and a pink credit pill at the bottom."""
    header, credit = _noemoji(header), _noemoji(credit)
    ev, L = [], end - start
    for cue in cues:
        s, e, text = cue[0], cue[1], _noemoji(cue[2])
        if e <= start or s >= end or not text:
            continue
        words = [(a, b, _noemoji(w)) for a, b, w in (cue[3] if len(cue) > 3 else []) if _noemoji(w)]
        if not words:  # no word times: spread the words evenly
            ws = text.split()
            step = (e - s) / max(1, len(ws))
            words = [(s + i * step, s + (i + 1) * step, w) for i, w in enumerate(ws)]
        words = [(max(a, start) - start, min(b, end) - start, w) for a, b, w in words if b > start and a < end]
        for i in range(0, len(words), 3):
            chunk = words[i:i + 3]
            for j, (a, b, _) in enumerate(chunk):
                nxt = chunk[j + 1][0] if j + 1 < len(chunk) else max(b, a + 0.25)
                txt = " ".join((("{\\c" + YELLOW + "\\fscx108\\fscy108}" + esc(w).upper() + "{\\r}") if k == j else esc(w).upper())
                               for k, (_, _, w) in enumerate(chunk))
                ev.append(f"Dialogue: 0,{ass_time(a)},{ass_time(nxt)},Cap,,0,0,0,,{txt}")
    words = header.upper().split()
    if len(header) > 16 and len(words) > 2:  # balanced two lines
        tot, acc, cut = len(header), 0, 1
        for i, w in enumerate(words):
            acc += len(w) + 1
            if acc >= tot / 2:
                cut = i + 1
                break
        lines = [words[:cut], words[cut:]]
    else:
        lines = [words]
    hook = "\\N".join(" ".join(("{\\c" + YELLOW + "}" + esc(w) + "{\\c&H00FFFFFF&}") if PUNCH.match(w) else esc(w) for w in ln)
                       for ln in lines if ln)
    longest = max(len(" ".join(ln)) for ln in lines if ln) if words else 1
    fs = max(70, min(124, int(2250 / max(1, longest))))  # as big as fits the width
    ev.append(f"Dialogue: 1,{ass_time(0)},{ass_time(L)},Hook,,0,0,0,,{{\\fs{fs}}}{hook}")
    from .common import CONFIG
    # Tyler, 2026-12-24: "every video have these two! title and subtitles nothing extra". The creator credit lives
    # in the post caption, not on the video. config clip_extras true brings the credit pill and progress bar back.
    if credit and CONFIG.get("clip_extras", False):
        ev.append(f"Dialogue: 1,{ass_time(0)},{ass_time(L)},Credit,,0,0,0,,  {esc(credit)}  ")
    path.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Anton,94,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,1,0,1,8,3,2,70,70,{H - TOP - GAME_H + 150},1
Style: Hook,Anton,98,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,6,0,5,60,60,0,1
Style: Credit,DejaVu Sans,42,&H00FFFFFF,&H00FFFFFF,{PINK},{PINK},1,0,0,0,100,100,0,0,3,14,0,2,60,60,{(H - TOP - GAME_H) // 2 - 30},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ev).replace("Hook,,0,0,0,,", "Hook,,0,0,0,,{\\pos(" + str(W // 2) + "," + str(TOP // 2 + 10) + ")}") + "\n", encoding="utf-8")


def download_section(url, start, end, dest: Path, timeout=900):
    """Fetch just [start, end] of the video at up to 1080p."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmpl = str(dest.with_suffix("")) + ".%(ext)s"
    run(ytdlp_base() + ["-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                        "--download-sections", f"*{start:.1f}-{end:.1f}", "--force-keyframes-at-cuts",
                        "--merge-output-format", "mp4", "-o", tmpl, url], timeout=timeout)
    got = sorted(dest.parent.glob(dest.stem + ".*"))
    if not got:
        raise RuntimeError("download produced no file")
    return got[0]


CAM_H = 520  # facecam panel height when the stream shows the creator's face


def detect_facecam(src, length, samples=10):
    """Find the streamer's webcam in a landscape stream: a face that stays in the same spot across the clip
    (in-game faces move around, a facecam does not). Returns a crop box (x, y, w, h) in source pixels, or None.
    Free and local: OpenCV's bundled face detector, no network."""
    try:
        import cv2
    except Exception:
        return None
    cap = cv2.VideoCapture(str(src))
    fw, fh = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    if not fw or not fh or fw < fh * 1.2:
        cap.release()
        return None  # already vertical or square: nothing to split
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    prof = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    hits = []
    for i in range(samples):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * length * (i + 0.5) / samples)
        ok, fr = cap.read()
        if not ok:
            continue
        g = cv2.equalizeHist(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY))
        mn = int(fh * 0.06)
        found = list(det.detectMultiScale(g, 1.1, 5, minSize=(mn, mn), maxSize=(int(fh * 0.45),) * 2))
        found += list(prof.detectMultiScale(g, 1.1, 5, minSize=(mn, mn), maxSize=(int(fh * 0.45),) * 2))
        # Webcams sit along the edges of a stream layout; faces in the middle of the screen are the game's.
        edge = lambda x, y, w, h: (x + w / 2 < fw * 0.3 or x + w / 2 > fw * 0.7 or y + h / 2 < fh * 0.25 or y + h / 2 > fh * 0.75)
        hits.append([tuple(int(v) for v in f) for f in found if edge(*f)])
    cap.release()
    if len(hits) < 4:
        return None
    # Group face boxes by position; a facecam is one group seen in most frames.
    groups = []
    for fr in hits:
        for (x, y, w, h) in fr:
            cx, cy = x + w / 2, y + h / 2
            for g in groups:
                if abs(g["cx"] - cx) < fw * 0.05 and abs(g["cy"] - cy) < fh * 0.07:
                    g["boxes"].append((x, y, w, h))
                    break
            else:
                groups.append({"cx": cx, "cy": cy, "boxes": [(x, y, w, h)]})
    best = max(groups, key=lambda g: len(g["boxes"]), default=None)
    if not best or len(best["boxes"]) < max(3, int(len(hits) * 0.4)):
        return None
    bs = sorted(best["boxes"], key=lambda b: b[2])
    x, y, w, h = bs[len(bs) // 2]
    cx, cy = x + w / 2, y + h / 2
    # Frame the face like a webcam shot: about 3.2 face widths wide, panel aspect 1080:CAM_H.
    cw = min(fw, w * 3.2)
    ch = cw * CAM_H / W
    if ch > fh:
        ch, cw = fh, fh * W / CAM_H
    x0 = min(max(0, cx - cw / 2), fw - cw)
    y0 = min(max(0, cy - ch * 0.45), fh - ch)
    box = tuple(int(round(v)) // 2 * 2 for v in (x0, y0, cw, ch))
    log(f"facecam found at {box} in {len(best['boxes'])}/{len(hits)} frames")
    return box


class NoFace(RuntimeError):
    """A streamer clip without the streamer's face is never made (Tyler, 2026-12-24)."""


class DeadAir(RuntimeError):
    """A clip where the picture stands still for seconds is never made (Tyler, 2026-12-24: "the video has nothing
    playing for seconds")."""


def still_seconds(video, length=None) -> float:
    """The longest stretch, in seconds, where the whole picture barely changes (face cam and gameplay both still)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video)] + (["-t", f"{length:.2f}"] if length else []) + ["-an", "-vf", "freezedetect=n=0.003:d=1",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    longest = 0.0
    for m in re.finditer(r"freeze_duration: ([0-9.]+)", r.stderr):
        longest = max(longest, float(m.group(1)))
    starts = re.findall(r"freeze_start: ([0-9.]+)", r.stderr)
    ends = re.findall(r"freeze_end: ([0-9.]+)", r.stderr)
    if len(starts) > len(ends):  # still until the very end: ffmpeg prints no duration for it
        try:
            dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                        str(video)], capture_output=True, text=True).stdout.strip())
            if length:
                dur = min(dur, float(length))
            longest = max(longest, dur - float(starts[-1]))
        except ValueError:
            pass
    return longest


def face_shown(video, samples=8):
    """True when a finished vertical clip shows a real face in most frames (the face cam panel). For clips made before
    the face rule: the ones without the streamer's face are held, never deleted."""
    import cv2
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(video))
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    seen = got = 0
    for i in range(samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (i + .5) / samples * 0.8))  # the end card comes last
        ok, fr = cap.read()
        if not ok:
            continue
        got += 1
        g = cv2.equalizeHist(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY))
        if len(det.detectMultiScale(g, 1.1, 5, minSize=(90, 90))):
            seen += 1
    cap.release()
    return got > 0 and seen >= max(2, got * .5)


def face_in_panel(video, samples=8) -> bool:
    """True when the face cam panel under the title (y TOP..TOP+CAM_H) shows a face in at least 3 of 4 sampled frames.
    The face detector sometimes picks a gift box, a chess board or a crowd as the "cam" (Dec 24 clips): those fail here.
    Real-life clips have no panel: there the face is anywhere in the picture."""
    from . import faces
    if faces.ready():
        return faces.share(video, TOP, CAM_H, 80) >= .6 or faces.share(video, TOP, GAME_H, 110) >= .6
    import cv2
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(video))
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    seen = got = 0
    for i in range(samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (i + .5) / samples))
        ok, fr = cap.read()
        if not ok:
            continue
        got += 1
        g = cv2.equalizeHist(cv2.cvtColor(fr[TOP:TOP + CAM_H], cv2.COLOR_BGR2GRAY))
        if len(det.detectMultiScale(g, 1.1, 5, minSize=(80, 80))):
            seen += 1
    cap.release()
    return got > 0 and seen >= got * .75


def render(src: Path, ass: Path, out: Path, length: float, cam="auto", kind="", game="GTA 6", brand="DailyGTA6Info",
           context="", seed=None, lines=None, peak=None, need_face=False, real_life=False):
    """Gameplay zoomed to fill the middle (no blurred bands), dark hook band on top, credit band below,
    a thin progress bar, captions burned in. When the stream shows the creator's face, the facecam gets its own
    panel above the gameplay so viewers see the reaction. `lines` and `peak`: comments written for this very clip and the
    second its payoff happens (cliponce/page_judge.py), instead of stock lines at the loudest second.
    `real_life`: not a game, so the camera that films the streamer may be the whole picture."""
    fontsdir = str(FONTS) if FONTS.exists() else "/usr/share/fonts"
    sub = "subtitles='" + str(ass).replace("'", r"\'").replace(":", r"\:") + "':fontsdir='" + fontsdir + "'"
    L = f"{length:.2f}"
    need_cam = need_face
    if cam == "auto":
        try:
            from .clean import find_cam  # the face detector plus a second look at the side columns (dark or red games)
            cam = find_cam(src, length)
        except Exception as e:
            log("facecam check skipped:", e)
            cam = None
    from .common import CONFIG
    extras = CONFIG.get("clip_extras", False)  # progress bar (Tyler 2026-12-24: title and subtitles, nothing extra)
    middle = "(iw-ow)/2"
    if real_life and not cam:
        from . import faces
        x0 = faces.whole_picture(src, length, W / GAME_H) if faces.ready() else None
        if x0 is not None:
            middle, need_cam = str(x0), False
    if need_cam and not cam:
        # Tyler, 2026-12-24: "the streamer face should always be present". No face cam found, no clip.
        raise NoFace("no streamer face cam in this moment")
    if cam:
        cx, cy, cw, ch = cam
        gh = GAME_H - CAM_H
        # Gameplay without the webcam corner: drop the side the cam sits on, so the face is not shown twice.
        # ffprobe can print "1920," (trailing field separator), which float() rejects: take the first number.
        fw = int(re.search(r"\d+", run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                                         "-of", "csv=p=0", str(src)]).stdout).group(0))
        left = cx + cw / 2 < fw / 2
        gx = min(int(cx + cw * 1.15), fw // 3) if left else 0
        gw = (fw - gx) if left else max(fw * 2 // 3, int(cx - cw * 0.05))
        gx, gw = gx // 2 * 2, gw // 2 * 2
        fc = (f"color=c=0x0B0B10:s={W}x{H}:r=30:d={L}[bg];"
              f"[0:v]split[a][b];"
              f"[a]crop={cw}:{ch}:{cx}:{cy},scale={W}:{CAM_H}:flags=lanczos,setsar=1,fps=30[cam];"
              f"[b]crop={gw}:ih:{gx}:0,scale={W}:{gh}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{gh},"
              f"eq=contrast=1.06:saturation=1.15,setsar=1,fps=30[g];"
              + (f"color=c=0xFFD23D:s={W}x8:r=30:d={L}[pb];" if extras else "") +
              f"color=c=0xFFD23D:s={W}x6:r=30:d={L}[ln];"
              f"[bg][cam]overlay=0:{TOP}:shortest=1[c0];"
              f"[c0][g]overlay=0:{TOP + CAM_H}:shortest=1[c1];"
              f"[c1][ln]overlay=0:{TOP + CAM_H - 3}:shortest=1[c];"
              + (f"[c][pb]overlay=x='-w+w*t/{L}':y={TOP + GAME_H}:shortest=1,{sub}[v]" if extras else f"[c]{sub}[v]"))
    else:
        # Cut first, in the source's own pixels, so `middle` is where the face is.
        fc = (f"color=c=0x0B0B10:s={W}x{H}:r=30:d={L}[bg];"
              f"[0:v]crop='min(iw,ih*{W}/{GAME_H})':ih:{middle}:0,scale={W}:{GAME_H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{GAME_H},"
              f"eq=contrast=1.06:saturation=1.15,setsar=1,fps=30[g];"
              + (f"color=c=0xFFD23D:s={W}x8:r=30:d={L}[pb];" if extras else "") +
              f"[bg][g]overlay=0:{TOP}:shortest=1[c];"
              + (f"[c][pb]overlay=x='-w+w*t/{L}':y={TOP + GAME_H}:shortest=1,{sub}[v]" if extras else f"[c]{sub}[v]"))
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-t", L, "-filter_complex", fc,
         "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-t", L, out], timeout=1200)
    # Tyler, 2026-12-24: "these popping up too is a no" and "bad zoom ins". No commentary cards, sticker, punch-in, replay
    # or end card on any clip: the face cam layout, the title band and the captions are the edit. config clip_popups
    # true brings the old remix edit back.
    from .common import CONFIG
    if need_face and not face_in_panel(out):
        raise NoFace("the face cam panel does not show the streamer's face")
    if need_face:  # the source, not the finished clip: its captions change even when nothing happens
        still = still_seconds(src, length)
        if still >= float(CONFIG.get("dead_air_max", 2.0)):
            raise DeadAir(f"the picture stands still for {still:.1f} s")
    if not CONFIG.get("clip_popups", False):
        return out
    from . import remix
    plain = Path(str(out)).with_name(Path(str(out)).stem + "_plain.mp4")
    Path(str(out)).replace(plain)
    remix.remix(plain, out, kind=kind, game=game or "the game", brand=brand, seed=seed or Path(str(out)).stem,
                context=context, bubble_y=(TOP + CAM_H + 40) if cam else (TOP + 50), fonts_dir=FONTS,
                font="DejaVu Sans", bold_font="Anton" if (FONTS / "Anton-Regular.ttf").exists() else "DejaVu Sans",
                encode=["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k"],
                log=log, own=lines, peak=peak)
    plain.unlink(missing_ok=True)
    return out
