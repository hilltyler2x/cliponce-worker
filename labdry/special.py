"""Throwaway: the finished check on this week's posted and waiting clips. Reads only."""
import sys
sys.path.insert(0, ".")
from cliponce import judge, page_judge
from cliponce.common import load
ms = load("page_moments.json", {"moments": []})["moments"]
for q in load("queue.json", []):
    p = (q.get("reason") or {}).get("proof")
    if (q.get("brand") or "default") == "default" and q.get("picked_by") == "judge" and p and "_tw_" in q["id"]:
        what = next((m["what"] for m in ms if m["what"].startswith(p)), p)
        s, no = page_judge.special(what)
        print("TX", s, "no  " if no else "KEEP", q["id"][14:40], "|", q["title"][:50], "|", what[:200], flush=True)
judge.stop()
