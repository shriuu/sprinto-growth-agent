"""Tests never use real model or search keys, whatever is in .env: they must give the same result every time and cost nothing."""
import os
for _k in ("GEMINI_API_KEY", "GEMINI_API_KEY_BACKUP", "OPENAI_API_KEY", "TAVILY_API_KEY", "HUNTER_API_KEY"):
    os.environ[_k] = ""
