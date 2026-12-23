"""When the first Gemini key is out of quota, the backup key answers. Requests are faked."""
import os, sys
os.environ.update(GEMINI_API_KEY="first", GEMINI_API_KEY_BACKUP="second")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import gemini_service as G

USED = []


class R:
    def __init__(self, code): self.status_code, self.text = code, "PerDay"
    def json(self): return {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}


def post(url, json=None, headers=None, timeout=None):
    USED.append(headers["x-goog-api-key"])
    return R(429 if headers["x-goog-api-key"] == "first" else 200)


G.requests.post = post
assert G.generate("hi") == "ok" and USED == ["first", "second"], USED
print("ok backup key takes over")

G.config.OPENAI_API_KEY = "third"
CALLED, OPENAI_UP = [], [True]


def both(url, json=None, headers=None, timeout=None):
    CALLED.append("openai" if "openai" in url else "gemini")
    if "openai" in url:
        class O:
            status_code = 200 if OPENAI_UP[0] else 500
            def json(self): return {"choices": [{"message": {"content": "```json\n{\"a\": 1}\n```"}}]}
        return O()
    return R(200)


G.requests.post = both
assert G.generate("return json", json_mode=True) == '{"a": 1}' and CALLED == ["openai"], CALLED
print("ok OpenAI is the default")
CALLED.clear(); OPENAI_UP[0] = False
assert G.generate("hi") == "ok" and CALLED[0] == "openai" and CALLED[-1] == "gemini", CALLED
print("ok Gemini takes over when OpenAI cannot answer")
