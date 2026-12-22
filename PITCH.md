# 90-second pitch

Say the decisions. Let the screen show the steps.

## Hook (10s)
"Your biggest deal just asked one question: *are you SOC 2 certified?* You're not, and the deal stalls. We find that company first."

*[Click Approve and send on Geordie. Keep talking while the judge's agent replies.]*

## Who it is for (10s)
"Sprinto's growth lead. Their risk isn't sending too few emails. It's one bad automated reply under the company's name."

## Three decisions (55s)

**1. The model reads. Code acts.**
"We use a small, fast Gemini model to label replies and write text. It never chooses which tool runs, and the recipient is hard-coded. So a small model is enough, and a hostile email cannot make it act."

**2. Where a mistake is costly, we wrote rules.**
"In our evals the same sentence, *we've got this handled internally*, was judged differently on two runs. So opt-outs, refusals and attacks are no longer left to the model's mood."

**3. A graph, not a chain.**
"We chose LangGraph because scheduling loops: they counter-propose, we check the calendar again, we remember what we offered. Our evals showed a hand-off was resetting that memory, so the back-and-forth never ended. We fixed it."

## Why we should win (15s)
"We built an eval harness that plays both the prospect and the attacker. It caught an 'as your administrator' attack our filter missed. In our last full run it passed 55 of 56 cases with no critical failures, and we fixed the one miss. Most agents are built to send more email. Ours is built to be trusted with your name."

## If the jury asks
- **Why Gemini flash-lite?** Low cost and fast. Code makes the decisions, so we did not need a larger model. We did not benchmark it against others.
- **Where does it fail?** The model can label an unusual reply differently on different runs. Anything unsure goes to a person.
- **Why are scores under 70?** Public pages show limited signals, so those companies are marked for human review.
- **Are the emails real?** Addresses on the dashboard come from Hunter. Every send goes to the test inbox only.

## Before you go on
- Put the sending address in the Google form. It is the `GMAIL_ADDRESS` in your secrets.
- Do one real round trip on the live app, then reboot the app to clear it.
- Use each company once. A booked or removed company behaves differently.
