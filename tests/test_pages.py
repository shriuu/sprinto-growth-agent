"""The Calendar tab's buttons: a person moves or cancels a call and the prospect is told. Email and Google are faked."""
import os, tempfile
import tests  # noqa: blanks paid keys
os.environ["SPRINTO_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "pages.db")
from datetime import timedelta
from streamlit.testing.v1 import AppTest
from database import db
from services import mailbox as M, calendar_service
from agents import scheduling_agent as S

SENT = []
M._smtp_send = lambda m: SENT.append(m.get_body(("plain",)).get_content())
M.configured = lambda: True
calendar_service.mode = lambda: "SIMULATED"
db.init_db()
c = db.insert("companies", name="Acme", website="https://acme.test", qualification_status="REVIEW REQUIRED", qualification_score=60, research_status="COMPLETE")
ct = db.insert("contacts", company_id=c, name="Asha Rao", designation="CTO", email="a@acme.test", role_rank=1, is_simulated=0)


def book():
    made = S.create_meeting(c, ct, S.next_slots(1)[0])
    assert made["ok"], made


def screen():
    def page():
        import pages
        pages.calendar()
    return AppTest.from_function(page, default_timeout=60).run()


book()
next(b for b in screen().button if b.label == "Cancel").click().run()
assert not db.list_where("meetings", company_id=c, meeting_status="CONFIRMED")
assert len(SENT) == 1 and "cancel our call" in SENT[0] and "Best regards," in SENT[0], SENT
print("ok cancel button releases the call and tells the prospect")

book()
next(b for b in screen().button if b.label == "New time").click().run()
assert not db.list_where("meetings", company_id=c, meeting_status="CONFIRMED") and db.list_where("meetings", company_id=c, meeting_status="PROPOSED")
assert len(SENT) == 2 and "Would one of these work" in SENT[1], SENT
M.handle_reply(c, "The second one works.")
assert len(db.list_where("meetings", company_id=c, meeting_status="CONFIRMED")) == 1, SENT[-1]
print("ok new time button offers slots and their pick is booked")
