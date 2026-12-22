"""Environment configuration. Keys are read from env / .env only, never hardcoded."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_PATH = os.getenv("SPRINTO_DB_PATH", str(ROOT / "data" / "sprinto.db"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
HUNTER_API_KEY = os.getenv("HUNTER_API_KEY", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
GCAL_CREDENTIALS_FILE = os.getenv("GOOGLE_CALENDAR_CREDENTIALS_FILE", "").strip()
GCAL_CALENDAR_ID = os.getenv("GOOGLE_CALENDAR_ID", "").strip()
LEARNING_MIN_RECURRENCE = int(os.getenv("LEARNING_APPLY_MIN_RECURRENCE", "2") or 2)

GOOGLE_TOKEN_JSON = os.getenv("GOOGLE_TOKEN_JSON", "").strip()            # optional: real Google Calendar on a server
GOOGLE_TOKEN_FILE = os.getenv("GOOGLE_TOKEN_FILE", str(ROOT / "data" / "gmail_token.json"))

# Where all outgoing mail goes. Set OUTBOUND_TO to your own address while testing; leave it out for the judged demo.
OUTBOUND_TO = os.getenv("OUTBOUND_TO", "").strip() or "info@dayoneconsulting.in"
# Gmail by app password (works on a deployed server)
GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "").strip()
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()

# Scraper politeness
USER_AGENT = "SprintoGrowthAgent/0.1 (research prototype; respects robots.txt)"
REQUEST_DELAY_SEC = float(os.getenv("SCRAPE_DELAY_SEC", "1.0"))
REQUEST_TIMEOUT = 12

# Sprinto meeting constraints
MEETING_TZ = "Asia/Kolkata"
MEETING_MINUTES = 30
DAY_START_HOUR, DAY_END_HOUR = 10, 18
MIN_GAP_MINUTES = 30  # "never back-to-back"


GEMINI_API_KEY_BACKUP = os.getenv("GEMINI_API_KEY_BACKUP", "").strip()     # optional: a key from another AI Studio project
def gemini_keys(): return [k for k in (GEMINI_API_KEY, GEMINI_API_KEY_BACKUP) if k]
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()                   # optional: ChatGPT models, used when Gemini cannot answer
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip()
def gemini_enabled(): return bool(GEMINI_API_KEY or OPENAI_API_KEY)
def hunter_enabled(): return bool(HUNTER_API_KEY)
def gcal_enabled(): return bool(GCAL_CREDENTIALS_FILE and GCAL_CALENDAR_ID and Path(GCAL_CREDENTIALS_FILE).exists())
