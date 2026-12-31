"""Watch a moment and decide whether it deserves to be a clip. No Claude, no paid AI, no chat needed.

A small open vision model (Qwen3-VL, run with llama.cpp on the GitHub runner) gets what a viewer gets: frames in order
(face cam and gameplay), what was said, and where laughing or shouting was heard. It first writes down what happens,
then scores it, and writes a title from that. Most moments of a stream are not clips, so "no" is the normal answer."""
import base64, json, math, os, re, subprocess, tempfile, time, urllib.request
from pathlib import Path

import requests

from .common import CONFIG, ROOT, log
from .clean import find_cam

PORT = 8099
_proc = None


def start():
    """Start the local model server (files are fetched by .github/workflows/judge_setup.sh)."""
    global _proc
    if _proc and _proc.poll() is None:
        return
    d = ROOT / "models"
    exe = next(iter(sorted(d.glob("llama/**/llama-server"))), None)
    if not exe:
        raise RuntimeError("judge: model server is not installed")
    _proc = subprocess.Popen([str(exe), "-m", str(d / "judge.gguf"), "--mmproj", str(d / "judge-mmproj.gguf"), "-c", "8192",
                              "-t", str(os.cpu_count() or 4), "-np", "1",
                              # The server keeps up to 8 GB of old prompts by default. With the model that is more than the runner
                              # has, and it killed long runs after about 1.5 hours. No prompt here is ever used twice.
                              "--cache-ram", "0", "--ctx-checkpoints", "0", "--port", str(PORT), "--host", "127.0.0.1", "--no-webui"],
                             stdout=subprocess.DEVNULL, stderr=open(d / "server.log", "w"),
                             env={**os.environ, "LD_LIBRARY_PATH": str(exe.parent)})
    for _ in range(180):
        if _proc.poll() is not None:
            raise RuntimeError("judge: server stopped: " + (d / "server.log").read_text()[-600:])
        try:
            if requests.get(f"http://127.0.0.1:{PORT}/health", timeout=3).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise RuntimeError("judge: server did not start")


def stop():
    global _proc
    if _proc:
        _proc.terminate()
        _proc = None


def frames(video, length, n=10, width=512, a=0.0, b=None):
    """n evenly spaced frames of [a, b] as (second, base64 jpeg). Finished upright clips are kept small too: at full
    width they are three times the pixels, and 12 of them took the model over 15 minutes."""
    out, b = [], length if b is None else b
    with tempfile.TemporaryDirectory() as d:
        for i in range(n):
            p, t = Path(d) / f"{i}.jpg", a + (b - a) * (i + .5) / n
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                            "-vf", f"scale='if(gt(iw,ih),{width},-2)':'if(gt(iw,ih),-2,640)'", "-q:v", "4", str(p)])
            if p.exists():
                out.append((t, base64.b64encode(p.read_bytes()).decode()))
    return out


def ask(content, schema, max_tokens=800):
    r = requests.post(f"http://127.0.0.1:{PORT}/v1/chat/completions", timeout=900, json={
        "messages": [{"role": "user", "content": content}], "temperature": 0, "max_tokens": max_tokens,
        "response_format": {"type": "json_schema", "json_schema": {"name": "a", "strict": True, "schema": schema}}})
    r.raise_for_status()
    return json.loads(r.json()["choices"][0]["message"]["content"])


def odds(question, a, b, timeout=300):
    """How much more likely the model is to answer a than b, as log odds. Far steadier than asking it for a 0 to 10 score."""
    r = requests.post(f"http://127.0.0.1:{PORT}/v1/chat/completions", timeout=timeout, json={
        "messages": [{"role": "user", "content": question}], "temperature": 0, "max_tokens": 1, "logprobs": True, "top_logprobs": 20})
    r.raise_for_status()
    top = r.json()["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    chance = lambda w: sum(math.exp(x["logprob"]) for x in top if x["token"].strip() == w) + 1e-6
    return math.log(chance(a) / chance(b))


def _obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


S, B = {"type": "string"}, {"type": "boolean"}
N = {"type": "integer", "minimum": 0, "maximum": 10}
VERDICT = _obj(what_happens=S, payoff=S, payoff_second={"type": "integer", "minimum": 0, "maximum": 90},
               just_talking_or_walking=B, story_cutscene=B, streamer_reaction=N, payoff_strength=N, stranger_would_share=N)

RULES = """You pick clips for a gaming streamer's Shorts page. Strangers who never heard of him must stop scrolling and watch to the end.
Most moments are NOT clips. Calm talking, chatting with viewers, reading chat, walking, driving normally, cutscenes, menus and shopping are not clips, even when he sounds friendly.
A clip needs ONE clear payoff you can point to: something goes badly wrong, a crash or a death that surprises him, a big laugh, a scare, a wild glitch, a great play, or a line so funny people repeat it.
What HE says about what is happening is often the funny part: him losing a fight while his partner just stands and watches is a clip, even if his face is calm.
Look at the frames in order, his face cam, and the words. Between two frames things can happen fast: red edges mean he was hurt, a car that is suddenly wrecked means a crash. The words come from speech recognition and mix him with game characters.
Fill in:
what_happens: two plain sentences, only what you can really see or hear.
payoff: the one thing people would share, or "none".
payoff_second: the second it happens.
just_talking_or_walking: true when nothing really happens.
story_cutscene: true when it is the game's own story playing out (subtitled dialogue, camera angles he does not control, a scripted mission fight) and he adds nothing funny himself. Everyone who plays sees that, so it is not a clip.
streamer_reaction 0-10: 0 blank face and calm voice, 5 amused, 10 screaming or crying with laughter.
payoff_strength 0-10: 0 nothing happens, 5 mildly amusing, 8 really funny or shocking.
stranger_would_share 0-10: be strict, 7 or more is rare."""


def transcript(cues):
    return "\n".join(f"[{c[0]:.0f}s] {c[2]}" for c in cues if c[2])[:2500] or "(nobody talks)"


def with_removed(schema, removed):
    """The second look gets one more question when the owner has disliked clips (cliponce/dislikes.py)."""
    return _obj(**schema["properties"], same_problem_as_removed=B) if removed else schema


def removed_rule(removed):
    return (f"{removed}\nsame_problem_as_removed: true only when this clip has the SAME problem as one of those. "
            "The same game, place or kind of event is not enough: a better, funnier or clearer moment is false.") if removed else ""


def disliked_titles(titles):
    return "\nThe owner disliked these titles, do not write in that way: " + "; ".join(titles) if titles else ""


def _heard(sec):
    big = [s for s in sec or [] if max(s["laugh"], s["shout"]) >= .25]
    return ", ".join(f"{'laughing' if s['laugh'] >= s['shout'] else 'shouting'} at {s['t']:.0f}s" for s in big[:12]) or "no laughing or shouting heard"


def watch(video, length, cues, sec=None, viewer_title="", removed=""):
    """The model's verdict on one moment, plus `score` 0-10."""
    start()
    content = [{"type": "text", "text": RULES + (removed + "\nA moment with the same problem gets payoff_strength 4 or less." if removed else "")}]
    for t, b in frames(video, length):
        content += [{"type": "text", "text": f"Frame at {t:.0f}s:"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}}]
    cam = find_cam(video, length)
    face = _faces(video, cam, 0, length) if cam else None
    if face:
        content += [{"type": "text", "text": "His webcam over the whole clip, 8 pictures in order:"},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + face}}]
    content.append({"type": "text", "text": f"Sound: {_heard(sec)}.\nWords:\n{transcript(cues)}" +
                    (f"\nA regular viewer saved this moment and called it: {viewer_title}" if viewer_title else "")})
    v = ask(content, VERDICT)
    s = (v["streamer_reaction"] + 2 * v["payoff_strength"] + 2 * v["stranger_would_share"]) / 5
    if v["just_talking_or_walking"] or v["payoff"].strip().lower() in ("", "none"):
        s = min(s, 2.0)
    if v["story_cutscene"]:
        s = min(s, 4.0)
    v["score"] = round(s, 1)
    return v


SKIM = _obj(best_line=S, why=S, strength=N)


def skim(cues, n=14, span=120):
    """Read everything said in a whole broadcast, two minutes at a time, and point at the places worth watching:
    [{at, strength, why}]. Finds what a sound classifier misses: a dead calm line that is really funny, a death, a fight."""
    start()
    out, k = [], 0
    while k < len(cues):
        a = cues[k][0]
        part = [c for c in cues[k:k + 200] if c[0] < a + span]
        k += max(1, len(part))
        text = "\n".join(f"[{c[0]:.0f}] {c[2]}" for c in part if c[2])[:3500]
        if len(text.split()) < 25:
            continue
        try:
            r = ask([{"type": "text", "text": f"""Two minutes of a gaming stream, speech recognition, streamer and game characters mixed:
{text}

Would any line here make a stranger laugh out loud or gasp? Look for: sudden panic, dying or crashing, being caught off guard, real laughing, a roast, a wild claim, a very funny line.
Normal talk, greetings, thanking viewers, reading chat, music lyrics and explaining the game are strength 0 to 2. 7 or more is rare.
best_line: copy the single best line with its [second]. why: a few words. strength: 0 to 10."""}], SKIM, 300)
        except Exception as e:
            log("skim:", str(e)[-150:])
            continue
        m = re.search(r"\[(\d+)\]", r["best_line"])
        at = float(m.group(1)) if m else a + span / 2
        if a - 5 <= at <= a + span + 5 and r["strength"] >= 5:
            out.append({"at": at, "strength": r["strength"], "why": (r["best_line"] + " | " + r["why"])[:200]})
    log(f"skim: {len(out)} places worth a look in the words, strengths {sorted((m['strength'] for m in out), reverse=True)[:40]}")
    return _best(sorted(out, key=lambda m: -m["strength"])[:48], n)


def _best(found, n):
    """The model rates two minutes at a time too kindly, so many places tie. Let them compete, 8 at a time."""
    while len(found) > n:
        left, out = [], []
        for g in (found[i::-(-len(found) // 8)] for i in range(-(-len(found) // 8))):
            keep = max(1, -(-len(g) // 2))
            if len(g) == 1:
                left += g
                continue
            lines = "\n".join(f"{i + 1}. {m['why']}" for i, m in enumerate(g))
            try:
                r = ask([{"type": "text", "text": f"""Lines from a gaming stream, each with a note:
{lines}

Which would make the best short funny or shocking clip for strangers? Prefer panic, crashes, deaths, real laughing and roasts by the streamer.
Put plain talk, story dialogue between game characters and song lyrics last. order: every number, best first."""}],
                        _obj(order={"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": len(g)}, "minItems": 1, "maxItems": len(g)}), 200)
                best = list(dict.fromkeys(r["order"]))[:keep]
            except Exception as e:
                log("skim ranking:", str(e)[-150:])
                best = range(1, keep + 1)
            left += [g[i - 1] for i in best]
            out += [m for i, m in enumerate(g, 1) if i not in best]
        if len(left) >= len(found):
            break
        found = left + out[:max(0, n - len(left))]
    return found[:n]


CONFIRM = _obj(his_face=S, he_reacts=B, what_the_frames_show=S, really_happens=B, game_story_scene=B, end_screen_or_menu=B,
               clear_without_explaining=B, interesting_to_strangers=B, first_second={"type": "integer", "minimum": 0, "maximum": 90},
               last_second={"type": "integer", "minimum": 0, "maximum": 90})


def _faces(video, cam, a, b, n=8):
    """His webcam at n moments, tiled into one picture, so a small face in the corner is big enough to read."""
    x, y, w, h = (int(v) // 2 * 2 for v in cam)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "f.jpg"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"fps={n / (b - a):.3f},crop={w}:{h}:{x}:{y},scale=256:-2,tile=4x2", "-q:v", "3", str(p)])
        return base64.b64encode(p.read_bytes()).decode() if p.exists() else None


def _light(video, a, b):
    """Average brightness 0-255 of the middle of the picture: a night scene nobody can follow is no clip."""
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(video),
                        "-vf", "fps=2,crop=iw/2:ih*0.8,scale=32:32,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    return sum(r) / len(r) if r else 0.0


def confirm(video, length, cues, v, viewer=False, removed=""):
    """Second look, close up, at the seconds around the payoff. The first look sometimes imagines an event between frames,
    and likes the game's own dramatic scenes. `ok` needs: his face on screen, a picture you can see, a real event he is
    playing (not a story scene or an end screen), and his own reaction, a viewer who clipped it, or a very strong first score
    (the model often misses how he reacts: he is a calm player)."""
    at = min(max(float(v["payoff_second"]), 0.0), length)
    a, b = max(0.0, at - 7), min(length, at + 7)
    cam, light = find_cam(video, length), _light(video, max(0, at - 4), min(length, at + 4))
    if not cam or light < CONFIG.get("own_min_light", 28):
        return {"ok": False, "why_not": "no face cam" if not cam else "too dark to follow", "light": round(light)}
    content = []
    for t, p in frames(video, length, n=10, a=a, b=b):
        content += [{"type": "text", "text": f"{t:.0f}s:"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + p}}]
    face = _faces(video, cam, a, b)
    if face:
        content += [{"type": "text", "text": "His webcam over the same seconds, in order:"},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + face}}]
    content.append({"type": "text", "text": f"""Someone claims this happens in a gaming stream around second {at:.0f}: {v['payoff']}
They describe the clip as: {v['what_happens']}
Words said (speech recognition, streamer and game mixed):
{transcript(cues)}
Do not trust them. Go only by these close up frames and the words.
his_face: what his webcam face does over these seconds, a few words.
he_reacts: true only when his face clearly changes (mouth open, laughing, eyes wide, leaning) or HE says something surprised, angry or funny about it. A calm face the whole time is false.
what_the_frames_show: one sentence.
really_happens: true only when you can see or hear the claimed thing yourself.
game_story_scene: true when the game is playing its own scene: film-like close camera, characters acting and talking with subtitles, no map in the corner. False when he is driving, fighting or running with the normal camera behind his character, even if a subtitle shows.
end_screen_or_menu: true when a menu, map, loading or "stream ending" screen fills these seconds.
clear_without_explaining: true when someone who sees only this, with no story told to them, gets it at once.
interesting_to_strangers: true only when it is funny, shocking or impressive to someone who does not know him. An ordinary fight, drive, talk or story scene is false.
first_second and last_second: where a clip has to start and end so the lead-up and the reaction are both in it.""" + removed_rule(removed)})
    c = ask(content, with_removed(CONFIRM, removed), 700)
    no = [k for k, bad in (("not really there", not c["really_happens"]), ("story scene", c["game_story_scene"]), ("end screen or menu", c["end_screen_or_menu"]),
                           ("needs explaining", not c["clear_without_explaining"]), ("not interesting", not c["interesting_to_strangers"]),
                           ("like a clip the owner disliked", c.get("same_problem_as_removed")),
                           ("he does not react", not (c["he_reacts"] or viewer or v["score"] >= 7.5))) if bad]
    c.update(ok=not no, why_not=", ".join(no), light=round(light))
    return c


TITLE = _obj(event=S, screen_title=S, post_title=S, description=S)
CHECK = _obj(what_is_wrong=S, title_is_true=B, stranger_understands_it=B, screen_title_spoils_ending=B)
BANNED = re.compile(r"\b(chat (called|lost|was right|went)|went wild|wait for it|you won'?t believe|did what|goes wrong|gone wrong|insane|crazy|epic|"
                    r"gta|grand theft|vice city|character|streamer|video game|npc)\b", re.I)


def _tidy(t, n):
    t = re.sub(r"\s*[\u2012-\u2015\u2212]\s*", ", ", str(t or ""))
    t = re.sub(r"[@#\"“”*]|[^\u0000-\u2FFF]", "", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.-")
    return t[:1].upper() + t[1:] if len(t) <= n else ""


def title(video, length, cues, verdict, name, recent=(), viewer_title="", disliked=()):
    """{hook, title, line} that say what is really in the clip, or None. A second look has to agree the title is true."""
    start()
    pics = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for _, b in frames(video, length, n=6)]
    facts = (f"What happens: {verdict['what_happens']}\nThe payoff: {verdict['payoff']}\nWords (speech recognition, streamer and game mixed):\n{transcript(cues)}" +
             (f"\nA regular viewer called it: {viewer_title}" if viewer_title else ""))
    tried, wrong = [], ""
    for _ in range(4):
        a = ask(pics + [{"type": "text", "text": f"""These frames are from one short clip of the streamer {name}.
{facts}
Write its title. It is posted on his own channel, so write as him: "I" and "my" are fine for what he does.
Say it like you would tell a friend what happened, in simple words. Never describe the picture like a camera ("character", "streamer", "video game", "a man enters"). What happens to the person he plays happens to "me".
Good: "She just watched me get beat up". "I stole the wrong car". "He pulled a bat on me". "The door was a trap".
Bad: "Woman attacks man" (a caption, no feeling). "Knife kill in kitchen" (flat). "This was wild" (says nothing).
event: the thing that happens, in one plain sentence.
screen_title: 3 to 7 words shown on the video from its first second, under 34 letters. It makes people want to see the payoff
  and never gives away how it ends (a viewer, 2026-12-28, on a "GONE TOO SOON" card: "diabolical foreshadowing").
  Good: "I tried to jump the bridge", "She asked me for a ride". Bad: "I crashed into the water", "Gone too soon".
post_title: the same moment told a little fuller, under 60 letters, a full sentence with a capital first letter.
description: one plain sentence, as him.
No emoji, no hashtags, no dashes, no game name, no swearing. Never vague hype like "this went wrong" or "chat went wild".
Do not write any of these again: {'; '.join([*list(recent)[-12:], *tried]) or 'none'}{disliked_titles(disliked)}{wrong}"""}], TITLE, 500)
        hook, post, line = _tidy(a["screen_title"], 38), _tidy(a["post_title"], 70), _tidy(a["description"], 160)
        tried += [a["screen_title"], a["post_title"]]
        if len(hook.split()) < 2 or len(post) < 8 or BANNED.search(hook) or BANNED.search(post):
            continue
        c = ask(pics + [{"type": "text", "text": f"""Check a clip title before it is posted. The streamer posts it himself: "I", "me" and "my" mean him or the person he plays in the game, and that is correct.
Small differences in wording are fine. A title is false when the main thing it says did not happen, or happened to someone else.
{facts}
Title on the video: {hook}
Title of the post: {post}
what_is_wrong: anything either title claims that the frames and words do not show, or "nothing".
title_is_true: true only when both titles say what really happens.
stranger_understands_it: true when someone who never watched him gets what it means.
screen_title_spoils_ending: true when the title on the video tells or hints how it ends (a crash, a death, a win, "gone",
  "RIP") before that happens. It is shown from the first second."""}], CHECK, 400)
        from .page_judge import SPOILER
        if c.get("screen_title_spoils_ending") or SPOILER.search(hook):
            wrong = f"\nThe last try was turned down: the title on the video gives away the ending ({hook})"
            log("title turned down, spoils the ending:", hook)
            continue
        if c["title_is_true"] and c["stranger_understands_it"]:
            return {"hook": hook.upper(), "title": post, "line": line, "by": "judge"}
        wrong = f"\nThe last try was turned down: {c['what_is_wrong'][:200]}"
        log("title turned down:", hook, "|", post, "|", c["what_is_wrong"][:150])
    return None
