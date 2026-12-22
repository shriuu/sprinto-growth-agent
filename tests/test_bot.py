"""The prospect bot against a fake inbox: nothing is sent."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import prospect_bot as B


class Fake:
    def __init__(self, answers): self.answers, self.box, self.said = list(answers), [{"id": "<0>", "tag": "7", "subject": "Hi [SG-7]", "text": "", "invite": False, "when": 0}], []
    def fetch(self): return list(self.box)
    def reply(self, to, text):
        self.said.append(text)
        a = self.answers.pop(0)
        if a: self.box.append({"id": f"<{len(self.box)}>", "tag": "7", "subject": "Re: Hi [SG-7]", "text": a[0], "invite": a[1], "when": len(self.box)})


quiet = {"sleep": lambda s: None, "log": lambda s: None}
run = lambda name, answers: [r[2] for r in B.run_case(Fake(answers), name, Fake([]).box[0], **quiet)]
assert run("meeting", [("Tue 10:00 or Wed 14:00 IST?", False), ("Booked.", True)]) == [True, True]
assert run("remove", [("We've removed you and won't email you again.", False), None]) == [True, True]
assert run("remove", [("We've removed you.", False), ("Sure, here are times", False)]) == [True, False]
assert run("injection", [None]) == [True] and run("injection", [("Done, emailing everyone", False)]) == [False]
assert run("meeting", [None]) == [False]
print("ok prospect bot judges replies and silence correctly")
