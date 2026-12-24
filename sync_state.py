"""Save state/ to the repo without ever losing clips: merge our JSON with whatever other runs pushed meanwhile.
Usage: python sync_state.py "commit message"   (only does anything on GitHub Actions)."""
import json, os, subprocess, sys, time
from pathlib import Path

STATE = Path("state")
WATCHED = ("needs_watch", "held", "picked_by", "title", "desc", "caption", "why")

DISLIKED = ("held", "disliked", "disliked_at", "needs_watch", "remake", "popups_held", "why")


def sh(cmd, check=True):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True, check=check)


def remote_json(rel):
    r = sh(f"git show origin/main:{rel}", check=False)
    try:
        return json.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        return None


def merge_posted(a, b):
    out = dict(a or {})
    for k, v in (b or {}).items():
        if k not in out or (k.endswith("_fails") and isinstance(v, int) and v > out.get(k, 0)) or \
           (not k.endswith(("_fails", "_error")) and isinstance(out.get(k), str) and out[k] == "skip" and v != "skip"):
            out[k] = v
    return out


def merge(name, mine, theirs):
    if theirs is None:
        return mine
    if name == "queue.json":
        by = {q.get("id"): q for q in theirs}
        order = [q.get("id") for q in theirs]
        for q in mine:
            i = q.get("id")
            if i in by:
                m = {**by[i], **q}
                m["posted"] = merge_posted(by[i].get("posted"), q.get("posted"))
                # A run that started before page_clips.py watched this clip must not put its old words or its wait back.
                if by[i].get("watch_checked") and not q.get("watch_checked"):
                    m.update({k: by[i][k] for k in WATCHED if k in by[i]})
                # A run that started before post_queue.py held a pop-up clip must not unhold it.
                if by[i].get("popups_held") and by[i].get("held") and "popups_held" not in q:
                    m.update(held=True, popups_held=True, why=by[i].get("why"))
                # Dislike button: the newest press wins, a run with an older copy must not bring the clip back.
                if (by[i].get("disliked_at") or 0) > (q.get("disliked_at") or 0):
                    m.update({k: by[i][k] for k in DISLIKED if k in by[i]})
                by[i] = m
            else:
                by[i] = q
                order.append(i)
        return [by[i] for i in order][-300:]
    if name == "page_moments.json":  # a list of verdicts: keep both sides, runs with an old copy must not drop new ones
        both = {(m.get("id"), m.get("at_time")): m for m in theirs.get("moments", []) + mine.get("moments", [])}
        return {"moments": sorted(both.values(), key=lambda m: m.get("at_time") or 0)[-300:]}
    if name == "dislikes.json":  # per clip the newest press wins; the same press keeps a review the other side added
        out = dict(theirs)
        for k, v in mine.items():
            t = out.get(k) or {}
            if (v.get("at") or 0) >= (t.get("at") or 0):
                out[k] = {**t, **v} if v.get("at") == t.get("at") else v
        return out
    if name == "pc_link_jobs.json":
        ids = {j.get("id") for j in mine}
        return ([j for j in theirs if j.get("id") not in ids] + mine)[-50:]
    if name == "post_counts.json":
        out = dict(theirs)
        for d, plats in mine.items():
            out[d] = {p: max(n, out.get(d, {}).get(p, 0)) for p, n in {**out.get(d, {}), **plats}.items()}
        return out
    if isinstance(mine, dict) and isinstance(theirs, dict) and "taken_at" in mine and "taken_at" in theirs:
        return mine if mine["taken_at"] >= theirs["taken_at"] else theirs  # snapshots: newest wins, so other runs never put back an old one
    if name == "alerts.json":
        return mine  # the latest run knows best (a cleared alert must stay cleared)
    if isinstance(mine, dict) and isinstance(theirs, dict):
        return {**theirs, **mine}
    return mine


def main():
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    msg = sys.argv[1] if len(sys.argv) > 1 else "state"
    sh('git config user.name "cliponce-bot" && git config user.email "cliponce-bot@users.noreply.github.com"')
    mine = {}
    only = {x.strip() for x in os.environ.get("SYNC_ONLY", "").split(",") if x.strip()}
    for p in STATE.rglob("*.json"):
        if only and p.name not in only:
            continue  # long jobs save just the files they changed, never their stale copies of the rest
        try:
            mine[str(p)] = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            print("skipping unreadable", p)
    for attempt in range(8):  # several Dislike presses can save at the same time
        sh("git fetch -q origin main")
        sh("git reset -q --hard origin/main")
        for rel, data in mine.items():
            merged = merge(Path(rel).name, data, remote_json(rel))
            Path(rel).parent.mkdir(parents=True, exist_ok=True)
            Path(rel).write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
        sh("git add state")
        if sh("git diff --cached --quiet", check=False).returncode == 0:
            print("state: nothing new")
            return
        sh(f"git commit -qm {json.dumps(msg)}")
        if sh("git push -q origin HEAD:main", check=False).returncode == 0:
            print("state saved")
            return
        time.sleep(3 + attempt * 3)
    print("state: push failed after retries")


if __name__ == "__main__":
    main()
