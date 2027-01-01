"""The clean look for a streamer's own channel (Tyler, 2026-12-21): no subtitles or cards popping up, and a title
people can read.

YouTube and TikTok cover the top 220 px (tabs, search) and the bottom and right side (name, buttons) of a Short, which
hid the old title. Here the title sits on a solid band between the face cam and the gameplay, where no app puts
anything. Face cam and gameplay fill the rest of the screen, and nothing else is drawn on the video."""
import re
from pathlib import Path

from .common import FONTS, log, run
from .render import H, W, _noemoji, detect_facecam, esc

CAM_H, BAND_H = 680, 260                # face cam 0-680, title 680-940, gameplay 940-1920
SOLO_TOP, SOLO_H = 230, 1260            # no face cam: title just under the app's own buttons


def title_lines(text, width=16):
    """One line when it is short, else two balanced lines."""
    w = _noemoji(text).upper().split()
    if len(" ".join(w)) <= width or len(w) < 2:
        return [" ".join(w)]
    cut = min(range(1, len(w)), key=lambda i: max(len(" ".join(w[:i])), len(" ".join(w[i:]))))
    return [" ".join(w[:cut]), " ".join(w[cut:])]


def build_ass(title, length, band_top, path):
    lines = title_lines(title)
    longest = max(len(x) for x in lines)
    # Anton is about a quarter as wide as its size, and its capitals are about 0.6 of it.
    size = max(60, min(152 if len(lines) > 1 else 210, int(990 / (.26 * max(1, longest)))))
    mid = band_top + BAND_H // 2
    ys = [mid] if len(lines) == 1 else [mid - size * .38, mid + size * .38]
    m, s = divmod(length, 60)
    ev = "\n".join(f"Dialogue: 0,0:00:00.00,0:{int(m):02d}:{s:05.2f},Title,,0,0,0,,{{\\pos({W // 2},{y:.0f})}}{esc(x)}" for x, y in zip(lines, ys))
    Path(path).write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,Anton,{size},&H00101010,&H00101010,&H00101010,&H00000000,0,0,0,0,100,100,1,0,1,0,0,5,30,30,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
{ev}
""", encoding="utf-8")


def find_cam(src, length, samples=14):
    """The webcam box (x, y, w, h), or None. detect_facecam misses it when the game is dark or red, so then look again
    at the side columns alone, enlarged and without its contrast step."""
    from . import faces
    if faces.ready():
        return faces.webcam(src, length, W / 520)
    cam = detect_facecam(src, length)
    if cam:
        return cam
    import cv2
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(src))
    fw, fh = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not fw or fw < fh * 1.2:
        return None
    k, col, hits = 1080 / fh, int(fw * .3), []
    for i in range(samples):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * length * (i + .5) / samples)
        ok, fr = cap.read()
        if not ok:
            continue
        for x0 in (0, fw - col):
            g = cv2.resize(cv2.cvtColor(fr[:, x0:x0 + col], cv2.COLOR_BGR2GRAY), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
            hits += [(x0 + x / k, y / k, w / k, h / k) for x, y, w, h in det.detectMultiScale(g, 1.08, 5, minSize=(60, 60), maxSize=(420, 420))]
    cap.release()
    near = lambda a, b: abs(a[0] + a[2] / 2 - b[0] - b[2] / 2) < fw * .04 and abs(a[1] + a[3] / 2 - b[1] - b[3] / 2) < fh * .06
    best = max(([h for h in hits if near(h, m)] for m in hits), key=len, default=[])
    if len(best) < samples * .4:
        return None
    x, y, w, h = (sorted(b[i] for b in best)[len(best) // 2] for i in range(4))
    # Same proportions around the face as detect_facecam: a wide panel with the head in the upper middle.
    H_, W_ = h * 2.0, h * 2.0 * W / CAM_H
    X, Y = min(max(0, x + w / 2 - W_ / 2), fw - W_), min(max(0, y + h / 2 - H_ * .45), fh - H_)
    log(f"facecam found on the second try at ({X:.0f}, {Y:.0f}, {W_:.0f}, {H_:.0f})")
    return int(X), int(Y), int(W_), int(H_)


def _size(src):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(src)])
    return [int(x) for x in re.findall(r"\d+", r.stdout)[:2]]


def render(src, out, title, length, cam="auto"):
    """1080x1920 clip: the streamer's face, the title, the gameplay. Nothing pops up."""
    fw, fh = _size(src)
    if cam == "auto":
        try:
            cam = find_cam(src, length)
        except Exception as e:
            log("facecam check skipped:", e)
            cam = None
    ass = Path(str(out)).with_suffix(".ass")
    band = CAM_H if cam else SOLO_TOP
    build_ass(title, length, band, ass)
    fonts = str(FONTS) if FONTS.exists() else "/usr/share/fonts"
    sub = "subtitles='" + str(ass).replace("'", r"\'").replace(":", r"\:") + "':fontsdir='" + fonts + "'"
    L = f"{length:.2f}"
    even = lambda v: int(v) // 2 * 2
    if cam:
        x, y, w, h = cam
        # Same centre as the detected webcam, cut to the panel's shape without leaving the picture.
        cw = min(w, fw, fh * W / CAM_H)
        ch = cw * CAM_H / W
        cx, cy = min(max(0, x + w / 2 - cw / 2), fw - cw), min(max(0, y + h / 2 - ch / 2), fh - ch)
        gh = H - CAM_H - BAND_H
        gw = min(fw, fh * W / gh)
        # Gameplay from the middle of the screen, moved away from the webcam corner so the face is not shown twice.
        gx = (fw - gw) / 2
        gx = max(gx, min(x + w, fw - gw)) if x + w / 2 < fw / 2 else min(gx, max(0, x - gw))
        fc = (f"[0:v]split[a][b];"
              f"[a]crop={even(cw)}:{even(ch)}:{even(cx)}:{even(cy)},scale={W}:{CAM_H}:flags=lanczos,setsar=1,fps=30[cam];"
              f"[b]crop={even(gw)}:{even(fh)}:{even(gx)}:0,scale={W}:{gh}:flags=lanczos,setsar=1,fps=30[g];"
              f"color=c=0xFFD23D:s={W}x{BAND_H}:r=30:d={L}[band];"
              f"[cam][band][g]vstack=inputs=3:shortest=1,{sub},format=yuv420p[v]")
    else:
        fc = (f"color=c=0x0B0B10:s={W}x{H}:r=30:d={L}[bg];color=c=0xFFD23D:s={W}x{BAND_H}:r=30:d={L}[band];"
              f"[0:v]scale={W}:{SOLO_H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{SOLO_H},setsar=1,fps=30[g];"
              f"[bg][band]overlay=0:{SOLO_TOP}[c0];[c0][g]overlay=0:{SOLO_TOP + BAND_H}:shortest=1,{sub},format=yuv420p[v]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-t", L, "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
         "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-t", L, out],
        timeout=1200)
    ass.unlink(missing_ok=True)
    return out
