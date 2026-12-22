"""With Google Calendar connected: one invite (Google's), the Meet link in the reply. Everything is faked."""
import os, sys, tempfile
os.environ.update(SPRINTO_DB_PATH=os.path.join(tempfile.mkdtemp(), "g.db"), GMAIL_ADDRESS="agent@example.com", GMAIL_APP_PASSWORD="x")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database import db
from services import mailbox as M, calendar_service as C

C.mode = lambda: "GOOGLE_CALENDAR"
C.busy_intervals = lambda a, b: []
C.create_event = lambda *a, **k: ("GOOGLE_CALENDAR", "ev1", True)
C.meet_link = lambda i: "https://meet.google.com/abc-defg-hij"
db.init_db(); OUT = []; M._smtp_send = lambda m: OUT.append(m)
cid = db.insert("companies", name="Co", website="https://co.io", qualification_status="ICP FIT", research_status="OK")
db.insert("contacts", company_id=cid, name="Asha", designation="CTO", email=M.RECIPIENT, role_rank=1)
M.send(cid, "Hi", "Hello", kind="outreach")
M.handle_reply(cid, "Can we set up a call?"); M.handle_reply(cid, "The first one works.")
body = OUT[-1].get_body(("plain",)).get_content()
assert "meet.google.com" in body, body
assert not any(p.get_content_type() == "text/calendar" for p in OUT[-1].walk())
assert db.list_where("meetings", company_id=cid, meeting_status="CONFIRMED")[0]["invite_sent"] == 1
print("ok Google Calendar booking sends the Meet link and no duplicate invite")
