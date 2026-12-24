"""Find out what was wrong with disliked clips: the free local model (cliponce/judge.py) watches the finished clip and
says in plain words why it does not work, and what to stay away from next time. No Claude, no paid AI."""
import os, subprocess, sys, tempfile
from pathlib import Path

from cliponce import dislikes, judge
from cliponce.common import load, log, run, save
from cliponce.judge import S, _obj, frames, transcript

ANSWER = _obj(what_happens=S, what_went_wrong=S, avoid=S)
MAX_TRIES = 2


def review(f, d):
    from live import transcribe
    length = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]).stdout.strip().rstrip(","))
    cues = transcribe(f)
    said = dislikes.why(d)
    judge.start()
    content = []
    for t, b in frames(f, length):
        content += [{"type": "text", "text": f"Frame at {t:.0f}s:"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}}]
    content.append({"type": "text", "text": f"""This {length:.0f} second clip was made for a short video page (TikTok, Shorts, Reels). The owner of the page watched it and removed it.
Title on the video: {d.get('hook') or d.get('title')}
Words (speech recognition, may be wrong):
{transcript(cues)}
{'The owner said what was wrong: ' + said if said else 'The owner did not say why.'}
Look at the frames in order. Work out why this clip does not work for a stranger who is scrolling.
{'The owner is right: explain what they mean with what you see in this clip.' if said else 'Common causes: nothing really happens, it is not funny, the title promises more than the clip shows, it starts too late or stops too early, it is hard to see.'}
what_happens: one plain sentence, only what you really see.
what_went_wrong: one or two short plain sentences about THIS clip. Point at something you can see or hear.
avoid: one short instruction for the next pick that starts with "Skip". About this kind of moment, not about this exact clip.
Simple words. No dashes."""})
    return judge.ask(content, ANSWER, 500)


def main():
    done = set()
    try:
        while True:
            todo = [d for d in dislikes.active() if not d.get("review") and (d.get("review_tries") or 0) < MAX_TRIES and d.get("url") and d["id"] not in done]
            if not todo:
                break
            d = todo[0]
            done.add(d["id"])
            new = {}
            with tempfile.TemporaryDirectory() as t:
                f = Path(t) / "c.mp4"
                try:
                    run(["curl", "-sSL", "--fail", "-o", str(f), d["url"]], timeout=600)
                    a = review(f, d)
                    new = {"review": dislikes.clean(judge._tidy(a["what_went_wrong"], 400) or a["what_went_wrong"], 300),
                           "lesson": dislikes.clean(a["avoid"], 160), "what": dislikes.clean(a["what_happens"], 200) or d.get("what")}
                    log("reviewed", d["id"], "|", new)
                except Exception as e:
                    new = {"review_tries": (d.get("review_tries") or 0) + 1}
                    log("could not review", d["id"], str(e)[-300:])
            data = load("dislikes.json", {})
            data[d["id"]] = {**data[d["id"]], **new}
            save("dislikes.json", data)
            # Saves this one and brings in dislikes that came in meanwhile.
            subprocess.run([sys.executable, "sync_state.py", "dislike review"], env={**os.environ, "SYNC_ONLY": "dislikes.json"})
    finally:
        judge.stop()


if __name__ == "__main__":
    sys.exit(main())
