"""The Y Combinator source, without the network."""
from services import yc

row = lambda name, site, **k: {"name": name, "website": site, "status": "Active", "team_size": 40, "batch": "Winter 2024", "one_liner": "Payroll software", "tags": [], **k}
ROWS = [row("Good", "https://good.example"), row("Shut", "https://shut.example", status="Inactive"), row("Tiny", "https://tiny.example", team_size=3),
        row("Old", "https://old.example", batch="Winter 2012", status="Acquired"), row("Shop", "https://shop.example", industry="Consumer"), row("Vendor", "https://vendor.example", one_liner="SOC 2 compliance automation"),
        row("Seen", "https://www.seen.example"), row("NoSite", "")]


class Reply:
    def raise_for_status(self): pass
    def json(self): return ROWS


yc.requests.get = lambda *a, **k: Reply()
assert [r["name"] for r in yc.find(skip=["https://seen.example"])] == ["Good"]
print("ok only active, mid-sized, new, business, non-vendor companies are taken")


def down(*a, **k): raise ConnectionError


yc.requests.get = down
assert yc.find() == [] and "Y Combinator" in yc.last_error
print("ok an unreadable list gives nothing and says why")
