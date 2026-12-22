"""Find the moments of a stream worth looking at by listening to the STREAMER, not to chat.

Tyler, 2026-12-21: Hillty1er is a small channel, so chat speed says nothing. The old finder compared loudness with the
two minutes before it, so a mic coming back after a quiet break counted as "2000x louder" and calm talk got clipped.
Here YAMNet (Google's small sound classifier, free, runs on the runner's CPU) labels every second of the broadcast:
laughing, screaming, shouting, gasping. Loudness only counts against the streamer's own normal voice.

This only makes the shortlist. cliponce/judge.py then watches each one and decides."""
import subprocess, urllib.request, zipfile
from pathlib import Path

from .common import ROOT, log

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite"
RATE, WIN = 16000, 15600          # YAMNet hears 0.975 s at a time
WEIGHTS = {"Laughter": 1.0, "Belly laugh": 1.0, "Giggle": .9, "Chuckle, chortle": .9, "Snicker": .8,
           "Screaming": 1.0, "Shout": .9, "Yell": .9, "Bellow": .7, "Whoop": .9, "Gasp": .6, "Cheering": .5}
LAUGH = {"Laughter", "Belly laugh", "Giggle", "Chuckle, chortle", "Snicker"}


def _model():
    p = ROOT / "models" / "yamnet.tflite"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL, tmp)
        tmp.replace(p)
    return p


def listen(media):
    """[{t, laugh, shout, db}] for every ~second of an audio or video file."""
    import numpy as np
    from ai_edge_litert.interpreter import Interpreter
    path = _model()
    labels = zipfile.ZipFile(path).read("yamnet_label_list.txt").decode().split("\n")
    it = Interpreter(str(path), num_threads=2)
    it.allocate_tensors()
    i, o = it.get_input_details()[0], it.get_output_details()[0]
    laugh = [(k, WEIGHTS[n]) for k, n in enumerate(labels) if n in LAUGH]
    shout = [(k, WEIGHTS[n]) for k, n in enumerate(labels) if n in WEIGHTS and n not in LAUGH]
    p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", str(media), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE)
    out, n = [], 0
    while True:
        raw = p.stdout.read(WIN * 2)
        if len(raw) < WIN * 2:
            break
        x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
        it.set_tensor(i["index"], x.reshape(i["shape"]))
        it.invoke()
        s = it.get_tensor(o["index"])[0]
        out.append({"t": n * WIN / RATE, "laugh": float(max(s[k] * w for k, w in laugh)), "shout": float(max(s[k] * w for k, w in shout)),
                    "db": float(20 * np.log10(np.sqrt((x * x).mean()) + 1e-5))})
        n += 1
    p.stdout.close()
    if p.wait() != 0 or not out:
        raise RuntimeError("could not read the stream's audio")
    return out


def _loud_ref(sec):
    """How loud this streamer normally gets: the level only 1 second in 10 goes over (quiet breaks do not lower it)."""
    v = sorted(s["db"] for s in sec if s["db"] > -60)
    return v[int(len(v) * .9)] if v else -20.0


def strength(sec, ref):
    """0..1+ for one second. Talking and game sound over a laugh keep the classifier's numbers low (0.05 is already
    something), so they are scaled up. Loudness alone is mostly game music: it only adds a little."""
    return min(1.0, 4 * max(sec["laugh"], sec["shout"])) + min(.15, max(0.0, sec["db"] - ref) / 60)


def shortlist(sec, n=16, apart=50):
    """The n strongest reactions, at least `apart` seconds from each other: [{at, strength, laugh, shout, over_db}]."""
    if not sec:
        return []
    ref = _loud_ref(sec)
    st = [strength(s, ref) for s in sec]
    roll = [(sum(st[max(0, k - 1):k + 3]), k) for k in range(len(st))]     # a reaction lasts a few seconds
    out = []
    for v, k in sorted(roll, reverse=True):
        if len(out) >= n or v < .5:
            break
        t = sec[k]["t"]
        if any(abs(t - m["at"]) < apart for m in out):
            continue
        near = sec[max(0, k - 1):k + 3]
        out.append({"at": round(t, 1), "strength": round(v, 2), "laugh": round(max(s["laugh"] for s in near), 2),
                    "shout": round(max(s["shout"] for s in near), 2), "over_db": round(max(s["db"] for s in near) - ref, 1)})
    log(f"reactions: {len(out)} loudest reactions of {len(sec)} seconds")
    return out
