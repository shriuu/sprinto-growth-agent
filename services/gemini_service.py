"""Language model client (OpenAI first, Gemini as backup). Returns None when unavailable so callers use deterministic fallbacks."""
import json, re
import time
import requests
from utils import config
from services import usage

last_error = None


def available():
    return config.gemini_enabled()


def _openai(prompt, json_mode, temperature):
    """Same request through OpenAI. None (with last_error set) if it cannot answer."""
    global last_error
    body = {"model": config.OPENAI_MODEL, "messages": [{"role": "user", "content": prompt}], "temperature": temperature}
    if json_mode and "[" not in prompt:      # OpenAI's JSON mode only returns objects, so lists are asked for in plain mode
        body["response_format"] = {"type": "json_object"}
    try:
        r = requests.post("https://api.openai.com/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"}, timeout=40)
        if r.status_code != 200:
            last_error = f"OpenAI HTTP {r.status_code}"; return None
        u = r.json().get("usage") or {}
        usage.record("OpenAI", config.OPENAI_MODEL, u.get("prompt_tokens"), u.get("completion_tokens"))
        text = r.json()["choices"][0]["message"]["content"].strip()
        return text.removeprefix("```json").removeprefix("```").removesuffix("```").strip() if json_mode else text
    except Exception as e:
        last_error = f"OpenAI error: {type(e).__name__}"; return None


def generate(prompt, json_mode=False, temperature=0.4):
    """OpenAI first when there is a key for it; Gemini if OpenAI cannot answer."""
    text = _openai(prompt, json_mode, temperature) if config.OPENAI_API_KEY else None
    if text is None and config.gemini_keys(): text = _gemini(prompt, json_mode, temperature)
    return text


def _gemini(prompt, json_mode, temperature):
    global last_error
    if not available():
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": temperature}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    keys, k = config.gemini_keys(), 0
    for attempt in range(4):      # "busy" (429/503) is common on the free model: wait and try again
        try:
            r = requests.post(url, json=body, headers={"x-goog-api-key": keys[k]}, timeout=40)
            if r.status_code == 429 and k + 1 < len(keys):
                k += 1; continue                  # first key is out of quota: use the backup at once
            if r.status_code in (429, 500, 502, 503) and attempt < 3 and "PerDay" not in r.text:
                time.sleep(1.5 * (attempt + 1)); continue
            if r.status_code != 200:
                last_error = f"Gemini HTTP {r.status_code}"
                return None
            u = r.json().get("usageMetadata") or {}
            usage.record("Gemini", config.GEMINI_MODEL, u.get("promptTokenCount"), u.get("candidatesTokenCount"))
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as e:  # network, parsing, safety block
            last_error = f"Gemini error: {type(e).__name__}"
            return None


def generate_json(prompt):
    txt = generate(prompt, json_mode=True, temperature=0.2)
    if not txt:
        return None
    try:
        return json.loads(re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip())
    except Exception:
        return None


def generate_grounded(prompt):
    """Gemini with Google Search grounding. Returns (text, source_urls) or (None, []) with last_error set."""
    global last_error
    if not available():
        return None, []
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    try:
        r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]},
                          headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=90)
        if r.status_code != 200:
            last_error = f"Gemini search HTTP {r.status_code}" + (" (quota: search needs a billed key)" if r.status_code == 429 else "")
            return None, []
        c = r.json()["candidates"][0]
        srcs = [g["web"]["uri"] for g in c.get("groundingMetadata", {}).get("groundingChunks", []) if "web" in g]
        return c["content"]["parts"][0]["text"], srcs
    except Exception as e:
        last_error = f"Gemini search error: {type(e).__name__}"
        return None, []


def embed(text):
    """Meaning vector for retrieval (the 'meaning matcher'). None if unavailable: callers fall back to keywords only."""
    global last_error
    if not available() or not text:
        return None
    try:
        r = requests.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent",
                          json={"content": {"parts": [{"text": text[:2000]}]}}, headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=30)
        if r.status_code != 200:
            last_error = f"Gemini embed HTTP {r.status_code}"; return None
        return r.json()["embedding"]["values"]
    except Exception as e:
        last_error = f"Gemini embed error: {type(e).__name__}"; return None
