"""Print which account each brand's sign-ins point to (names and handles only, never tokens).
Run by .github/workflows/check_links.yml to verify a reconnect without posting anything."""
import requests
from cliponce.brands import load_brands

G = "https://graph.facebook.com/v21.0"
for b in load_brands():
    print(f"== {b['name']} ({'main' if b.get('legacy') else b['id'][:8]})")
    for plat, l in sorted((b.get("links") or {}).items()):
        meta, live = l.get("meta") or {}, ""
        try:
            if plat == "instagram" and l.get("token") and meta.get("ig_user_id"):
                live = requests.get(f"{G}/{meta['ig_user_id']}", params={"fields": "username", "access_token": l["token"]}, timeout=30).json().get("username", "")
            elif plat == "facebook" and l.get("token") and meta.get("page_id"):
                live = requests.get(f"{G}/{meta['page_id']}", params={"fields": "name", "access_token": l["token"]}, timeout=30).json().get("name", "")
        except Exception as e:
            live = f"(lookup failed: {str(e)[:80]})"
        print(f"   {plat}: saved as {l.get('handle')!r}" + (f", Meta says {live!r}" if live else "") + (f", problem: {l['error']}" if l.get("error") else ""))
