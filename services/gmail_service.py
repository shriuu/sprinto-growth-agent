"""Gmail OAuth delivery (Session 3). Rules: only APPROVED emails; recipient is ALWAYS the test inbox unless GMAIL_LIVE_SEND=true.
One-time setup:  .venv/bin/python -m services.gmail_service auth   (opens a browser consent screen; no password is shared)."""
import base64, json, sys
from email.message import EmailMessage
from pathlib import Path
from database import db
from utils import config

SCOPES = ["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.compose", "https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar.readonly"]


def status():
    if not config.GMAIL_CREDENTIALS_FILE: return {"ok": False, "why": "GMAIL_CREDENTIALS_FILE not set"}
    if not Path(config.GMAIL_CREDENTIALS_FILE).exists(): return {"ok": False, "why": "credentials file not found"}
    if not config.GMAIL_TEST_INBOX: return {"ok": False, "why": "GMAIL_TEST_INBOX not set"}
    if not Path(config.GMAIL_TOKEN_FILE).exists(): return {"ok": False, "why": "not authorised yet: run  python -m services.gmail_service auth"}
    try:
        granted = set(json.loads(Path(config.GMAIL_TOKEN_FILE).read_text()).get("scopes", []))
        if not set(SCOPES) <= granted: return {"ok": False, "why": "token lacks Calendar permission: run  python -m services.gmail_service auth  again"}
    except Exception: pass
    return {"ok": True, "why": "live (rerouted to test inbox)" if not config.GMAIL_LIVE_SEND else "LIVE SEND ENABLED"}


def authorize():
    from google_auth_oauthlib.flow import InstalledAppFlow
    creds = InstalledAppFlow.from_client_secrets_file(config.GMAIL_CREDENTIALS_FILE, SCOPES).run_local_server(port=0)
    Path(config.GMAIL_TOKEN_FILE).write_text(creds.to_json())
    print("Authorised. Token saved to", config.GMAIL_TOKEN_FILE)


def _service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(config.GMAIL_TOKEN_FILE, SCOPES)
    if creds.expired and creds.refresh_token: creds.refresh(Request())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def build_raw(to, subject, body):
    m = EmailMessage(); m["To"], m["Subject"] = to, subject; m.set_content(body)
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


def send_approved(email_id, svc=None):
    """Send one APPROVED email. Returns dict(sent_to, intended, message_id, live). `svc` is injectable for tests."""
    from agents import outreach_agent
    em = db.get("emails", email_id)
    if not em or em["approval_status"] != "APPROVED":
        raise PermissionError("Only an explicitly approved email can be sent")
    outreach_agent.check_fixed_rules(em["company_id"])
    if not config.GMAIL_TEST_INBOX and not config.GMAIL_LIVE_SEND:
        raise RuntimeError("GMAIL_TEST_INBOX is not set")
    ct = db.get("contacts", em["contact_id"]) if em["contact_id"] else None
    intended = (ct or {}).get("email") or ""
    live = config.GMAIL_LIVE_SEND and bool(intended) and not (ct or {}).get("is_simulated")
    to = intended if live else config.GMAIL_TEST_INBOX
    subject = em["subject"] if live else f"[TEST · intended for {intended or 'no email'}] {em['subject']}"
    svc = svc or _service()
    sent = svc.users().messages().send(userId="me", body={"raw": build_raw(to, subject, em["body"])}).execute()
    db.update("emails", email_id, gmail_message_id=sent.get("id"), sent_status="SENT_LIVE" if live else "SENT_TEST_INBOX")
    if live: db.update("companies", em["company_id"], prospect_status="CONTACTED")
    return {"sent_to": to, "intended": intended, "message_id": sent.get("id"), "live": live}


if __name__ == "__main__":
    if sys.argv[1:] == ["auth"]: authorize()
    else: print(status())
