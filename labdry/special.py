"""Throwaway: text only, which wording ranks odd moments above everyday ones."""
import json, math, sys, time
sys.path.insert(0, ".")
import requests
from cliponce import judge
S = json.load(open("labdry/stories.json"))
judge.start()
def p(q, a, b):
    """chance of answer a over b, read from the first token"""
    r = requests.post(f"http://127.0.0.1:{judge.PORT}/v1/chat/completions", timeout=300, json={"messages": [{"role": "user", "content": q}],
        "temperature": 0, "max_tokens": 1, "logprobs": True, "top_logprobs": 20}).json()["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    g = lambda w: sum(math.exp(x["logprob"]) for x in r if x["token"].strip().lower() == w.lower())
    A, B = g(a) + 1e-6, g(b) + 1e-6
    return math.log(A / B)
END = "Answer A or B."
def friend(t):
    a, b = '"seen it, waste of a video"', '"haha, what just happened, I have to send this to a friend"'
    q = lambda x, y: f"GTA 6 clip: {t}\nA viewer who has already seen hundreds of GTA crashes, deaths, explosions and fights watches this. Is their reaction A) {x} or B) {y}? {END}"
    return round(p(q(a, b), "B", "A"), 2), round(p(q(b, a), "A", "B"), 2)
for n, s in enumerate(S):
    if n % 4 != int(sys.argv[1]) or not s["what"]: continue
    r = {"f_what": friend(s["what"])}
    if s["story"]: r["f_story"] = friend(s["story"]); r["f_pay"] = friend(s["what"] + " " + s["pay"])
    print("TX", json.dumps({**s, **r}), flush=True)
judge.stop()
