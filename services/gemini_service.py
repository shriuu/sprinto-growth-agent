"""Gemini REST client (optional). Returns None when unavailable so callers use deterministic fallbacks."""
import json, re
import time
import requests
from utils import config

last_error = None


def available():
    return config.gemini_enabled()


def generate(prompt, json_mode=False, temperature=0.4):
    global last_error
    if not available():
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": temperature}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    for attempt in range(3):      # "busy" (429/503) is common on the free model: wait and try again
        try:
            r = requests.post(url, json=body, headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=40)
            if r.status_code in (429, 500, 502, 503) and attempt < 2:
                time.sleep(1.5 * (attempt + 1)); continue
            if r.status_code != 200:
                last_error = f"Gemini HTTP {r.status_code}"
                return None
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
