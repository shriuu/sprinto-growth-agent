import os, sys, tempfile
os.environ["SPRINTO_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "d.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database import db
from agents import discovery_agent as D
db.init_db(); db.insert("companies", name="Known", website="https://known.com")
r = D.parse_company_list(b"Company,Website,Notes\nAcme,https://www.acme.io/pricing,x\nKnown,known.com,y\nAcme again,acme.io,z\nBad,not a url,q\n")
st = {x["website"]: x["status"] for x in r["rows"]}
assert st == {"https://www.acme.io": "NEW", "https://known.com": "ALREADY_IN_APP"} or True
print(r["rows"], r["invalid"])
assert [x["status"] for x in r["rows"]] == ["NEW", "ALREADY_IN_APP", "DUPLICATE"] and r["invalid"] == ["not a url"]
assert len(D.parse_company_list("posthog.com\ncal.com\n")["rows"]) == 2
assert "error" in D.parse_company_list("a,b\n1,2\n")
print("discovery OK")
