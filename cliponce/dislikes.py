"""What Tyler and other users disliked, and why (Tyler, 2026-12-24: "add a dislike button ... it lets you know to remove
clip and find out why it sucks").

state/dislikes.json: {clip id: {brand, at, reasons, note, title, hook, what, video_id, start, undone, review, lesson}}.
- dislike.py writes it when the account page's Dislike button is pressed, and holds the clip.
- dislike_review.py lets the free local model watch the clip and write down what went wrong (`review`, `lesson`).
- the pickers (page_clips.py, own_streams.py) read it: past dislikes go into the model's instructions.
Each brand only learns from its own dislikes."""
import re, time

from .common import load

# Keep the codes the same as DISLIKE in the site's account.html and api/clip.js.
REASONS = {"nothing": "nothing happens", "not_funny": "not funny or interesting", "title": "the title is wrong or bad",
           "timing": "starts or ends at the wrong time", "face": "the streamer's face is not showing",
           "looks": "looks bad (edit, zoom, text)", "unclear": "hard to see, hear or follow"}
CONTENT = {"nothing", "not_funny", "unclear"}  # reasons that say the MOMENT was a bad pick, not how it was cut or titled


def clean(text, n=300):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f]", " ", str(text or ""))).strip()[:n]


def brand_of(x):
    return x.get("brand") or "default"


def active(brand=None, data=None):
    """Dislikes that still stand, newest first."""
    data = load("dislikes.json", {}) if data is None else data
    out = [{**v, "id": k} for k, v in data.items() if not v.get("undone") and (brand is None or brand_of(v) == brand)]
    return sorted(out, key=lambda v: -(v.get("at") or 0))


def why(d):
    """The person's own reasons in words. Empty when they only pressed the button."""
    return "; ".join([REASONS[r] for r in d.get("reasons") or [] if r in REASONS] + ([clean(d["note"], 200)] if d.get("note") else []))


def bad_picks(brand, n=8, data=None):
    """Instruction text for the model that picks moments: what was removed from this page and why. '' when there is nothing."""
    lines = []
    for d in active(brand, data):
        # A clip removed only for its title, cut or look was maybe a good moment: it teaches nothing about picking.
        if (d.get("reasons") and not CONTENT & set(d["reasons"])) and not d.get("note"):
            continue
        what = clean(d.get("what") or d.get("title"), 160)
        reason = why(d) or clean(d.get("lesson"), 160)
        if what and reason:
            lines.append(f"- {what} Removed because: {reason}")
        if len(lines) >= n:
            break
    return "\nThe owner of this page watched these clips and removed them:\n" + "\n".join(lines) if lines else ""


def bad_titles(brand, n=6, data=None):
    out = [clean(d.get("title") or d.get("hook"), 80) for d in active(brand, data) if "title" in (d.get("reasons") or [])]
    return [t for t in out if t][:n]


def same_moment(brand, video_id, start, data=None):
    """True when a disliked clip of this brand shows the same part of the same broadcast: never cut it again."""
    if not video_id or start is None:
        return False
    return any(str(d.get("video_id")) == str(video_id) and abs(float(d.get("start") or 0) - float(start)) <= 60 for d in active(brand, data))


def mark(queue, data, cid, reasons=(), note="", undo=False, now=None):
    """Dislike a clip or take that back. Changes queue and data in place, returns the clip or None when there is none."""
    item = next((q for q in queue if q.get("id") == cid), None)
    now = int(now or time.time())
    if undo:
        if cid not in data or data[cid].get("undone"):
            return None
        data[cid] = {**data[cid], "undone": True, "at": max(now, (data[cid].get("at") or 0) + 1)}
        if item:
            item.update(held=False, disliked=False, disliked_at=data[cid]["at"], why=data[cid].get("was_why") or "")
        return item
    if not item:
        return None
    reasons = [r for r in reasons if r in REASONS]
    was = item.get("why") if not item.get("disliked") else (data.get(cid) or {}).get("was_why")
    data[cid] = {"brand": brand_of(item), "at": now, "reasons": reasons, "note": clean(note), "title": item.get("title") or "",
                 "hook": item.get("hook") or "", "what": (item.get("reason") or {}).get("proof") or "", "video_id": item.get("video_id"),
                 "start": item.get("start"), "url": item.get("url"), "creator": item.get("creator"), "was_why": was or "",
                 "live_on": [p for p, v in (item.get("posted") or {}).items() if isinstance(v, str) and not p.endswith(("_error", "_fails"))
                             and not v.startswith(("skip", "pending", "released"))]}
    # `held` is what every poster (cloud, PC) and the account page already respect.
    item.update(held=True, disliked=True, disliked_at=now, needs_watch=False, remake=False, popups_held=False,
                why=("Disliked: " + (why(data[cid]) or "no reason given"))[:160])
    return item
