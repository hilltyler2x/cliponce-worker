"""Find real faces in a video frame. Free and local: OpenCV's YuNet network (a 230 KB file), with the old Haar
detector as the fallback.

The Haar detector only knows a face looking straight into the camera. From Dec 28 to Jan 1 it threw away 15 of 22
HeyTyClips clips and 5 of 6 caseoh_ clips that the watcher had already approved: a laugh with the head thrown back, a headset,
a dark room. YuNet finds those, and it does not mistake a chess board or a gift box for a face."""
import urllib.request
from pathlib import Path

from .common import log

URLS = ("https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
        "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
FILE = Path("models/yunet.onnx")
_net = None


def _load():
    global _net
    if _net is None:
        import cv2
        try:
            if not FILE.exists() or FILE.stat().st_size < 100_000:
                FILE.parent.mkdir(parents=True, exist_ok=True)
                for u in URLS:
                    try:
                        urllib.request.urlretrieve(u, FILE)
                        if FILE.stat().st_size > 100_000:
                            break
                    except Exception as e:
                        log("face model download:", str(e)[:120])
            _net = cv2.FaceDetectorYN.create(str(FILE), "", (320, 320), 0.6, 0.3, 200)
        except Exception as e:
            log("new face detector not available, using the old one:", str(e)[:150])
            _net = False
    return _net


def ready():
    return bool(_load())


def find(frame):
    """[(x, y, w, h)] of the faces in one BGR frame, biggest first."""
    import cv2
    net, out = _load(), []
    H, W = frame.shape[:2]
    for width in (1280, 480):  # small webcam faces need the big picture, a face that fills the screen the small one
        k = width / W
        img = cv2.resize(frame, (width, max(1, int(H * k))))
        net.setInputSize((img.shape[1], img.shape[0]))
        _, got = net.detect(img)
        for f in (got if got is not None else []):
            x, y, w, h = (float(v) / k for v in f[:4])
            if not any(abs(x + w / 2 - a - c / 2) < max(w, c) * .5 and abs(y + h / 2 - b - d / 2) < max(h, d) * .5 for a, b, c, d in out):
                out.append((x, y, w, h))
    return sorted(out, key=lambda f: -f[2] * f[3])


def sample(video, length=None, n=14):
    """(frame width, frame height, [faces of each sampled frame])"""
    import cv2
    cap = cv2.VideoCapture(str(video))
    fw, fh = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    length = length or (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / (cap.get(cv2.CAP_PROP_FPS) or 30)
    got = []
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000 * length * (i + .5) / n)
        ok, fr = cap.read()
        if ok:
            got.append(find(fr))
    cap.release()
    return fw, fh, got


def _mid(v):
    return sorted(v)[len(v) // 2]


def webcam(video, length, aspect):
    """(x, y, w, h) around a face that keeps its place at the side of a landscape stream, or None."""
    fw, fh, got = sample(video, length)
    if not fw or fw < fh * 1.2 or len(got) < 4:
        return None
    groups = []
    for i, faces in enumerate(got):
        for f in faces:
            cx, cy = f[0] + f[2] / 2, f[1] + f[3] / 2
            # Webcams sit along the edges of a stream layout, faces in the middle of the screen are the game's.
            if not (fh * .05 <= f[3] <= fh * .5) or not (cx < fw * .33 or cx > fw * .67 or cy < fh * .25 or cy > fh * .75):
                continue
            g = next((g for g in groups if abs(g["cx"] - cx) < fw * .06 and abs(g["cy"] - cy) < fh * .1 and .5 < g["h"] / f[3] < 2), None)
            if not g:
                g = {"cx": cx, "cy": cy, "h": f[3], "on": {}}
                groups.append(g)
            g["on"].setdefault(i, f)
    best = max(groups, key=lambda g: len(g["on"]), default=None)
    if not best or len(best["on"]) < max(3, len(got) * .5):
        return None
    x, y, w, h = (_mid([f[k] for f in best["on"].values()]) for k in range(4))
    ch = min(fh, h * 2.1)
    cw = ch * aspect
    if cw > fw:
        cw, ch = fw, fw / aspect
    x0, y0 = min(max(0, x + w / 2 - cw / 2), fw - cw), min(max(0, y + h / 2 - ch * .48), fh - ch)
    log(f"facecam at ({x0:.0f}, {y0:.0f}, {cw:.0f}, {ch:.0f}) in {len(best['on'])}/{len(got)} frames")
    return tuple(int(v) // 2 * 2 for v in (x0, y0, cw, ch))


def whole_picture(video, length, aspect):
    """For a real-life stream there is no webcam corner: the camera itself films the streamer. The left edge of the crop
    (width = height * aspect) that keeps the face in view, or None when a big face is not there most of the time."""
    fw, fh, got = sample(video, length)
    if not fw or len(got) < 4:
        return None
    big = [fs[0] for fs in got if fs and fs[0][3] >= fh * .1]
    if len(big) < len(got) * .6:
        return None
    cw = min(fw, fh * aspect)
    x0 = min(max(0, _mid([f[0] + f[2] / 2 for f in big]) - cw / 2), fw - cw)
    inside = sum(1 for f in big if x0 <= f[0] + f[2] / 2 <= x0 + cw)
    if inside < len(got) * .6:
        return None
    log(f"real-life picture, face in view in {inside}/{len(got)} frames")
    return int(x0) // 2 * 2


def share(video, top, height, smallest, n=10):
    """Part of the sampled frames of a finished clip (0 to 1) with a face inside the given band."""
    import cv2
    cap = cv2.VideoCapture(str(video))
    total, seen, got = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0, 0, 0
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (i + .5) / n))
        ok, fr = cap.read()
        if ok:
            got += 1
            seen += any(f[3] >= smallest for f in find(fr[top:top + height]))
    cap.release()
    return seen / got if got else 0.0
