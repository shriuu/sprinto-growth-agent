"""One-time Google sign-in for Calendar (optional). Email does NOT need this: it uses the app password.
  .venv/bin/python -m services.google_calendar_auth /path/to/oauth_client.json
It saves a token locally; paste that file's contents into the GOOGLE_TOKEN_JSON secret when deploying."""
import json, sys
from pathlib import Path
from utils import config

SCOPES = ["https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar.freebusy"]


def token_info():
    """The stored authorisation (from the secret or the local file), or None."""
    try:
        raw = config.GOOGLE_TOKEN_JSON or Path(config.GOOGLE_TOKEN_FILE).read_text()
        info = json.loads(raw)
        return info if info.get("refresh_token") else None
    except Exception:
        return None


def credentials():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    creds = Credentials.from_authorized_user_info(token_info(), SCOPES)
    if not creds.valid: creds.refresh(Request())
    return creds


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit("usage: python -m services.google_calendar_auth /path/to/oauth_client.json")
    from google_auth_oauthlib.flow import InstalledAppFlow
    creds = InstalledAppFlow.from_client_secrets_file(sys.argv[1], SCOPES).run_local_server(port=0)
    Path(config.GOOGLE_TOKEN_FILE).write_text(creds.to_json())
    print("Calendar connected. Token saved to", config.GOOGLE_TOKEN_FILE)
