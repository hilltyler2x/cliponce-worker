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
REF = ["A player speeds down a street, hits another car and the car rolls over.", "A player is shot by the police during a chase and dies.",
       "A player falls off a building and dies.", "A player rides a motorbike into a wall and is thrown off.", "A player shoots a car until it explodes."]
Q = {
 "yesno": lambda t: p(f"GTA 6 clip: {t}\nMillions of people play GTA 6 every day. Does something happen here that most players have never seen happen in their own game? Answer Yes or No.", "Yes", "No"),
 "friend": lambda t: p(f"GTA 6 clip: {t}\nA viewer who has already seen hundreds of GTA crashes, deaths, explosions and fights watches this. Is their reaction A) \"seen it, waste of a video\" or B) \"haha, what just happened, I have to send this to a friend\"? Answer A or B.", "B", "A"),
 "pair": lambda t: sum(p(f"Two GTA 6 clips.\nClip A: {x}\nClip B: {y}\nWhich clip is more unusual and funnier to a viewer who has seen hundreds of GTA clips? Answer A or B.", *w)
                       for r in REF for x, y, w in ((t, r, "AB"), (r, t, "BA"))) / 10,
}
for s in S:
    t0 = time.time(); r = {k: round(f(s["t"]), 2) for k, f in Q.items()}
    print("TX", json.dumps({**s, **r, "sec": round(time.time() - t0)}), flush=True)
judge.stop()
