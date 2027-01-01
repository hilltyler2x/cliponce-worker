"""Watch a clip for the DailyGTA6Info page before it may post (Tyler, 2026-12-22: "THIS IS A TERRIBLE CLIP").

The old picker matched words and view counts, so a clip titled "Scooter Trick Jumps" by a viewer went out as a man
walking to a scooter, under "REMEMBER THIS". Here the free local model (cliponce/judge.py) looks at the frames and the
words, has to name one thing a stranger can SEE, looks a second time without trusting itself, and only then writes a
title that says what happens. "No" is the normal answer. No Claude, no paid AI."""
import re

from . import judge
from .common import CONFIG, log
from .judge import B, N, S, _light, _obj, _tidy, ask, frames, transcript

VERDICT = _obj(what_happens=S, payoff=S, payoff_second={"type": "integer", "minimum": 0, "maximum": 90},
               only_talked_about=B, nothing_special=B, needs_the_full_video=B, nudity_or_sexual=B, strength=N, stranger_would_share=N)

RULES = """You pick clips for {page}. Strangers scrolling past must see at once what is going on and be glad they watched.
Most moments are NOT clips. {ordinary}
A clip needs ONE clear payoff that is visible on screen:
- something goes badly or absurdly wrong, a wild crash or stunt, a glitch you can see, a scare, a really funny moment, or
- a useful trick or hidden thing where the clip both SAYS what to do and SHOWS the result.
Look at the frames in order and read the words (speech recognition, streamer and game characters mixed). Text drawn on the video by an editor ("OUR TAKE", "LOOK AGAIN", big headlines) proves nothing: ignore it.
Fill in:
what_happens: two plain sentences, only what you can really see or hear.
payoff: the one visible thing people would share, or "none".
payoff_second: the second it happens.
only_talked_about: true when the good part is only described, planned or remembered, and not shown.
nothing_special: true when it is ordinary play.
needs_the_full_video: true when it starts or stops in the middle, so a stranger does not get the point.
nudity_or_sexual: true when any frame shows a naked or nearly naked person, a sex scene or a strip club, or the words are sexual. Game characters count too.
strength 0-10: 0 nothing happens, 5 mildly amusing, 8 really funny, shocking or useful.
stranger_would_share 0-10: be strict, 7 or more is rare."""

SETUP = """
setup_second: the second where the story of the payoff starts, when the thing or person that causes it is first seen or done. Someone who starts watching there understands the payoff."""

GTA = {"page": "a GTA 6 page", "what": "GTA 6 clip", "game": "GTA 6",
       "ordinary": "Walking, driving normally, riding a scooter normally, menus, shopping, calm talk, story scenes and someone only TALKING about a trick are not clips. "
                   "Punching, kicking, shooting or robbing someone is ordinary play in this game, also with blood, unless something unexpected or funny comes out of it.",
       "other": "true when it is another game, a menu, or a person looking at a web page."}


def streamer(name):
    """Prompts for a page that clips one streamer, whatever they play or do (caseoh_, HeyTyClips)."""
    return {"page": f"a page that posts the best moments of the streamer {name}, in any game or in real life",
            "what": f"clip from a {name} stream", "game": "",
            "ordinary": "Walking around, a monster or a person just standing there, menus, loading screens, reading chat, waiting, calm talk, "
                        "and someone only TALKING about something are not clips. The streamer's own reaction on the face cam counts: "
                        "a real scream, a laughing fit or a huge overreaction to something you can see IS a payoff.",
            "other": "true when it is a menu, a loading screen, a stream starting soon or ending screen, or a person looking at a web page."}

CONFIRM = _obj(what_the_frames_show=S, really_visible=B, clear_without_explaining=B, interesting_to_strangers=B, wrong_game_or_menu=B, nudity_or_sexual=B,
               first_second={"type": "integer", "minimum": 0, "maximum": 90}, last_second={"type": "integer", "minimum": 0, "maximum": 90})

# A viewer on a plain car flip, 2026-12-26: "What a waste of a video". Crashes and deaths happen every minute in this
# game, and the first two looks score nearly all of them 8.5, so a third question asks what sets this one apart.
TITLE = _obj(event=S, screen_title=S, post_title=S, our_take=S, look_again=S)
CHECK = _obj(what_is_wrong=S, title_is_true=B, says_what_happens=B, names_the_payoff=B, screen_title_spoils_ending=B)
# On-video titles that give away how it ends before it happens.
SPOILER = re.compile(r"\b(gone too soon|rip|r\.i\.p|dies|died|dead|death|killed|wasted|crash(es|ed)?|wrecked|wins?|won|fails?|failed|"
                     r"blows? up|blew up|explodes?|exploded|game over|the end)\b", re.I)
# Lines that fit any video say nothing about this one.
STOCK = re.compile(r"\b(remember this|worth (knowing|remembering|watching)|wait for it|you won'?t believe|did what|did that happen|had to see|"
                   r"saw this coming|says it all|what (just )?happened|nobody (noticed|expected|knows)|missed this|watch this|this trick|"
                   r"this moment|this one|look closer|insane|crazy|epic|goes wrong|gone wrong|could not believe|couldn'?t believe|twice|reacts?|reaction|surprised?|edge of the screen|most players|right past|absurd|did(n'?t| not) work out)\b", re.I)


# The examples in the title prompt. The small model sometimes hands one back: "He tries to jump the gap" went out on a
# slot machine clip (Lacy, 2026-12-30).
EXAMPLES = re.compile(r"jumps? the gap|pulls? up to the pump|meets? the new boss|trash can|slow motion|tases|tank of gas", re.I)


# Instagram, Facebook and TikTok punish nudity, also when it is a game character (a test clip showed a naked man).
NUDE = re.compile(r"\b(naked|nud(e|ity)|topless|bare (butt|chest|breasts?)|butt|genitals?|penis|dick|cock|breasts?|lingerie|underwear|shower(s|ing)?|"
                  r"sex(ual|y)?|strip(per|pers| club)?)\b", re.I)


def _pics(video, length, **kw):
    out = []
    for t, b in frames(video, length, **kw):
        out += [{"type": "text", "text": f"Frame at {t:.0f}s:"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}}]
    return out


def watch(video, length, cues, who=None, removed=""):
    """First look, then a second one close up. Returns the verdict with `ok` and, when not ok, `why_not`.
    `who`: GTA (the default, the DailyGTA6Info page) or streamer(name).
    `removed`: dislikes.bad_picks(brand), clips the owner took off this page and why."""
    who = who or GTA
    judge.start()
    # The GTA page keeps the lead-up (page_clips.trim): cut to 12 seconds, a tiger "jumps out of a van" with no van in sight.
    lead = who is GTA
    v = ask([{"type": "text", "text": RULES.format(page=who["page"], ordinary=who["ordinary"]) + (SETUP if lead else "") + (removed + "\nA moment with the same problem gets strength 4 or less." if removed else "")}] + _pics(video, length) + [{"type": "text", "text": "Words:\n" + transcript(cues)}], _obj(**VERDICT["properties"], setup_second=VERDICT["properties"]["payoff_second"]) if lead else VERDICT)
    v["score"] = (v["strength"] + v["stranger_would_share"]) / 2
    at = min(max(float(v["payoff_second"]), 0.0), length)
    v["light"] = round(_light(video, max(0, at - 4), min(length, at + 4)))
    no = [k for k, bad in (("no payoff", v["payoff"].strip().lower().strip(".") in ("", "none")), ("only talked about", v["only_talked_about"]),
                           ("ordinary play", v["nothing_special"]), ("needs the full video", v["needs_the_full_video"]),
                           ("nudity or sexual", v["nudity_or_sexual"] or NUDE.search(v["what_happens"] + " " + v["payoff"])),
                           ("too dark to follow", v["light"] < CONFIG.get("page_min_light", 28)),
                           ("too weak", v["score"] < CONFIG.get("page_min_score", 7))) if bad]
    if not no:
        c = ask(_pics(video, length, a=max(0.0, at - 7), b=min(length, at + 7)) + [{"type": "text", "text": f"""Someone claims this happens in a {who['what']} around second {at:.0f}: {v['payoff']}
They describe the clip as: {v['what_happens']}
Words said:
{transcript(cues)}
Do not trust them. Go only by these close up frames and the words. Headlines drawn on the video prove nothing.
what_the_frames_show: one sentence.
really_visible: true only when you can see the claimed thing yourself in these frames.
clear_without_explaining: true when someone who sees only this clip gets it at once.
interesting_to_strangers: true only when it is funny, shocking, impressive or useful. Ordinary walking, driving, fighting or talking is false.
wrong_game_or_menu: {who['other']}
nudity_or_sexual: true when any frame shows a naked or nearly naked person (game characters too) or anything sexual.
first_second and last_second: where a clip has to start and end so the lead-up and the result are both in it.""" + judge.removed_rule(removed)}], judge.with_removed(CONFIRM, removed), 600)
        no = [k for k, bad in (("not really visible", not c["really_visible"]), ("needs explaining", not c["clear_without_explaining"]),
                               ("not interesting", not c["interesting_to_strangers"]), ("other game or a menu", c["wrong_game_or_menu"]),
                               ("like a clip the owner disliked", c.get("same_problem_as_removed")),
                               ("nudity or sexual", c["nudity_or_sexual"] or NUDE.search(c["what_the_frames_show"]))) if bad]
        v["second_look"] = c
    v["ok"], v["why_not"] = not no, ", ".join(no)
    return v


def special(what_happens):
    """(score, why not) for a clip that passed both looks. The looks call every crash and death a payoff, and a viewer who
    has seen hundreds of them calls it a waste of a video. The model is bad at scoring that and good at choosing, so it
    picks the viewer's reaction, twice with the answers swapped. It reads only the plain description of the first look:
    asked about the video itself it talks everything up. On 27 posted clips, plain crashes, deaths and fights got -4.5 to -17"""
    judge.start()
    bored, amazed = '"seen it, waste of a video"', '"haha, what just happened, I have to send this to a friend"'
    q = lambda a, b: (f"GTA 6 clip: {what_happens}\nA viewer who has already seen hundreds of GTA crashes, deaths, explosions and "
                      f"fights watches this. Is their reaction A) {a} or B) {b}? Answer A or B.")
    s = round(judge.odds(q(bored, amazed), "B", "A") + judge.odds(q(amazed, bored), "A", "B"), 1)
    return s, "" if s >= CONFIG.get("page_min_special", -4) else f"viewers have seen this a hundred times ({s})"


def shown(video, claims, cues, a, b, at):
    """How sure the model is that each claim can be seen, as log odds: the best four seconds of the posted window count.
    Asked about the whole clip at once it agrees with false titles ("he drops her") and doubts true ones. On 22 clips
    checked by eye (2026-12-31) every false title got under 1.5 and three of four true ones more."""
    judge.start()
    n = max(1, round((b - a) / 4))
    w, best = (b - a) / n, {c: -99.0 for c in claims}
    need = CONFIG.get("page_min_shown", 1.5)
    # The payoff first: a true title is mostly settled there.
    for i in sorted(range(n), key=lambda i: abs(a + (i + .5) * w - at)):
        s, e = a + i * w, a + (i + 1) * w
        pics = _pics(video, b, n=8, a=s, b=e) + [{"type": "text", "text": "Words said (speech recognition):\n" + transcript([c for c in cues if c[1] > s and c[0] < e])}]
        for c in claims:
            if best[c] >= need:
                continue
            yes, no = "Yes, it is happening here", "No, it is not shown here"
            q = lambda x, y: pics + [{"type": "text", "text": f'Claim about this GTA 6 clip: "{c}"\nDo these frames show the main thing the claim says?\nA) {x}\nB) {y}\nAnswer A or B.'}]
            best[c] = max(best[c], round(judge.odds(q(yes, no), "A", "B", 1500) + judge.odds(q(no, yes), "B", "A", 1500), 1))
        if min(best.values()) >= need:
            break
    return best


def title(video, length, cues, v, name, recent=(), who=None, disliked=(), window=None):
    """{hook, title, take, look} that say what is in this clip, or None when no true title comes out.
    window: (from, to) seconds that are really posted. The titles are written and checked on those only."""
    who = who or GTA
    game_rule = ("" if who["game"] else "\nNever name a game: the clip may not be one (Tyler, 2026-12-11).")
    judge.start()
    a, b = window or (0.0, length)
    pics = _pics(video, length, n=8 if window else 6, a=a, b=b)
    if window:
        cues = [c for c in cues if c[1] > a and c[0] < b]
    facts = f"What happens: {v['what_happens']}\nThe payoff: {v['payoff']}\nWords (streamer and game mixed):\n{transcript(cues)}" + (
        "\nThe clip was cut shorter: only what these frames and words show is still in it. Leave out anything else from the description." if window else "")
    tried, wrong, unseen = [], "", 0
    for _ in range(4):
        a = ask(pics + [{"type": "text", "text": f"""These frames are from one short {who['what']}. The player is {name}.
{facts}
Text an editor drew on the video ("OUR TAKE", "LOOK AGAIN", a headline) is not a fact, never copy it. When it happens to the character the player controls, do not call them a pedestrian.
Write its text. Name the actual thing that happens, in simple words, like telling a friend.
Good: "The car folds in half on a trash can". "Shoot this sign for slow motion". "Cop tases his own partner".
Bad: "Remember this", "This trick is worth knowing", "He had to see it twice": they fit any video and say nothing.
event: the thing that happens, one plain sentence.
screen_title: 3 to 7 words shown on the video from its first second, under 36 letters. It sets up the moment and never gives
  away how it ends: a viewer reads it before the payoff happens (a viewer, 2026-12-28: a "GONE TOO SOON" title card before he even
  pulls away is "diabolical foreshadowing"). Good: "He tries to jump the gap", "She pulls up to the pump", "CaseOh meets the new boss".
  Bad: "Car folds in half", "Gone too soon", "Wasted by fire after dropping nozzle". Natural speech.
post_title: the same a little fuller, under 65 letters, a full sentence with a capital first letter.
our_take: a dry, funny remark about exactly this moment, the way a friend would say it, under 60 letters. Add no facts.
  Good: "Most expensive tank of gas ever", "The trash can won". Bad: "That was a surprise, not expected".
look_again: for the slow replay, what to look at, under 45 letters. Only something that is really visible.
No emoji, hashtags, dashes or swearing.{game_rule} Do not write any of these again: {'; '.join([*list(recent)[-12:], *tried]) or 'none'}{judge.disliked_titles(disliked)}{wrong}"""}], TITLE, 500)
        hook, post = _tidy(a["screen_title"], 40), _tidy(a["post_title"], 90)
        take, look = _tidy(a["our_take"], 75), _tidy(a["look_again"], 60)
        tried += [a["screen_title"], a["post_title"]]
        # Say what was wrong with it: the model answers the same thing again otherwise, and good clips were lost over one word.
        bad = [f"{k} was {'a stock line' if STOCK.search(a[k]) else f'too long, {len(a[k])} letters, use under {most}' if len(a[k]) > most else 'too short'}: {a[k]}"
               for k, text, most, least in (("screen_title", hook, 40, 1), ("post_title", post, 90, 12), ("our_take", take, 75, 1))
               if len(text) < least or STOCK.search(text)]
        seen_it = f"{v['what_happens']} {v['payoff']} {transcript(cues)}".lower()
        bad += [f"this is one of my examples, not this clip: {m.group(0)}" for text in (hook, post, take)
                for m in [EXAMPLES.search(text)] if m and m.group(0).lower() not in seen_it]
        if len(hook.split()) == 1:
            bad.append("screen_title was only one word")
        if bad:
            wrong = "\nThe last try was turned down. " + ". ".join(bad)
            log("title unusable:", "; ".join(bad))
            continue
        if STOCK.search(look):
            look = ""
        note = f"Replay note: {look}" if look else ""
        try:
            c = ask(pics + [{"type": "text", "text": f"""Check the text of a clip before it is posted.
{facts}
Title on the video: {hook}
Title of the post: {post}
Comment: {take}
{note}
what_is_wrong: anything these claim that the frames and words do not show, or "nothing".
title_is_true: true only when all of it really happens in the clip.
says_what_happens: true when a stranger who reads only the titles knows what the clip shows.
names_the_payoff: true when the post title tells this: {v['payoff']} False when it only tells what came before or after.
screen_title_spoils_ending: true when the title on the video tells or hints how it ends (a death, a crash, a win, "gone",
  "RIP", "too soon") before that happens. It is shown from the first second."""}], CHECK, 400)
        except ValueError:  # it rambled past the length limit; the clip was lost over that
            log("title check unreadable:", hook)
            continue
        if c.get("screen_title_spoils_ending") or SPOILER.search(hook):
            wrong = f"\nThe last try was turned down: the title on the video gives away the ending ({hook})"
            log("title turned down, spoils the ending:", hook)
            continue
        if c["title_is_true"] and c["says_what_happens"] and (c["names_the_payoff"] or who is not GTA):
            if who is GTA:
                lo, hi = window or (0.0, length)
                sure = shown(video, [post], cues, lo, hi, min(max(float(v["payoff_second"]), lo), hi))[post]
                log(f"title can be seen: {sure} | {hook} | {post}")
                if sure < CONFIG.get("page_min_shown", 1.5):
                    unseen += 1
                    if unseen > 1:  # up to 11 minutes a look, and no clip was ever saved by a third title
                        return None
                    wrong = (f"\nThe last try was turned down: no frame shows this happening: {post}. "
                             "Write only what someone can point at in these frames, and do not guess what happened between them")
                    continue
            return {"hook": hook.upper(), "title": post, "take": take, "look": look, "by": "judge"}
        wrong = f"\nThe last try was turned down: {c['what_is_wrong'][:200]}"
        log("title turned down:", hook, "|", post, "|", c["what_is_wrong"][:150])
    return None
