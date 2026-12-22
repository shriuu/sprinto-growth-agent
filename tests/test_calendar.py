"""The call calendar shows booked, offered, busy, open and past slots. Nothing external."""
import os, sys, tempfile
from datetime import datetime
os.environ["SPRINTO_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "cal.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import live_page as L

now = datetime(2026, 12, 22, 12, 0, tzinfo=L.IST)
days = L.call_days(now)
assert len(days) == 5 and all(d.weekday() < 5 for d in days) and days[0] == now.date()
meet = lambda h, status: {"company_id": 1, "start_time": f"2026-12-23T{h}:00:00+05:30", "end_time": f"2026-12-23T{h}:30:00+05:30", "meeting_status": status}
busy = [(datetime(2026, 12, 23, 14, 0, tzinfo=L.IST), datetime(2026, 12, 23, 15, 0, tzinfo=L.IST))]
grid = dict(L.slot_grid(days, now, [meet("10", "CONFIRMED"), meet("11", "PROPOSED")], busy, {1: "Co"}))
assert grid["10:00"][1] == ("booked", "Co") and grid["11:00"][1] == ("held", "Offered: Co")
assert grid["14:30"][1] == ("busy", "Busy") and grid["15:00"][1] == ("open", "Open") and grid["10:00"][0][0] == "past"
print("ok call calendar")
