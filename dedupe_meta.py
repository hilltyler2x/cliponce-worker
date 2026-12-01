"""Find (and optionally delete) duplicate videos on the Meta accounts (Instagram, Facebook Page, Threads).

python dedupe_meta.py list                 -> writes out/meta_posts.json: every video post with views and frame fingerprints
python dedupe_meta.py delete '<json>'      -> deletes the given ids, e.g. {"facebook": ["123"], "threads": ["456"]}

Fingerprints are perceptual hashes of frames at 1 s, 4 s and 8 s, so the same clip matches even when the
platform re-encoded it. Runs on GitHub Actions with the same secrets as post.yml.
"""
import io, json, os, subprocess, sys, tempfile
import requests

OUT = "out"
os.makedirs(OUT, exist_ok=True)
FB = "graph.facebook.com/v21.0"


def ig_host():
    tok = os.environ["IG_TOKEN"]
    return (os.environ.get("IG_GRAPH_HOST") or ("graph.instagram.com" if tok.startswith("IG") else "graph.facebook.com")) + "/v21.0"


def page_token():
    tok = os.environ.get("FB_PAGE_TOKEN")
    pid = os.environ.get("FB_PAGE_ID") or "me"
    if tok:
        if pid == "me":
            pid = requests.get(f"https://{FB}/me", params={"access_token": tok}, timeout=30).json().get("id", "me")
        return tok, pid
    pages = requests.get(f"https://{FB}/me/accounts", params={"fields": "id,name,access_token", "access_token": os.environ["IG_TOKEN"]}, timeout=30).json()
    p = pages["data"][0]
    return p["access_token"], p["id"]


def pages(url, params):
    out = []
    while url:
        r = requests.get(url, params=params, timeout=60).json()
        if "error" in r:
            print("error", url, r["error"])
            break
        out += r.get("data", [])
        url = (r.get("paging") or {}).get("next")
        params = None
    return out


def fingerprint(video_url):
    from PIL import Image
    import numpy as np
    hs = []
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "v.mp4")
        try:
            with requests.get(video_url, stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(f, "wb") as fh:
                    for c in r.iter_content(1 << 20):
                        fh.write(c)
        except Exception as e:
            return {"error": str(e)[:200]}
        dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f],
                             capture_output=True, text=True).stdout.strip()
        for t in (1, 4, 8):
            png = os.path.join(d, f"{t}.png")
            subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", f, "-frames:v", "1", "-y", png])
            if not os.path.exists(png):
                hs.append(None)
                continue
            im = Image.open(png).convert("L").resize((17, 16), Image.LANCZOS)
            a = np.asarray(im, dtype=float)
            bits = (a[:, 1:] > a[:, :-1]).flatten()
            hs.append("".join("1" if b else "0" for b in bits))
        return {"hashes": hs, "duration": float(dur or 0)}


def list_all():
    res = {}
    # Instagram
    try:
        h, tok = ig_host(), os.environ["IG_TOKEN"]
        uid = os.environ.get("IG_USER_ID") or "me"
        if "graph.facebook.com" in h:  # same lookup as cliponce.publish.post_instagram
            pg = requests.get(f"https://{h}/me/accounts", params={"fields": "instagram_business_account", "access_token": tok}, timeout=30).json()
            igs = [x["instagram_business_account"]["id"] for x in pg.get("data", []) if x.get("instagram_business_account")]
            if igs:
                uid = igs[0]
        items = pages(f"https://{h}/{uid}/media", {"fields": "id,caption,media_type,media_product_type,media_url,permalink,timestamp,like_count,comments_count", "limit": 50, "access_token": tok})
        for m in items:
            if m.get("media_type") != "VIDEO":
                continue
            ins = requests.get(f"https://{h}/{m['id']}/insights", params={"metric": "views", "access_token": tok}, timeout=30).json()
            try:
                m["views"] = ins["data"][0]["values"][0]["value"]
            except Exception:
                m["views"] = None
                m["views_error"] = str(ins)[:200]
            m.update(fingerprint(m["media_url"]))
            m.pop("media_url", None)
        res["instagram"] = items
    except Exception as e:
        res["instagram_error"] = str(e)[:300]
    # Threads
    try:
        tok = os.environ["THREADS_TOKEN"]
        uid = os.environ.get("THREADS_USER_ID") or "me"
        items = pages(f"https://graph.threads.net/v1.0/{uid}/threads", {"fields": "id,media_type,media_url,permalink,timestamp,text", "limit": 50, "access_token": tok})
        for m in items:
            if m.get("media_type") != "VIDEO":
                continue
            ins = requests.get(f"https://graph.threads.net/v1.0/{m['id']}/insights", params={"metric": "views", "access_token": tok}, timeout=30).json()
            try:
                m["views"] = ins["data"][0]["values"][0]["value"]
            except Exception:
                m["views"] = None
                m["views_error"] = str(ins)[:200]
            m.update(fingerprint(m["media_url"]))
            m.pop("media_url", None)
        res["threads"] = [m for m in items if m.get("media_type") == "VIDEO"]
    except Exception as e:
        res["threads_error"] = str(e)[:300]
    # Facebook Page videos (Reels included)
    try:
        tok, pid = page_token()
        items = pages(f"https://{FB}/{pid}/videos", {"fields": "id,description,created_time,permalink_url,source,length,views", "limit": 50, "access_token": tok})
        seen = {m["id"] for m in items}
        for m in pages(f"https://{FB}/{pid}/video_reels", {"fields": "id,description,created_time,permalink_url,source,length", "limit": 50, "access_token": tok}):
            if m["id"] not in seen:
                items.append(m)
        for m in items:
            ins = requests.get(f"https://{FB}/{m['id']}/video_insights", params={"metric": "total_video_views,blue_reels_play_count", "access_token": tok}, timeout=30).json()
            vals = {d["name"]: d["values"][0]["value"] for d in ins.get("data", []) if d.get("values")}
            m["views"] = vals.get("blue_reels_play_count") or vals.get("total_video_views") or m.get("views")
            if m.get("source"):
                m.update(fingerprint(m["source"]))
            m.pop("source", None)
        res["facebook"] = items
    except Exception as e:
        res["facebook_error"] = str(e)[:300]
    json.dump(res, open(os.path.join(OUT, "meta_posts.json"), "w"), indent=1, ensure_ascii=False)
    print({k: (len(v) if isinstance(v, list) else v) for k, v in res.items()})


def delete(spec):
    out = {}
    for plat, ids in spec.items():
        for i in ids:
            if plat == "facebook":
                tok, pid = page_token()
                r = requests.delete(f"https://{FB}/{i}", params={"access_token": tok}, timeout=60)
                if r.status_code >= 300:  # some videos can only be removed through their Page post
                    info = requests.get(f"https://{FB}/{i}", params={"fields": "post_id,permalink_url", "access_token": tok}, timeout=30).json()
                    print("facebook info", i, info)
                    post = info.get("post_id")
                    for target in ([f"{pid}_{post}", post] if post else []):
                        r = requests.delete(f"https://{FB}/{target}", params={"access_token": tok}, timeout=60)
                        if r.status_code < 300:
                            break
            elif plat == "threads":
                r = requests.delete(f"https://graph.threads.net/v1.0/{i}", params={"access_token": os.environ["THREADS_TOKEN"]}, timeout=60)
            elif plat == "instagram":
                r = requests.delete(f"https://{ig_host()}/{i}", params={"access_token": os.environ["IG_TOKEN"]}, timeout=60)
            else:
                continue
            out[f"{plat}:{i}"] = {"status": r.status_code, "body": r.text[:300]}
            print(plat, i, r.status_code, r.text[:300])
    json.dump(out, open(os.path.join(OUT, "deleted.json"), "w"), indent=1)


if __name__ == "__main__":
    if sys.argv[1] == "list":
        list_all()
    else:
        delete(json.loads(sys.argv[2]))
