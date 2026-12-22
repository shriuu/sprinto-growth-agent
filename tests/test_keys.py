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


def both(url, json=None, headers=None, timeout=None):
    if "openai" in url:
        class O:
            status_code = 200
            def json(self): return {"choices": [{"message": {"content": "```json\n{\"a\": 1}\n```"}}]}
        return O()
    return R(429)


G.requests.post = both
assert G.generate("return json", json_mode=True) == '{"a": 1}'
print("ok ChatGPT takes over when Gemini is out")
