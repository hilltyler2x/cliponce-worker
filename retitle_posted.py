"""Tyler 2026-12-27, on a posted caseoh_ Short titled "CaseOh shows a trick most people miss" ("It's just a pickup",
a viewer): "You shouldn't be making these mistakes still". His standing rule for a posted clip with a wrong title:
leave the post up and fix the title so it says what is on screen.

Posted clips of his own brands whose title is one of the old stock lines (cliponce/headline.py) are watched by the
free local model (cliponce/page_judge.py) and get a title that says what happens in them. The new titles are written
to state/retitles.json; Tyler's PC renames the YouTube Shorts from that list (YouTube is where a title can still be
changed: TikTok locks captions after 7 days, Instagram and Threads do not allow it). Free, no Claude.
"""
import json, re, sys, tempfile, time
from pathlib import Path

from cliponce import headline, judge, page_judge, thumb
from cliponce.common import load, log, run, save
from live import transcribe

OWN = {"default": "DailyGTA6Info", "3e0e2f87-44e7-4793-8b84-90ee9b0d4698": "Hillty1er",
       "630ea7df-a90e-4c28-a057-7222c094c13d": "caseoh_", "fd5a8834-74c2-4ee2-ab08-67979715dcfc": "HeyTyClips"}


def stock_rx():
    pats = set()

    def add(t):
        if "{" not in t and len(t) < 12:
            return
        rx = re.escape(t).replace(re.escape("{n}"), ".+?").replace(re.escape("{game}"), ".+?").replace("'s", ".?s?")
        pats.add(rx)
    for _, _, titles, _ in headline.TOPICS:
        for t in titles:
            add(t)
    for _, titles, _ in headline.REASON_POOL_ALL.values():
        for t in titles:
            add(t)
    for t in headline.GENERIC[1] + headline.REACT[1]:
        add(t)
    return re.compile(r"^(?:" + "|".join(sorted(pats)) + r")\.?$", re.I)


def plain(what, name):
    """A true title from what the model saw, when no payoff title comes out: its first sentence, short."""
    s = re.split(r"(?<=[.!?])\s", (what or "").strip())[0].rstrip(".")
    s = re.sub(r"^The streamer\b", name, s)
    return s[:90].rsplit(" ", 1)[0] if len(s) > 90 else s


def main():
    end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 300) * 60
    queue, ledger = load("queue.json", []), load("posted_ledger.json", {})
    done = load("retitles.json", {})
    yt = {v.get("id") for k, v in ledger.items() if k.split(":")[1:2] == ["youtube"]}
    rx = stock_rx()
    todo = [q for q in queue if q.get("brand", "default") in OWN and q["id"] not in done and rx.match(q.get("title") or "")
            and (q["id"] in yt or str((q.get("posted") or {}).get("youtube", "")).startswith(("http", "submitted", "youtube")))
            and q.get("url")]
    log(f"{len(todo)} posted clips with stock titles to watch")
    for q in todo:
        if time.time() > end:
            break
        name = thumb.pretty_name(q.get("creator") or q.get("handle") or "")
        who = None if q.get("brand", "default") == "default" else page_judge.streamer(name)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "c.mp4"
            try:
                run(["curl", "-sSL", "--fail", "-o", str(f), q["url"]], timeout=600)
                length = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]).stdout.strip())
                cues = transcribe(f)
                v = page_judge.watch(f, length, cues, who)
                t = page_judge.title(f, length, cues, v, name, (), who) if v.get("ok") else None
                new = (t or {}).get("title") or plain(v.get("what_happens"), name)
            except Exception as e:
                log("could not watch", q["id"], str(e)[-200:])
                continue
        if not new:
            continue
        done[q["id"]] = {"brand": OWN[q.get("brand", "default")], "old": q["title"], "new": new, "ok": bool(v.get("ok")),
                         "what": (v.get("what_happens") or "")[:300], "at": int(time.time())}
        q["title"] = new  # the queue, the account page and later captions say the same
        log(f"{q['id']}: {done[q['id']]['old']!r} -> {new!r} ({'payoff' if v.get('ok') else 'no payoff'})")
        save("retitles.json", done)
        save("queue.json", queue)
    judge.stop()


if __name__ == "__main__":
    main()
