import sys, os, json, requests, subprocess
sys.path.insert(0, os.getcwd())
from cliponce import twitch
u = twitch.get("/users", login=["hillty1er"])[0]
for v in twitch.get("/videos", user_id=u["id"], type="archive", first=60):
    print("VOD", v["id"], v["created_at"], v["duration"], v["view_count"], v["title"])
for c in twitch.get("/clips", broadcaster_id=u["id"], first=100):
    print("CLIP", c["view_count"], c["created_at"], c["duration"], c["video_id"], c["vod_offset"], c["title"], c["creator_name"])
H = {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Accept": "application/vnd.github+json"}
for m in ("openai/gpt-4.1-mini", "openai/gpt-4.1", "openai/gpt-4o"):
    r = requests.post("https://models.github.ai/inference/chat/completions", headers=H, timeout=60,
        json={"model": m, "messages": [{"role": "user", "content": "Reply with the word pineapple."}]})
    print("MODEL", m, r.status_code, r.headers.get("content-type"), r.text[:300])
for h in ("https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/README.md",):
    print("HF", requests.get(h, timeout=30).status_code)
print(subprocess.run("nproc; free -g | head -2; df -h / | tail -1", shell=True, capture_output=True, text=True).stdout)
