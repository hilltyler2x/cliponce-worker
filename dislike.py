"""The account page's Dislike button for one clip (.github/workflows/dislike.yml).
Usage: python dislike.py <clip id> '{"reasons": ["nothing"], "note": "...", "undo": false}'
The clip is held at once: it leaves the account page and no platform posts it any more. Posts already live stay up."""
import json, sys

from cliponce import dislikes
from cliponce.common import load, log, save


def main(cid, raw):
    d = json.loads(raw or "{}")
    queue, data = load("queue.json", []), load("dislikes.json", {})
    item = dislikes.mark(queue, data, cid, d.get("reasons") or [], d.get("note") or "", bool(d.get("undo")))
    if item is None and not d.get("undo"):
        log("no such clip:", cid)
        return 1
    save("queue.json", queue)
    save("dislikes.json", data)
    log("put back:" if d.get("undo") else "disliked:", cid, "|", (data.get(cid) or {}).get("title"), "|", dislikes.why(data.get(cid) or {}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""))
