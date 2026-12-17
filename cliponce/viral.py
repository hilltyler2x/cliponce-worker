"""How likely is this moment to go viral, and where exactly is its best part?

Tyler, 2026-12-17: "Make clips of the most exciting parts of the videos that will go viral."

reason.find() already says WHETHER a moment has a payoff. This module adds two things on top, free and local
(no AI calls, no Claude):

  * score(): a 0-100 viral score from the payoff, how the audience reacted (viewer clip views and how fast they
    came in, a loudness spike) and how much real reaction is in the moment (laughing, screaming, "no no no").
    A moment whose only evidence is a filler word ("bro", "dude", "come on", "this game") scores low.
    Clips under config viral_min_score are not made.
  * tighten(): cuts the clip down to its best part. Short clips that hit fast keep viewers to the end,
    and watch-through is what the platforms push. The window is built around the payoff line (or the loudest
    second when nothing is said), starts on a sentence start a few seconds before it, ends just after the
    reaction settles, and lands between 15 and 40 seconds.
"""
import math, re, subprocess
from pathlib import Path

from .common import CONFIG, log, run

# Words streamers say all the time. On their own they say nothing about the moment.
GENERIC = re.compile(r"^(bro+|dude|come on+|this game|you can|what is this|gg|perfect|insane|crazy|what the|omg|oh my god|"
                     r"stuck|fell|missed|scared|scary|tip|physics|floating|look at this|found (a|the|this)|no way|stop it|lol)$", re.I)
# Real reactions you can hear: laughing, screaming, panic, disbelief.
REACT = re.compile(r"\b((ha){2,}h?|ahah\w*|lmao+|i'?m (crying|dying|weak)|i can'?t breathe|a+h{2,}|no no no+|oh no+|"
                   r"what just happened|wait,? wait|let'?s go+|no way+|holy (shit|crap|moly)|are you (serious|kidding))", re.I)

MIN_LEN, MAX_LEN, TRIM_OVER = 15.0, 40.0, 34.0


def _said_word(why):
    m = re.search(r"said “([^”]*)”", (why or {}).get("proof", ""))
    return (m.group(1).strip().lower() if m else "")


def score(cues, why, views=0, vph=0.0, loud=0.0):
    """0-100. Returns (score, short note of what drove it)."""
    if not why:
        return 0, "no payoff"
    said = " ".join(c[2] for c in cues or [] if c and c[2])
    proof = why.get("proof", "")
    titled = "viewers titled it" in proof
    word = _said_word(why)
    react = len(REACT.findall(said))
    generic = bool(word) and bool(GENERIC.match(word)) and not titled and not react
    parts = {
        "payoff": min(why.get("score", 0), 8) * 4,
        "viewer title": 10 if titled else 0,
        "views": min(24, 6 * math.log10(1 + (views or 0))),
        "speed": min(15, 5 * math.log10(1 + (vph or 0))),
        "loud": min(15, max(0.0, ((loud or 0) - 1.5) * 4)),
        "reaction": min(12, react * 3),
        "filler only": -15 if generic else 0,
    }
    s = max(0, min(100, round(sum(parts.values()))))
    top = sorted(((v, k) for k, v in parts.items() if v), reverse=True)[:3]
    return s, ", ".join(f"{k} {v:+.0f}" for v, k in top)


def good_enough(s):
    return s >= CONFIG.get("viral_min_score", 22)


def _loudest(src):
    """Loudest second of the source (0.1 s steps), or None."""
    try:
        import numpy as np
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             capture_output=True, timeout=120).stdout
        a = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        if a.size < 8000 * 3:
            return None
        rms = np.sqrt(np.convolve(a * a, np.ones(4000) / 4000, mode="same"))[::800]
        return float(rms.argmax()) / 10.0
    except Exception:
        return None


def anchor(cues, why, src=None, near=None):
    """Second (in the source) where the payoff happens. Of every spot where the payoff phrase or a real reaction
    is said, the one closest to the loudest second (the biggest reaction), else the loudest second itself.
    `near` is where the viewers' own clip of the moment sits, when known: the loud peak is looked for there."""
    loud = _loudest(src) if src else None
    ref = loud if loud is not None else near
    word = _said_word(why)
    spots = []
    for c in cues or []:
        txt = (c[2] or "").lower()
        if word and word in txt:
            ws = [w for w in ((c[3] if len(c) > 3 else []) or []) if word.split()[0] in w[2].lower()]
            spots += [float(w[0]) for w in ws] or [float(c[0])]
        elif REACT.search(txt):
            spots.append(float(c[0]))
    if near is not None:
        # Never anchor before the moment viewers clipped.
        spots = [t for t in spots if t >= near - 2] or spots
    if spots and ref is not None:
        return min(spots, key=lambda t: abs(t - ref))
    if spots:
        return spots[0]
    return ref


def window(cues, length, at):
    """[start, end] inside [0, length] around `at`: from a sentence start ~9 s before to ~7 s after the reaction."""
    if at is None or length <= TRIM_OVER:
        return 0.0, length
    s = max(0.0, at - 9.0)
    # Start on a sentence start, never mid-word: the latest cue that starts at or before s (or the first after it).
    starts = [c[0] for c in cues if c[0] <= s + 0.2]
    if starts and s - starts[-1] < 4:
        s = max(0.0, starts[-1] - 0.3)
    e = min(length, at + 7.0)
    # End once the line that is running at e has finished (plus a beat), so the punchline is not cut off.
    for c in cues:
        if c[0] <= e < c[1]:
            e = min(length, c[1] + 0.8)
            break
    if e - s < MIN_LEN:
        grow = MIN_LEN - (e - s)
        s = max(0.0, s - grow * 0.4)
        e = min(length, s + MIN_LEN)
        s = max(0.0, e - MIN_LEN)
    if e - s > MAX_LEN:
        e = s + MAX_LEN
    return round(s, 2), round(e, 2)


def shift(cues, s, e):
    """Cues inside [s, e], moved so s is 0."""
    out = []
    for c in cues or []:
        if c[1] <= s or c[0] >= e:
            continue
        words = [(max(0.0, w[0] - s), min(e - s, w[1] - s), w[2]) for w in ((c[3] if len(c) > 3 else []) or []) if s <= w[0] < e]
        out.append((max(0.0, c[0] - s), min(e - s, c[1] - s), c[2], words))
    return out


def tighten(src, cues, length, why, near=None):
    """Cut `src` down to its best part. Returns (src, cues, length, offset, at) where offset is how far into the old
    source the new one starts and `at` is the payoff second in the new one. Unchanged when the clip is already short."""
    at = anchor(cues, why, src, near)
    s, e = window(cues, length, at)
    if s <= 0.05 and e >= length - 0.05:
        return src, cues, length, 0.0, (at if at is not None else length / 2)
    dst = Path(str(src)).with_name(Path(str(src)).stem + "_tight.mp4")
    try:
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s:.2f}", "-i", str(src), "-t", f"{e - s:.2f}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(dst)],
            timeout=600)
    except Exception as ex:
        log("tighten skipped:", str(ex)[-200:])
        return src, cues, length, 0.0, (at if at is not None else length / 2)
    log(f"tightened {length:.0f}s -> {e - s:.0f}s around the payoff at {at:.1f}s")
    return dst, shift(cues, s, e), round(e - s, 2), s, at - s
