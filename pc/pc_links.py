"""YouTube links pasted on the ClipOnce account page ("Clip a video link") that the cloud could not download.

YouTube often blocks GitHub's servers. Then the cloud job writes the link to state/pc_link_jobs.json and waits.
This PC (home internet, YouTube works) downloads the video, uploads the file to the cloud repo's releases and
starts the same cloud job again with that file, so the clipping, edit and brand queue still happen in the cloud.
No Claude, nothing to run by hand: post_queue.run_due() calls run() every few minutes.
"""
import datetime as dt, json, os, subprocess, time, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = "hilltyler2x/cliponce-worker"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/state/pc_link_jobs.json"
DIR = os.path.join(ROOT, "output", "pc_links")
DONE = os.path.join(DIR, "done.json")
STAMP = os.path.join(DIR, ".last_check")
GH = next((p for p in (r"C:\Program Files\GitHub CLI\gh.exe", r"C:\Program Files (x86)\GitHub CLI\gh.exe") if os.path.exists(p)), "gh")
os.makedirs(DIR, exist_ok=True)


def log(*a):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
    print(line, flush=True)
    with open(os.path.join(DIR, "pc_links.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _done():
    try:
        return json.load(open(DONE, encoding="utf-8"))
    except Exception:
        return {}


def _save_done(d):
    json.dump(d, open(DONE, "w", encoding="utf-8"), indent=1)


def gh(*args, timeout=1800):
    p = subprocess.run([GH, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"gh {args[0]} failed: {(p.stderr or p.stdout)[-300:]}")
    return p.stdout


def ytdlp():
    try:
        import engine
        return [engine.YTDLP, *engine.yt_cookie_args()]
    except Exception:
        return ["yt-dlp"]


def handle(job):
    jid, url = job["id"], job["url"]
    work = os.path.join(DIR, jid)
    os.makedirs(work, exist_ok=True)
    base = ytdlp()
    info = {}
    p = subprocess.run(base + ["-J", "--skip-download", "--no-playlist", url], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    if p.returncode == 0:
        try:
            info = json.loads(p.stdout)
        except Exception:
            info = {}
    out = os.path.join(work, f"src_{jid[:8]}.%(ext)s")
    p = subprocess.run(base + ["--no-playlist", "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
                               "--merge-output-format", "mp4", "-o", out, url],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    files = [f for f in os.listdir(work) if f.startswith(f"src_{jid[:8]}.") and not f.endswith((".part", ".ytdl"))]
    if p.returncode != 0 or not files:
        raise RuntimeError("download failed: " + (p.stderr or "")[-300:])
    f = os.path.join(work, sorted(files)[0])
    if os.path.getsize(f) > 1900 * 1024 ** 2:
        raise RuntimeError("video is over 1.9 GB, too big for a GitHub release file")
    tag = "pclinks-" + dt.date.today().isoformat()
    try:
        gh("release", "view", tag, "-R", REPO, timeout=60)
    except Exception:
        gh("release", "create", tag, "-R", REPO, "--title", tag, "--notes", "Source videos downloaded by the PC for link jobs", timeout=120)
    gh("release", "upload", tag, f, "-R", REPO, "--clobber")
    asset = f"https://github.com/{REPO}/releases/download/{tag}/{os.path.basename(f)}"
    extra = dict(job.get("extra") or {})
    extra.setdefault("source_url", url)
    if not extra.get("credit") and (info.get("channel") or info.get("uploader")):
        extra["credit"] = info.get("channel") or info.get("uploader")
    gh("workflow", "run", "link.yml", "-R", REPO, "--ref", "main", "-f", f"job_id={jid}", "-f", f"url={asset}",
       "-f", f"count={job.get('count') or 3}", "-f", f"brand={job.get('brand') or ''}", "-f", "extra=" + json.dumps(extra), timeout=120)
    try:
        os.remove(f)
    except Exception:
        pass
    log("sent to the cloud:", jid, url, "->", asset)


def run(force=False):
    if not force and os.path.exists(STAMP) and time.time() - os.path.getmtime(STAMP) < 4 * 60:
        return 0
    open(STAMP, "w").close()
    try:
        with urllib.request.urlopen(RAW + f"?t={int(time.time())}", timeout=60) as r:
            jobs = json.loads(r.read().decode("utf-8"))
    except Exception:
        return 0  # no file yet, or offline
    done, n = _done(), 0
    for job in jobs:
        jid = str(job.get("id") or "")
        if not jid or jid in done or time.time() - float(job.get("at") or 0) > 3 * 86400:
            continue
        tries = done.get("_tries_" + jid, 0)
        if tries >= 3:
            continue
        try:
            handle(job)
            done[jid] = int(time.time())
            n += 1
        except Exception as e:
            done["_tries_" + jid] = tries + 1
            log("link job failed:", jid, e)
        _save_done(done)
    return n


if __name__ == "__main__":
    print(run(force=True), "link job(s) sent")
