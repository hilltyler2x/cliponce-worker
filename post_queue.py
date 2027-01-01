"""Post queued clips, safely.

- Scheduled mode (no arguments): the next clip per platform, within the daily cap and spacing.
- Single clip mode: python post_queue.py --id <clip id> [--edit '<json>']  (the account page's Post / Edit buttons).

Never posts the same video twice: every post is recorded in state/posted_ledger.json keyed by
sha1(mp4):platform, the ledger is re-read from the repo right before each upload and saved right after,
so the cloud, the PC (which reads the same ledger) and manual posts can never double up, even if a run dies
halfway, the PC is off, or no Claude session is around. Everything here runs on GitHub Actions on its own.
"""
import hashlib, json, os, subprocess, sys, time
import requests
from cliponce.common import CONFIG, STATE, load, save, today, log
from cliponce.publish import PLATFORMS, has, CapReached, SignInProblem, refresh_tokens
from cliponce.brands import load_brands, brand_key, creds_for, in_window
from zoneinfo import ZoneInfo
import datetime as dt

META = ("instagram", "facebook", "threads")
BLOCK_HOURS = 12  # when Meta blocks API access, stop knocking for this long instead of retrying every run


def remote_json(name, default):
    """Latest copy from the repo (other runs and the PC may have written since this run started)."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return load(name, default)
    subprocess.run("git fetch -q origin main", shell=True)
    r = subprocess.run(f"git show origin/main:state/{name}", shell=True, text=True, capture_output=True)
    try:
        return json.loads(r.stdout) if r.returncode == 0 else default
    except Exception:
        return default


def video_sha1(item):
    if item.get("sha1"):
        return item["sha1"]
    h = hashlib.sha1()
    with requests.get(item["url"], stream=True, timeout=120) as r:
        r.raise_for_status()
        for chunk in r.iter_content(1 << 20):
            h.update(chunk)
    item["sha1"] = h.hexdigest()
    return item["sha1"]


def persist(msg):
    if os.environ.get("GITHUB_ACTIONS"):
        subprocess.run([sys.executable, "sync_state.py", msg])


STATUS = {}  # brand id -> {platform: why it is not posting}, saved to alerts.json for the account page


def note_status(brand, plat, why):
    STATUS.setdefault(brand.get("site_id") or brand["id"], {"name": brand.get("name"), "platforms": {}})["platforms"][plat] = why[:200]


def why_signin(e):
    t = str(e)
    if "unaudited_client" in t:
        return "Waiting for TikTok to finish reviewing ClipOnce (until then TikTok only allows private accounts)"
    if "API access blocked" in t or "5258005" in t:
        return "Meta blocked API posting, retrying every 12 hours"
    return "Sign-in problem, reconnect this account: " + t[:120]


def blocked(alerts, plat):
    b = alerts.get("meta_blocked") if plat in META else None
    return b and time.time() - b.get("since", 0) < BLOCK_HOURS * 3600


def note_block(alerts, err):
    alerts["meta_blocked"] = {"since": int(time.time()), "error": str(err)[:300],
                              "message": "Meta blocked API posting for this business. Request a review in Meta Business Support; "
                                         "ClipOnce pauses Instagram, Facebook and Threads posting and retries every 12 hours."}
    save("alerts.json", alerts)


def moment(item):
    """What the clip shows: [source video, start second]. Two different files of the same moment are one post."""
    vid = item.get("video_id") or item.get("source_url") or item.get("source")
    start = item.get("start")
    if not vid:
        return None
    if not start:  # start unknown (e.g. a Twitch clip link): only the exact same source counts as the same moment
        return [str(item.get("source") or item.get("url") or vid).rstrip("/").lower(), 0]
    return [str(vid).lower(), float(start or 0)]


def same_moment(a, b):
    return bool(a and b) and a[0] == b[0] and abs(float(a[1]) - float(b[1])) <= 60


def post_one(item, plat, fn, ledger, by, alerts, brand=None, cr=None):
    """Post one clip to one platform of one brand, unless the ledger says this exact video is already there."""
    st = item.setdefault("posted", {})
    key = f"{video_sha1(item)}:{plat}{brand_key(brand) if brand else ''}"
    ledger.update(remote_json("posted_ledger.json", {}))
    d = remote_json("dislikes.json", {}).get(item["id"])  # Dislike pressed after this run started
    if d and not d.get("undone"):
        item.update(held=True, disliked=True, disliked_at=d.get("at"))
        log(f"{plat}: {item['id']} was disliked, not posting it")
        return None
    if key in ledger and ledger[key].get("ref") != "released":
        st[plat] = ledger[key].get("ref") or "posted"
        log(f"{plat}: {item['id']} is already posted there ({ledger[key].get('by')}), skipping the duplicate")
        return None
    mo = moment(item)
    suffix = key.split(":", 1)[1]
    for k, v in ledger.items():
        if isinstance(v, dict) and v.get("ref") != "released" and k.split(":", 1)[-1] == suffix and same_moment(mo, v.get("moment")):
            st[plat] = v.get("ref") or "posted"
            log(f"{plat}: {item['id']} shows the same moment as {v.get('id')} already posted there, skipping the duplicate")
            return None
    extra = {**({"brand": brand["id"]} if brand and not brand.get("legacy") else {}), **({"moment": mo} if mo else {})}
    item.pop("_submitted", None)
    # Claim the post in the shared ledger BEFORE posting and push it. A run can be killed mid-post (2026-12-08: the
    # 40-minute job timeout cancelled a run right after Threads published, before the ledger was saved, and the next
    # run posted the same clip again). A claim left behind by a killed run counts as posted, so it is never repeated.
    ledger[key] = {"ref": "pending", "by": by, "id": item["id"], **extra, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    save("posted_ledger.json", ledger)
    persist(f"posting {plat} {item['id'][:40]}")
    try:
        link = fn(item, cr)
    except Exception as e:
        if not item.pop("_submitted", None):
            # failed before anything was published: release the claim so it can be tried again
            ledger[key] = {**ledger[key], "ref": "released", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            save("posted_ledger.json", ledger)
            # Push it too: the next platform re-reads the pushed ledger, which still said "pending", and the clip then
            # counted as posted forever (48 HeyTyClips Threads posts, Dec 17 to Jan 1, that never went up).
            persist(f"not posted {plat} {item['id'][:40]}")
            raise
        # It failed after the final publish call, so the post may be live. Record it and never retry it:
        # a missing post beats a duplicate (2026-11-30: retries after "failed" posts that were live made duplicates).
        st[plat] = "uncertain"
        ledger[key] = {"ref": "uncertain: " + str(e)[:120], "by": by, "id": item["id"], **extra, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        save("posted_ledger.json", ledger)
        log(f"{plat}: {item['id']} failed after publishing started, not retrying ({e})")
        return None
    item.pop("_submitted", None)
    st[plat] = link
    ledger[key] = {"ref": link, "by": by, "id": item["id"], **extra, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    save("posted_ledger.json", ledger)
    if plat in META and alerts.pop("meta_blocked", None):
        save("alerts.json", alerts)  # Meta posting works again
    return link


def brand_platforms(brand):
    """(platform, post function, credentials) this brand can post to from the cloud right now."""
    out = []
    approved = CONFIG.get("public_upload_approved", {})
    for plat, (keys, fn) in PLATFORMS.items():
        if brand.get("legacy"):
            if not has(*keys):
                continue
            cr = os.environ
        else:
            cr = creds_for(brand, plat)
            if cr is None:
                continue
            if plat == "youtube" and not approved.get("youtube"):
                # Google lifted the private-only lock on unaudited API projects on 2026-11-02, so this is our own switch now.
                if is_owner(brand):
                    log(f"{brand['name']} youtube: posted by the owner's PC")  # nothing is waiting, so no account page note
                else:
                    log(f"{brand['name']} youtube: cloud uploads are not switched on")
                    note_status(brand, plat, "Automatic YouTube posting is not switched on in ClipOnce yet")
                continue
        out.append((plat, fn, cr))
    return out


PC_PLATFORMS = ("youtube", "tiktok")  # the owner's PC posts these through its own signed-in browser profiles


def posted_today(ledger, brand, plat, now=None):
    """True when this account has a post since midnight New York time. Claims that never went up do not count."""
    ny = ZoneInfo("America/New_York")
    day = (now or dt.datetime.now(ny)).astimezone(ny).date()
    suffix = f":{plat}{brand_key(brand)}"
    for k, v in ledger.items():
        if not (isinstance(v, dict) and k[k.find(":"):] == suffix) or str(v.get("ref") or "").startswith(("pending", "released", "skip")):
            continue
        try:
            at = dt.datetime.strptime(v["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        except (KeyError, ValueError):
            continue
        if at.astimezone(ny).date() == day:
            return True
    return False


def past_closing(brand, hour):
    return hour >= int(brand.get("post_end", 24)) and hour >= int(brand.get("post_start", 0))


def pc_end(brand, ledger):
    """The closing hour the PC gets. Tyler, 2027-01-01: "if you dont post then ignore the stop posting": midnight while a
    YouTube or TikTok account of this brand has nothing up today. The PC keeps the hour a clip was queued with."""
    hour = dt.datetime.now(ZoneInfo("America/New_York")).hour
    caps = brand.get("caps") or {}
    dry = any(int(caps.get(p, 0) or 0) > 0 and not posted_today(ledger, brand, p) for p in PC_PLATFORMS)
    return 24 if dry and past_closing(brand, hour) else brand.get("post_end", 24)


def publish_pc_brands(brands, ledger):
    """state/pc_brands.json: the owner's extra brands, for the PC uploader (F:\\Apps\\Clipper\\brand_feed.py).
    Tyler 2026-12-08: every brand on his account goes to his PC automatically. Names, ids, caps and hours only, no tokens."""
    out = [{"id": b["id"], "name": b.get("name"), "caps": {p: int((b.get("caps") or {}).get(p, 0) or 0) for p in PC_PLATFORMS},
            "post_start": b.get("post_start", 0), "post_end": pc_end(b, ledger), "paused": bool(b.get("paused"))}
           for b in brands if not b.get("legacy") and is_owner(b)]
    if out != load("pc_brands.json", None):
        save("pc_brands.json", out)


def sync_pc_posts(queue, ledger):
    """Show the PC's posts of brand clips on the account page: the PC records the cloud clip id in the shared ledger."""
    by_id = {q.get("id"): q for q in queue}
    for k, v in ledger.items():
        if isinstance(v, dict) and v.get("by") == "pc" and v.get("id") in by_id and k.count(":") >= 2:
            plat = k.split(":")[1]
            by_id[v["id"]].setdefault("posted", {}).setdefault(plat, v.get("ref") or "posted")
    # Clips the PC queued itself (no cloud id in the ledger) still match by the video's sha1, so the cloud's
    # platforms can follow right after (Tyler 2026-12-13: a clip goes out on every platform together).
    # "skip" on a PC platform only meant "the PC posts this one", so a real PC post replaces it.
    by_sha = {(q.get("sha1"), q.get("brand") or ""): q for q in queue if q.get("sha1")}
    for k, v in ledger.items():
        parts = k.split(":")
        if not (isinstance(v, dict) and v.get("by") == "pc" and len(parts) == 3):
            continue
        q = by_sha.get((parts[0], parts[2]))
        ref = str(v.get("ref") or "posted")
        if q and not ref.startswith(("released", "pending")):
            st = q.setdefault("posted", {})
            if st.get(parts[1]) in (None, "skip"):
                st[parts[1]] = ref


def is_owner(brand):
    """The ClipOnce owner's brands (plan "owner"). The site only sends the owner's brands until ALL_BRANDS_POST is on,
    so a brand list without plans is the owner's."""
    return (brand.get("plan") or "owner") == "owner"


def release_cloud_claims(ledger, brand, plat):
    """Free 'pending' claims the cloud left on a platform the PC posts for this brand, so the PC can post those clips."""
    suffix = f":{plat}{brand_key(brand)}"
    n = 0
    for k, v in ledger.items():
        if k.endswith(suffix) and isinstance(v, dict) and v.get("ref") == "pending" and str(v.get("by", "")).startswith("cloud"):
            ledger[k] = {**v, "ref": "released"}
            n += 1
    if n:
        save("posted_ledger.json", ledger)
        log(f"{brand['name']} {plat}: released {n} cloud claim(s); the PC posts here")


def has_original_edit(item):
    """Clips rendered before remix.py shipped are plain re-cuts; Instagram flagged those as not original (2026-12-10).
    PC clips are handed off up to 24 h after they were made, so PC ones need a later cutoff."""
    cut = CONFIG.get("original_edit_since") or {}
    t = float(item.get("made_at") or 0)
    return t >= float(cut.get("pc" if item.get("from_pc") else "cloud", 0))


NOT_A_POST = ("skip", "pending", "released", "uncertain")


def posted_elsewhere(st, plat):
    """True when this clip is already live on another platform of the same brand."""
    return any(k != plat and not k.endswith(("_fails", "_error")) and isinstance(v, str) and v
               and not v.startswith(NOT_A_POST) for k, v in st.items())


def postable(item, plat):
    st = item.get("posted") or {}
    held = item.get("held") or all(st.get(k) == "skip" for k in ("youtube", "instagram", "threads"))
    if item.get("needs_watch"):
        return False  # waiting for page_clips.py to watch it (Tyler 2026-12-22: no clip posts that nothing happens in)
    if held or plat in st or not item.get("url") or st.get(plat + "_fails", 0) >= 3:
        return False
    return has_original_edit(item)  # made before every clip got our own edit (remix.py): never a plain re-cut


def brand_items(queue, brand):
    bid = "default" if brand.get("legacy") else brand["id"]
    return [q for q in queue if (q.get("brand") or "default") == bid]


def scheduled(queue, counts, ledger, alerts, brands):
    day = counts.setdefault(today(), {})
    last = counts.setdefault("_last", {})
    per_run = CONFIG.get("posts_per_run", 1)
    hour_ny = dt.datetime.now(ZoneInfo("America/New_York")).hour
    for brand in brands:
        name, bk = brand["name"], brand_key(brand)
        if brand.get("paused"):
            log(f"{name}: paused by the user")
            continue
        late = past_closing(brand, hour_ny)  # only accounts with nothing up today still post (Tyler, 2027-01-01)
        if not late and not in_window(brand, hour_ny):
            log(f"{name}: outside its posting hours ({brand.get('post_start')}:00 to {brand.get('post_end')}:00 New York)")
            continue
        caps = brand.get("caps") or {}
        owner = is_owner(brand)
        items = brand_items(queue, brand)
        plats = brand_platforms(brand)
        if not brand.get("legacy"):
            STATUS.setdefault(brand.get("site_id") or brand["id"], {"name": name, "platforms": {}})["live"] = \
                [p for p, _, _ in plats if int(caps.get(p, 0) or 0) > 0]
        for plat, fn, cr in plats:
            ck = plat + bk
            cap = int(caps.get(plat, CONFIG.get("daily_caps", {}).get(plat, 0)) or 0)
            if cap <= 0:
                continue  # this brand does not post here from the cloud (for the main brand the PC does)
            if late and posted_today(ledger, brand, plat):
                log(f"{name} {plat}: past its posting hours and already posted today")
                continue
            # Tyler 2026-12-09: every brand, his own included, follows the daily caps set on the account page
            if owner and not brand.get("legacy") and plat in PC_PLATFORMS and not CONFIG.get("public_upload_approved", {}).get(plat):
                # Tyler's PC posts YouTube/TikTok for his own extra brands (state/pc_brands.json) until Google/TikTok
                # approve ClipOnce. A cloud try here only fails (unaudited app) and its claim blocked the PC (2026-12-10).
                release_cloud_claims(ledger, brand, plat)
                continue
            if plat == "tiktok":
                # TikTok app review (2026-12-23): the user must review and confirm every TikTok post. Autopilot never
                # posts there; each clip waits for its "Post to TikTok" button on the account page (manual()).
                continue
            if blocked(alerts, plat):
                log(f"{name} {plat}: Meta has API posting blocked, waiting (next try {BLOCK_HOURS} h after the last block)")
                continue
            start = CONFIG.get("platform_start", {}).get(plat)
            if start and time.strftime("%Y-%m-%dT%H:%M", time.gmtime()) < start:
                log(f"{plat}: paused until {start} UTC")
                continue
            g = CONFIG.get("owner_min_minutes_between_posts" if owner else "min_minutes_between_posts", 40)
            gap = int((g.get(plat, 40) if isinstance(g, dict) else g) * 60)
            # Tyler 2026-12-13: once a clip is up on one platform, the brand's other platforms post that same clip
            # right after (no spacing wait); the spacing only applies before the NEXT new clip.
            follow = [i for i in items if postable(i, plat) and posted_elsewhere(i.get("posted") or {}, plat)]
            if not follow and time.time() - last.get(ck, 0) < gap:
                log(f"{name} {plat}: last post was under {gap // 60} minutes ago, spacing posts out")
                continue
            done = 0
            # Clips already live elsewhere first (oldest first), then freshest first: a moment is worth most early.
            order = sorted(follow, key=lambda q: q.get("made_at") or 0) or \
                sorted(items, key=lambda q: (q.get("made_at") or 0, q.get("created") or ""), reverse=True)
            for item in order:
                if done >= per_run or day.get(ck, 0) >= cap:
                    break
                st = item.setdefault("posted", {})
                if not postable(item, plat):
                    continue
                try:
                    link = post_one(item, plat, fn, ledger, "cloud schedule", alerts, brand, cr)
                    if link:
                        day[ck] = day.get(ck, 0) + 1
                        last[ck] = int(time.time())
                        done += 1
                        log(f"{name} {plat}: posted {item['id']} -> {link}")
                except SignInProblem as e:
                    log(f"{name} {plat}: {e}")
                    note_status(brand, plat, why_signin(e))
                    if "API access blocked" in str(e) or "5258005" in str(e):
                        note_block(alerts, e)
                    break
                except CapReached as e:
                    log(f"{name} {plat}: platform daily limit reached, waiting until tomorrow ({e})")
                    day[ck] = cap
                    break
                except Exception as e:
                    st[plat + "_fails"] = st.get(plat + "_fails", 0) + 1
                    st[plat + "_error"] = str(e)[:300]
                    log(f"{name} {plat}: failed {item['id']}: {e}")
                save("queue.json", queue)
                save("post_counts.json", counts)
                persist(f"posted {plat} {today()}")


def manual(queue, counts, ledger, alerts, cid, edit, brands):
    """The account page's Post or Edit button for one clip. Caps are the user's call (they saw the warning);
    duplicates are still impossible."""
    item = next((q for q in queue if q.get("id") == cid), None)
    if not item:
        log("no such clip:", cid)
        return 1
    if item.get("disliked"):
        log("this clip was disliked, not changing or posting it:", cid)
        return 0
    if edit:
        for k in ("caption", "title", "hook"):
            if isinstance(edit.get(k), str) and edit[k].strip():
                item[k] = edit[k].strip()[:2200 if k == "caption" else 120]
        item["edited_at"] = int(time.time())
        log("edited", cid)
        if not edit.get("post"):
            return 0
    item.pop("held", None)
    bid = item.get("brand") or "default"
    brand = next((b for b in brands if b["id"] == bid), None)
    if not brand:
        log("this clip's brand is gone or not posting:", bid)
        return 1
    day = counts.setdefault(today(), {})
    caps = brand.get("caps") or {}
    only = (edit or {}).get("platforms")
    for plat, fn, cr in brand_platforms(brand):
        ck = plat + brand_key(brand)
        if only and plat not in only:
            continue  # this button was for one platform (the per-clip "Post to TikTok" box)
        post_item = item
        if plat == "tiktok":
            tt = (edit or {}).get("tt")
            if not (only and isinstance(tt, dict) and tt.get("privacy") and tt.get("consent_at")):
                log("tiktok: needs the user's own review of this clip (Post to TikTok), not posting it here")
                continue
            # This post's own choices from the review box, not standing settings.
            cr = {**cr, "TIKTOK_SETTINGS": tt}
            cap_text = str((edit or {}).get("tiktok_caption") or "").strip()
            if cap_text:
                post_item = dict(item, caption=cap_text[:2200])  # shares item["posted"], so the result is recorded
        elif int(caps.get(plat, CONFIG.get("daily_caps", {}).get(plat, 0)) or 0) <= 0:
            continue  # platforms this brand doesn't post to from the cloud
        st = item.setdefault("posted", {})
        if st.get(plat) and st[plat] != "skip":
            continue
        if blocked(alerts, plat):
            log(f"{plat}: Meta has API posting blocked, not posting")
            continue
        try:
            st.pop(plat, None)
            link = post_one(post_item, plat, fn, ledger, "manual post button" if plat != "tiktok" else "user approved TikTok post", alerts, brand, cr)
            if link:
                day[ck] = day.get(ck, 0) + 1
                counts.setdefault("_last", {})[ck] = int(time.time())
                log(f"{plat}: posted {cid} -> {link}")
        except SignInProblem as e:
            log(f"{plat}: {e}")
            if "API access blocked" in str(e) or "5258005" in str(e):
                note_block(alerts, e)
        except Exception as e:
            st[plat + "_error"] = str(e)[:300]
            log(f"{plat}: failed {cid}: {e}")
        save("queue.json", queue)
        save("post_counts.json", counts)
        persist(f"manual post {cid[:40]}")
    return 0


def hold_listed_clips(queue):
    """config hold_clips {id: why}: clips found wrong by eye before they posted. Held, not deleted. To undo, make why
    empty ("") and the clip may post again."""
    listed = CONFIG.get("hold_clips") or {}
    for q in queue:
        if q.get("id") in listed and not listed[q["id"]] and q.get("held"):
            q["held"] = False  # False, not pop: sync_state.py merges keys, so a popped key comes back
            log("released by hand:", q["id"])
        elif listed.get(q.get("id")) and not q.get("held"):
            q.update(held=True, why=listed[q["id"]][:160])
            log("held by hand:", q["id"])


def hold_popup_clips(queue):
    """Tyler 2026-12-24: "these popping up too is a no" and "every video have these two! title and subtitles nothing
    extra". Clips made before the plain edit (cards, end card, zoom-ins, credit pill) are held so they never post and the
    account page stops showing them. Nothing is deleted; clear `popups_held` and `held` to undo. Tylers Live clips from
    own_streams.py were always made without them."""
    since = float(CONFIG.get("plain_edit_since") or CONFIG.get("popups_off_since") or 0)
    if not since or CONFIG.get("clip_popups", False):
        return 0
    n = 0
    for q in queue:
        if q.get("held") or float(q.get("made_at") or 0) >= since:  # made again by page_clips.py = a new made_at
            continue
        if q.get("brand") == "3e0e2f87-44e7-4793-8b84-90ee9b0d4698" and q.get("picked_by") == "judge":
            continue  # Tylers Live (own_streams.py, clean.render): never had them
        q.update(held=True, popups_held=True, why="Held: made with pop-up cards (2026-12-24)")
        n += 1
    if n:
        log("held clips made with pop-up cards:", n)
    return n


def main(argv):
    queue = load("queue.json", [])
    counts = load("post_counts.json", {})
    ledger = remote_json("posted_ledger.json", load("posted_ledger.json", {}))
    alerts = load("alerts.json", {})
    if not counts.get(today()):
        try:
            refresh_tokens()
        except Exception as e:
            log("token refresh skipped:", e)
    for k in list(counts):
        if not k.startswith("_") and k < today() and len(counts) > 14:
            counts.pop(k)
    rc = 0
    brands = load_brands()
    publish_pc_brands(brands, ledger)
    sync_pc_posts(queue, ledger)
    hold_popup_clips(queue)
    hold_listed_clips(queue)
    if "--id" in argv:
        i = argv.index("--id")
        edit = json.loads(argv[argv.index("--edit") + 1]) if "--edit" in argv else None
        rc = manual(queue, counts, ledger, alerts, argv[i + 1], edit, brands)
    else:
        scheduled(queue, counts, ledger, alerts, brands)
        if STATUS:
            alerts["brands"] = {**(alerts.get("brands") or {}), **{k: {**v, "at": int(time.time())} for k, v in STATUS.items()}}
    save("alerts.json", alerts)
    save("queue.json", queue[-300:])   # same length as sync_state.py keeps, or changes to the oldest clips get lost
    save("post_counts.json", counts)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
