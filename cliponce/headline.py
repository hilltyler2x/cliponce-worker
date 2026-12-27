"""Clip-specific headlines: every clip gets its own thumbnail hook, title and one-line description,
written from what actually happens in it (the spoken words, the viewer clip title, a few frames).

No Claude and no paid AI. Two free ways, in order:
1. GitHub Models (free tier, signed in with the workflow's own GITHUB_TOKEN; needs `permissions: models: read`).
   Reads the transcript plus 3 small frames and writes the text. About 20 calls a day, well inside the free limit.
2. A local writer (no network): finds what the clip is about from its words (cops, crash, chase, money, a glitch,
   a scare, a big laugh ...) and picks from many specific lines, never one used for this brand recently.

Rules for every result: no em or en dashes, no @handles, no "X did what?" template, never the same hook twice in a row.
"""
import base64, json, os, random, re, subprocess, tempfile
from pathlib import Path
import requests
from .common import CONFIG, log

TEMPLATE = re.compile(r"did what\??$|just do\??$|can'?t believe this$|was not ready$|^what did .{1,30} just do", re.I)
DASH = re.compile(r"\s*[‒-―−]\s*")


def _clean(t, n):
    t = DASH.sub(", ", str(t or ""))
    t = re.sub(r"@(\w+)", r"\1", t)
    t = re.sub(r"[\"“”]+", "", t) if n <= 40 else t
    t = re.sub(r"\s+", " ", t).strip(" ,.-")
    if len(t) > n:
        t = t[:n].rsplit(" ", 1)[0].rstrip(" ,.-")
    return t


def norm(t):
    return re.sub(r"[^a-z0-9 ]", "", (t or "").lower()).strip()


def too_close(t, recent):
    a = set(norm(t).split())
    if not a:
        return True
    for r in recent:
        b = set(norm(r).split())
        if b and (norm(r) == norm(t) or len(a & b) / max(1, min(len(a), len(b))) >= 0.75):
            return True
    return False


# ---------------------------------------------------------------- 1. GitHub Models (free)

def _frames(video, length, n=3):
    out = []
    if not video or not Path(str(video)).exists():
        return out
    with tempfile.TemporaryDirectory() as d:
        for i in range(n):
            p = Path(d) / f"f{i}.jpg"
            t = max(0.5, length * (i + 1) / (n + 1))
            r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                                "-vf", "scale=512:-2", "-q:v", "6", str(p)], capture_output=True)
            if r.returncode == 0 and p.exists():
                out.append("data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode())
    return out


SYSTEM = """You write short-form video packaging for a gaming clip page. You get one clip: what was said (speech to text, may have errors), the title a viewer gave it, the game, the streamer, and a few frames.
Write text about THIS clip only, naming the concrete thing that happens (the chase, the crash, the glitch, the line that got a laugh). Never generic.
Return JSON only: {"hook": "...", "title": "...", "line": "..."}
hook: 2 to 5 words for the thumbnail and top of the video. Punchy, curious, specific.
title: under 70 characters, a curiosity hook a viewer wants to click, may use the streamer's plain name.
line: one plain sentence (under 140 characters) saying what happens, without spoiling the ending.
Rules: no em dashes or en dashes, no @handles, no hashtags, no emoji, no quotes around the whole thing, no swearing or slurs, nothing sexual.
Do not use these formulas: "X did what?", "What did X just do?", "X can't believe this", "X was NOT ready", "Wait for it", "Watch till the end".
Do not claim facts you cannot see or hear. Do not repeat or closely copy any of the recent headlines listed."""


def _ai(ctx, frames, recent):
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not tok or not os.environ.get("GITHUB_ACTIONS") or not CONFIG.get("headline_ai", True):
        return None
    content = [{"type": "text", "text": ctx + "\n\nRecent headlines on this page (do not reuse):\n" +
                "\n".join("- " + r for r in recent[-25:])}]
    content += [{"type": "image_url", "image_url": {"url": f, "detail": "low"}} for f in frames]
    body = {"model": CONFIG.get("headline_model", "openai/gpt-4.1-mini"), "temperature": 0.9, "max_tokens": 200,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]}
    try:
        r = requests.post("https://models.github.ai/inference/chat/completions", json=body, timeout=60,
                          headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"})
        if r.status_code != 200:
            log("headline: GitHub Models said", r.status_code, r.text[:200])
            return None
        try:
            txt = r.json()["choices"][0]["message"]["content"]
        except Exception:
            log("headline: GitHub Models gave an unexpected answer:", r.headers.get("content-type"), r.text[:200])
            return None
        m = re.search(r"\{.*\}", txt or "", re.S)
        return json.loads(m.group(0)) if m else None
    except Exception as e:
        log("headline: GitHub Models failed:", str(e)[:200])
        return None


# ---------------------------------------------------------------- 2. local writer (no network)

TOPICS = [  # (words in the clip, hooks, titles, line)
    (r"\b(cops?|police|wanted|stars?|swat|sheriff|arrest\w*|handcuff\w*|siren)\b",
     ["COPS SHOWED UP FAST", "THE COPS HAD NO CHANCE", "5 STARS IN SECONDS", "THIS ESCAPE IS ILLEGAL", "LOST THEM SOMEHOW"],
     ["{n} vs the entire police force", "The cops were not ready for {n}", "This {game} police escape makes no sense",
      "{n} got 5 stars in seconds", "How {n} lost the cops in {game}"],
     "{n} ends up with the cops in pursuit in {game}."),
    (r"\b(chase|run(ning)?|escape\w*|getaway|lose them|floor it)\b",
     ["FULL SPEED GETAWAY", "THIS CHASE GOT CRAZY", "NO WAY THAT WORKED", "DON'T LOOK BACK"],
     ["The wildest getaway in {game}", "{n} had to floor it", "This chase went way too far", "{n} somehow got away with it"],
     "A getaway in {game} that goes sideways fast."),
    (r"\b(crash\w*|wreck\w*|flipp?(ed|ing)?|hit (a|the|that)|totaled|airbag|smash\w*)\b",
     ["THAT CRASH THOUGH", "FLIPPED IT", "INSURANCE WON'T COVER THIS", "WORST LANDING EVER", "RIP THE CAR"],
     ["{n} wrecked it in seconds", "That {game} crash was brutal", "The car did not survive this", "{n} and the worst parking job ever"],
     "One wrong turn in {game} and the car pays for it."),
    (r"\b(die[ds]?|dead|death|kill(ed|s)?|wasted|respawn|shot me|one shot)\b",
     ["DID NOT SURVIVE THAT", "WASTED IN SECONDS", "THAT WAS BRUTAL", "GONE TOO SOON"],
     ["{n} did not see that coming", "The fastest death in {game}", "{game} showed {n} no mercy", "That ending was brutal"],
     "Things end badly, and fast, for {n} in {game}."),
    (r"\b(guns?|smg|lmg|rifle|shotgun|pistol|ammo|ammu\w*|weapons?|loadout|rpg|minigun|sniper)\b",
     ["FULLY LOADED", "NEW TOYS UNLOCKED", "THIS LOADOUT THOUGH", "ARMED AND DANGEROUS"],
     ["{n} went shopping for guns in {game}", "This {game} loadout is ridiculous", "{n} found the best guns in {game}", "{n} is way too armed now"],
     "{n} gears up with some serious firepower in {game}."),
    (r"\b(money|cash|bank|rob\w*|heist|steal\w*|stole|store|register|million|dollars?|bucks)\b",
     ["THE HEIST WENT WRONG", "EASY MONEY?", "WRONG STORE TO ROB", "THIS ROBBERY WAS SLOPPY"],
     ["{n}'s robbery did not go to plan", "The easiest money in {game}?", "A {game} heist gone wrong", "{n} tried to rob the wrong place"],
     "{n} goes after some quick cash in {game}."),
    (r"\b(glitch\w*|bug\w*|broke(n)?|stuck|clip(ped)? through|floating|t-?pose|physics)\b",
     ["THE GAME BROKE", "THIS SHOULDN'T WORK", "PHYSICS LEFT THE CHAT", "STUCK FOREVER?"],
     ["{game} completely broke here", "This {game} glitch makes no sense", "{n} broke the game", "The physics in {game} gave up"],
     "{game} does something it definitely should not do."),
    (r"\b(plane|jet|helicopter|heli|fly(ing)?|flew|sky|parachute|airport)\b",
     ["TRIED TO FLY", "PILOT LICENSE REVOKED", "THAT LANDING THOUGH", "SKY HIGH CHAOS"],
     ["{n} should not be allowed to fly", "The worst pilot in {game}", "{n} took to the skies in {game}", "This flight went wrong"],
     "{n} takes to the air in {game}, with mixed results."),
    (r"\b(boat|water|ocean|swim\w*|beach|lake|drown\w*|jet ?ski)\b",
     ["STRAIGHT INTO THE WATER", "BOAT TRIP GONE WRONG", "SWIM FOR IT", "OCEAN CHAOS"],
     ["{n} ended up in the water", "This {game} boat trip went wrong", "Never trust {n} on a boat", "{n} found out what the ocean is like in {game}"],
     "A trip near the water in {game} turns into chaos."),
    (r"\b(gator|alligator|croc\w*|shark|dog|animal|bear|snake|bird|flamingo)\b",
     ["THE WILDLIFE WON", "NATURE IS UNDEFEATED", "WHAT WAS THAT?", "RUN FROM IT"],
     ["{n} vs the wildlife in {game}", "The animals in {game} are not playing", "{n} met the locals", "Nature won this round"],
     "{n} runs into some of the local wildlife in {game}."),
    (r"\b(jump\w*|ramp|stunt|flip|bridge|roof|cliff|ledge|fell|fall(ing)?)\b",
     ["FULL SEND", "THAT JUMP THOUGH", "DID THIS LAND?", "SENT IT OFF THE EDGE"],
     ["{n} sent it and regretted it", "Did {n} make this jump?", "The craziest jump in {game}", "{n} tried the impossible jump"],
     "{n} goes for a jump in {game}. It does not go quietly."),
    (r"\b(scared|scary|jump ?scare|terrif\w*|creepy|ghost|spooky|what was that|oh my god|omg)\b",
     ["GENUINELY SCARED", "WHAT WAS THAT?", "THAT SCARED ME TOO", "DON'T TURN AROUND"],
     ["{n} got genuinely scared", "Something in {game} spooked {n}", "Nobody expected that", "That reaction says it all"],
     "Something catches {n} completely off guard in {game}."),
    (r"\b(lol|lmao|haha\w*|laugh\w*|funny|hilarious|crying|i can'?t breathe)\b",
     ["COULDN'T STOP LAUGHING", "I'M CRYING", "THIS KILLED ME", "TOO FUNNY"],
     ["{n} could not stop laughing at this", "The funniest moment from {n}'s stream", "This got {n} crying laughing", "{game} made {n} lose it"],
     "A moment on {n}'s stream that nobody could keep a straight face through."),
    (r"\b(angry|mad|rage|why (would|did)|are you serious|come on|bro what|stupid|ridiculous)\b",
     ["SO MAD RIGHT NOW", "ARE YOU SERIOUS?", "RAGE MODE ON", "WHY WOULD IT DO THAT?"],
     ["{game} made {n} so mad", "{n} could not believe it", "The moment {n} lost all patience", "{n} vs {game}, round one"],
     "{game} pushes {n} right to the edge."),
    (r"\b(chat|donat\w*|sub(scri\w*)?|raid|viewers?|stream)\b",
     ["CHAT CALLED IT", "CHAT LOST IT", "CHAT WAS RIGHT", "THE CHAT REACTION"],
     ["Chat saw this coming before {n}", "{n}'s chat went wild for this", "Chat could not believe this", "{n} should have listened to chat"],
     "{n} and the chat react to a moment in {game}."),
    (r"\b(secret|hidden|easter egg|found|discover\w*|never seen|first time|did you know)\b",
     ["NOBODY NOTICED THIS", "HIDDEN IN PLAIN SIGHT", "FIRST TIME SEEING THIS", "MOST PLAYERS MISS THIS"],
     ["{n} found something most players miss", "A hidden detail in {game}", "Did you know {game} has this?", "{n} spotted this first"],
     "{n} finds something most {game} players never see."),
    (r"\b(won|win(ning)?|first place|clutch|perfect|let'?s go|finally|did it)\b",
     ["CLUTCH", "ACTUALLY DID IT", "FIRST TRY?", "FINALLY!"],
     ["{n} pulled off the clutch play", "{n} actually did it", "Nobody thought this would work", "The cleanest play in {game}"],
     "{n} pulls something off in {game} that should not have worked."),
]
GENERIC = (["WATCH THE REACTION", "THIS ESCALATED FAST", "IT ONLY GOT WORSE", "NOBODY EXPECTED THIS", "HOW DID THIS HAPPEN?",
            "THE ENDING THOUGH", "THIS WENT SIDEWAYS", "ONE OF THOSE DAYS"],
           ["{n} had one of those moments in {game}", "This {game} moment escalated fast", "How did this even happen?",
            "{n} on a chaotic day in {game}", "Nobody saw this coming", "This went sideways quickly"],
           "A moment from {n}'s {game} stream that escalated quickly.")
# Not a game: Just Chatting, IRL, reacting to videos... Titles then never name a game or claim gameplay
# (2026-12-11: "How CaseOh lost the cops in GTA 6" was CaseOh reacting to real street video).
NON_GAME = re.compile(r"^(just chatting|irl|talk shows?( & podcasts)?|music|art|asmr|sports|travel( & outdoors)?|"
                      r"food( & drink)?|pools, hot tubs,? (and|&) beaches|special events|science & technology|"
                      r"software and game development|makers & crafting|beauty & body art|fitness & health|politics|"
                      r"animals, aquariums,? (and|&) zoos|i'?m only sleeping)$", re.I)
REACT_RX = ("scared", "laugh", "angry", "chat")  # topics about the streamer's reaction, true whatever is on screen
REACT = (["WATCH THE REACTION", "NOBODY EXPECTED THIS", "HOW DID THIS HAPPEN?", "THE ENDING THOUGH", "WAIT FOR IT"],
         ["{n} could not believe this", "{n} had to see this twice", "Chat could not believe this", "{n}'s reaction says it all",
          "Nobody saw this coming", "{n} was not ready for this"],
         "{n} reacts live on stream.")


def non_game(game):
    """True when the clip is not gameplay of a known game (unknown category or a non-game one)."""
    return not (game or "").strip() or bool(NON_GAME.match(game.strip()))


PUNCHY = re.compile(r"\b(no way|insane|crazy|bro|dude|oh no|oh my god|help|stop|never|seriously|are you kidding|let'?s go|what the|i'?m dead|run)\b", re.I)
FILLER = re.compile(r"^(okay|ok|um+|uh+|so|i mean|like|and|but|yeah|now)\b", re.I)


def _quote(cues):
    """A short spoken line worth putting on screen: 3 to 7 clean words with some punch."""
    best = None
    for c in cues:
        for s in re.split(r"(?<=[.!?])\s+", c[2] or ""):
            w = re.sub(r"[^\w' ?!]", " ", s).split()
            if 3 <= len(w) <= 7 and PUNCHY.search(s) and not FILLER.search(s.strip()) and not re.search(r"\b(fuck|shit|bitch|nigg|fag|dick|pussy)|\bthe f\b|\w-(\s|$)", s, re.I):
                cand = " ".join(w).strip()
                if not best or len(PUNCHY.findall(cand)) > len(PUNCHY.findall(best)):
                    best = cand
    return best


STREAMY = re.compile(r"\b(stream|chat|live)\b", re.I)


# The clip's payoff (cliponce/reason.py) -> the topic whose titles say that payoff.
REASON_TOPIC = {"funny": "laugh", "scare": "scared", "fail": "crash", "clutch": "clutch", "glitch": "glitch",
                "secret": "secret", "tip": "secret", "rage": "angry"}
# Titles that say the payoff itself and name no game (true whatever is on screen). Used first when the reason is known.
REASON_POOL = {
    "funny": (["COULDN'T STOP LAUGHING", "I'M CRYING", "TOO FUNNY", "THIS KILLED ME"],
              ["{n} could not stop laughing", "This had {n} crying laughing", "{n} lost it at this", "The funniest part of {n}'s stream"],
              "Something sends {n} into a laughing fit."),
    "scare": (["GENUINELY SCARED", "THAT JUMP SCARE", "WHAT WAS THAT?", "NOPE"],
              ["{n} got genuinely scared", "That jump scare got {n} good", "{n} was not ready for that scare", "{n} jumped out of the chair"],
              "Something catches {n} completely off guard."),
    "fail": (["IT ALL WENT WRONG", "OH NO", "THAT DID NOT GO WELL", "RIP"],
             ["Everything went wrong for {n} at once", "{n} watched it all fall apart", "This went wrong so fast for {n}", "{n} did not survive this one"],
             "It goes wrong for {n}, fast."),
    "clutch": (["ACTUALLY DID IT", "FIRST TRY?", "CLUTCH", "NO WAY THAT WORKED"],
               ["{n} actually pulled it off", "Nobody thought {n} would make this", "{n} did it first try", "That should not have worked for {n}"],
               "{n} pulls off something that should not have worked."),
    "glitch": (["THE GAME BROKE", "THIS SHOULDN'T WORK", "PHYSICS GAVE UP", "BROKEN"],
               ["{n} broke the game", "This glitch makes no sense", "The game completely gave up on {n}", "{n} found a glitch nobody expected"],
               "The game does something it definitely should not do."),
    "secret": (["NOBODY NOTICED THIS", "HIDDEN IN PLAIN SIGHT", "LOOK CLOSER", "MOST PEOPLE MISS THIS"],
               ["{n} found something most people miss", "Nobody noticed this until {n}", "{n} spotted a hidden detail", "{n} found a secret"],
               "{n} finds something most people never see."),
    "tip": (["REMEMBER THIS", "SMART TRICK", "WISH I KNEW THIS", "TRY THIS"],
            ["{n} shows a trick most people miss", "This trick is worth knowing", "{n} found the smart way to do it", "Save this trick from {n}"],
            "{n} shows a trick worth remembering."),
    "rage": (["SO MAD RIGHT NOW", "ARE YOU SERIOUS?", "RAGE MODE", "LOST IT"],
             ["{n} completely lost it", "This made {n} so mad", "{n} could not believe it", "The moment {n} ran out of patience"],
             "{n} is pushed right to the edge."),
    "shock": (["WAIT FOR IT", "NO WAY", "DID THAT HAPPEN?", "WATCH THE REACTION"],
              ["{n} could not believe what just happened", "{n}'s reaction says it all", "Nobody on stream saw this coming", "{n} had to see this twice"],
              "{n} reacts to something nobody expected."),
}

# Tyler 2026-12-27 ("You shouldn't be making these mistakes still"), after "CaseOh shows a trick most people miss" went
# out on a clip that only showed a pickup truck: words like "you can" or "how to" do not prove a trick or a secret is
# shown, so those lines promise what the clip may not deliver. They are never used now (kept for retitle_posted.py).
REASON_POOL_ALL = dict(REASON_POOL)
for _k in ("secret", "tip"):
    REASON_POOL.pop(_k, None)
    REASON_TOPIC.pop(_k, None)
TOPICS = [t for t in TOPICS if "secret|hidden" not in t[0]]


def _local(text, n, game, seed, recent, cues, stream=True, reason=""):
    rnd = random.Random(seed)
    hits = []
    for rx, hooks, titles, line in TOPICS:
        k = len(re.findall(rx, text, re.I))
        if k:
            hits.append((k, hooks, titles, line))
    hits.sort(key=lambda h: -h[0])
    key = REASON_TOPIC.get(reason or "")
    if key:
        # The reason this moment was clipped leads the title, so the title says what the payoff is.
        top = [(99, h, t, ln) for rx, h, t, ln in TOPICS if key in rx]
        hits = top[:1] + [h for h in hits if not top or h[1] is not top[0][1]]
    pools = [(h[1], h[2], h[3]) for h in hits[:2]] + [GENERIC]
    if non_game(game):
        # Only reaction topics, and only titles that name no game: what is on screen may not be a game at all.
        react = [(h, [t for t in ts if "{game}" not in t], ln if "{game}" not in ln else REACT[2])
                 for rx, h, ts, ln in TOPICS if any(w in rx for w in REACT_RX) and (re.search(rx, text, re.I) or (key and key in rx))]
        react.sort(key=lambda p: 0 if key and p[0] is next((h for rx, h, _, _ in TOPICS if key in rx), None) else 1)
        pools = react[:2] + [REACT]
    if reason in REASON_POOL:
        # The payoff this clip was cut for leads: the title says what happens, not a generic line.
        pools = [REASON_POOL[reason]] + pools
    if not stream:
        # A pasted video (not a Twitch stream): never mention a stream, chat or going live.
        pools = [([h for h in hs if not STREAMY.search(h)], [t for t in ts if not STREAMY.search(t)],
                  ln if not STREAMY.search(ln) else "A moment from {n} worth watching twice.") for hs, ts, ln in pools]
    if not n:
        # Nobody to name (a pasted file with no credit): only lines that name no one.
        pools = [([h for h in hs if "{n}" not in h], [t for t in ts if "{n}" not in t],
                  ln if "{n}" not in ln else "A moment worth watching twice.") for hs, ts, ln in pools]
    fmt = lambda s: re.sub(r"(?<=s)'s\b", "'", s.format(n=n, game=game or "the game"))
    q = _quote(cues)
    hook = title = line = None
    # A real line from the clip is the most specific hook there is, when one is short and punchy.
    if q and len(q) <= 32 and rnd.random() < 0.5 and not too_close(q, recent):
        hook, title = q.upper(), "\u201c" + q[:1].upper() + q[1:].rstrip(".") + "\u201d"
    for hooks, titles, ln in pools:
        if not hook:
            opts = [h for h in hooks if not too_close(h, recent)]
            hook = rnd.choice(opts) if opts else None
        if not title:
            opts = [fmt(t) for t in titles if not too_close(fmt(t), recent)]
            title = rnd.choice(opts) if opts else None
        line = line or fmt(ln)
    return {"hook": hook or rnd.choice(GENERIC[0]), "title": title or fmt(rnd.choice(GENERIC[1])), "line": line}


# ---------------------------------------------------------------- public

def make(cues, *, creator, game="", clip_title="", stream_title="", seed="", recent=(), video=None, length=30, kind="", stream=True, reason=None):
    """{hook, title, line, by} for one clip. `recent` = hooks and titles this brand used lately."""
    from .thumb import pretty_name
    n = pretty_name(creator)
    if re.fullmatch(r"(gta|gta ?(6|vi)|grand theft auto (6|vi))", (game or "").strip(), re.I):
        game = "GTA 6"
    recent = [r for r in recent if r]
    said = " ".join(c[2] for c in cues if c[2])
    ctx = "\n".join(x for x in [
        f"Game: {game or 'unknown'}", f"Streamer: {n}",
        f"Viewer clip title: {clip_title}" if clip_title and clip_title != stream_title else "",
        f"Stream title (context only, not about this moment): {stream_title}" if stream_title else "",
        f"Moment type guess: {kind}" if kind else "",
        f"Why it was clipped (the payoff, build the title on it): {reason.get('kind')}, {reason.get('proof')}" if reason else "",
        "What was said:\n" + (said[:1800] or "(nobody talks, judge from the frames)")] if x)
    for _ in range(2):
        r = _ai(ctx, _frames(video, length), recent)
        if not r:
            break
        out = {"hook": _clean(r.get("hook"), 34).upper(), "title": _clean(r.get("title"), 70), "line": _clean(r.get("line"), 140)}
        ok = (2 <= len(out["hook"].split()) <= 6 and len(out["title"]) >= 8 and not TEMPLATE.search(out["hook"])
              and not TEMPLATE.search(out["title"]) and not too_close(out["hook"], recent) and not too_close(out["title"], recent))
        if ok:
            out["by"] = "github-models"
            return out
        recent = recent + [out["hook"], out["title"]]
    text = " ".join([said, clip_title or ""])
    out = _local(text, n if (creator or "").strip() else "", game, seed or said[:40], recent, cues, stream=stream,
                 reason=(reason or {}).get("type", ""))
    out = {"hook": _clean(out["hook"], 34).upper(), "title": _clean(out["title"], 70), "line": _clean(out["line"], 140), "by": "local"}
    return out


def recent_for(queue, brand_id, k=30):
    """Hooks and titles of this brand's latest clips, so a new clip never repeats them."""
    mine = [q for q in queue if (q.get("brand") or "default") == brand_id]
    out = []
    for q in mine[-k:]:
        out += [q.get("hook") or "", q.get("title") or ""]
    return out
