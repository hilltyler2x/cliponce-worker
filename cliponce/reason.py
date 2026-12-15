"""Why is this moment worth clipping? (Tyler, 2026-12-14: "clips actually need to have a reason to be clipped".)

`find()` looks at what is said in the moment, the title a viewer gave their clip of it, and how the audience
reacted (viewer clip views, a loudness spike), and names the payoff: a funny reaction, a fail, a scare, a
clutch play, a glitch, a hidden detail, a tip, rage, a hype moment. No payoff it can point to, no clip.
Free and local: regexes over the transcript, no AI calls.
"""
import re

# (type, label used as the clip's kind, pattern in speech or a viewer's clip title, strong single phrases)
PAYOFFS = [
    ("funny", "Funny moment",
     r"\b(ha(ha)+|ahah\w*|lol|lmao+|i'?m (crying|dying|weak)|i can'?t breathe|hilarious|that'?s so funny|stop it|💀|😂|🤣)",
     r"\b(i'?m (crying|dying|weak)|i can'?t breathe|(ha){3,})"),
    ("scare", "Jump scare",
     r"\b(jump ?scare\w*|scared|scary|terrified|what was that|oh my god|omg|ahh+|aah+|creepy|don'?t turn around)\b",
     r"\b(jump ?scare\w*|what was that+)\b"),
    ("fail", "Fail",
     r"\b(oh no+|no no+|i died|we died|wasted|i'?m dead|crash(ed)?|fell|missed|ruined|it'?s over|we'?re done|bro what|fail\w*)\b",
     r"\b(no no no|oh no+ no|i died|wasted|it'?s over)\b"),
    ("clutch", "Clutch play",
     r"\b(let'?s go+|we did it|i did it|clutch|first try|no way that worked|perfect|got away|we won|i won|gg)\b",
     r"\b(let'?s go+|clutch|first try|no way that worked|we did it)\b"),
    ("glitch", "Glitch",
     r"\b(glitch\w*|bug(ged)?|broke the game|stuck|clipp?(ed|ing) through|t-?pose|floating|physics)\b",
     r"\b(glitch\w*|broke the game|clipp?(ed|ing) through)\b"),
    ("secret", "Hidden secret",
     r"\b(easter egg|secret|hidden|did you know|never seen|nobody knows|found (a|the|this)|look at this)\b",
     r"\b(easter egg|secret|did you know|never seen (this|that))\b"),
    ("tip", "Trick",
     r"\b(how to|here'?s how|trick|tip|hack|you can|best way|free money|infinite|unlimited|spawn location|location of)\b",
     r"\b(here'?s how|how to|this trick|best way|free money|infinite)\b"),
    ("rage", "Rage moment",
     r"\b(are you (serious|kidding)|why would|i'?m so mad|this game|rage|come on+|what is this|ridiculous|unbelievable)\b",
     r"\b(are you (serious|kidding( me)?)|i'?m so mad|why would (it|you|they))\b"),
    ("shock", "Insane moment",
     r"\b(no way|what the|what just happened|insane|crazy|bro+|dude|holy|wtf|wait what|are you kidding)\b",
     r"\b(what just happened|wait what|no way+|holy (shit|crap|moly))\b"),
]
_RX = [(t, label, re.compile(p, re.I), re.compile(s, re.I)) for t, label, p, s in PAYOFFS]
VAGUE = re.compile(r"^\W*(\w+\W*){0,2}$")   # "pizza", "dont", "in the wrong": says nothing about the moment


def _title_ok(title, stream_title=""):
    """A viewer's clip title that actually describes the moment (not one or two words, not just the stream title)."""
    t = (title or "").strip()
    return bool(t) and t != (stream_title or "").strip() and not VAGUE.match(t)


def _hits(text):
    out = []
    for t, label, rx, strong in _RX:
        n = len(rx.findall(text))
        s = len(strong.findall(text))
        if n or s:
            out.append((s * 2 + n, t, label, strong.search(text) or rx.search(text)))
    out.sort(key=lambda h: -h[0])
    return out


def find(cues, clip_title="", stream_title="", views=0, vph=0.0, loud=0.0, strong_views=0, strong_vph=0.0):
    """The payoff of this moment, or None when there is nothing to point to.

    Returns {"type", "kind", "proof", "score"}. Rules:
      * speech in the clip names a payoff: two or more hits, or one strong phrase ("I can't breathe", "first try");
      * or the viewer's clip title names a payoff (it is how viewers described the moment);
      * a loudness spike or high viewer-clip views only BACK UP a payoff, they never stand in for one, except
        when the audience signal is very strong (strong_views / strong_vph) AND the viewer title describes the moment.
    """
    said = " ".join(c[2] for c in cues if c and c[2]) if cues else ""
    title = clip_title if _title_ok(clip_title, stream_title) else ""
    speech, named = _hits(said), _hits(title)
    backed = (loud and loud >= 2.2) or (views and strong_views and views >= strong_views) or (vph and strong_vph and vph >= strong_vph)
    pick, proof = None, ""
    if named:
        sc, t, label, m = named[0]
        pick, proof = (t, label), f"viewers titled it “{title[:60]}”"
    if speech:
        sc, t, label, m = speech[0]
        strong = any(rx.search(said) for tt, _, _, rx in _RX if tt == t)
        if (sc >= 2 or strong or backed) and (not pick or pick[0] == t):
            q = m.group(0) if m else ""
            if not pick:
                pick = (t, label)
            proof = (proof + "; " if proof else "") + f"said “{q.strip()[:40]}”"
        elif not pick:
            speech = []
    if not pick and title and backed:
        # The crowd reacted hard and the viewer's title describes the moment: that is a payoff we can name.
        pick, proof = ("shock", "Insane moment"), f"viewers titled it “{title[:60]}”"
    if not pick:
        return None
    if loud and loud >= 2.2:
        proof += f"; {loud:g}x louder than usual"
    if views:
        proof += f"; {views} views on the viewer clip"
    score = (named[0][0] if named else 0) + (speech[0][0] if speech else 0) + (2 if backed else 0)
    return {"type": pick[0], "kind": pick[1], "proof": proof[:150], "score": score}
