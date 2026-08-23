# Decisions

---

## Day 1 — before writing any code

- Read the brief twice, mainly the line about identity matching being a rabbit hole and *not* the floor. That's exactly the kind of problem I could lose a whole day to for fun, so I decided upfront not to touch it until the boring stuff — degradation, no duplicates, idempotency — was actually solid.
- Decided on two endpoints instead of one:
  - `/residents` — both sources, side by side, no claim that a row in one relates to a row in the other.
  - `/resident/<id>` — the only place I attempt a real match, because one person gives me enough context (name, DOB, address, town) to be genuinely confident or not.
- **Rejected** matching all 620 residents against 540 benefit rows in one bulk pass. A wrong match at that scale is a bad thing to hand someone, and it's a much harder problem than matching one person on request. Chose to answer one query well over guessing at six hundred.

**Matching policy** — the part I went back and forth on most:
- Normalise everything, score across name / DOB / address / town, only call it a match on a clean 1.0 *and* exactly one candidate at that score.
- Considered allowing "close enough" (like 0.9) at one point. Rejected it fast once I actually pictured what it means in practice — a benefits record attached to the wrong person because their name was similar. Not a bug you catch in testing, a bug someone finds months later.
- Near matches still show up as candidates, they just don't auto-merge. Nothing's hidden, it's just not decided for the caller.

**Pagination — found by accident, not by design:**
- First run of `/residents` gave a total that was clearly too high. Dug into the mock REST service and found record boundaries shift, so the same resident can land on two consecutive pages.
- Fixed by de-duping on `id` while walking every page. Small fix, but it's exactly the kind of thing that would've quietly broken the "no duplicates" requirement if I hadn't gone looking.

**Retries and idempotency:**
- Backoff, capped at 2 retries, only on things worth retrying (5xx, connection errors) — not 4xx, since retrying a 404 just wastes time.
- Idempotency mostly came for free: every endpoint is a `GET`, there's no write path to double.

**What I spent the most actual thought on:** what to return when a source is down.
- First instinct was to fail the request. Rejected that — I still have a real, correct resident record; throwing it away because the *other* source failed helps nobody.
- Landed on: `200`, `partial: true`, `missing_sources` naming exactly what's missing, plus the real error text. The response tells the truth about what it knows and lets the caller decide what that's worth.

**Cut on purpose, and knew it at the time:**
- No caching. Brief calls it "if you have time," and getting the expiry wrong is worse than not caching at all.
- No circuit breaker. Same reasoning — didn't have time to do it properly, would rather ship nothing than ship a bad guess.

---

## Day 2 — Benefits Register failure rate goes to 40%, permanently

- Ran the demo repeatedly before touching any code, just to feel the difference. At the old 15% you can go five or six calls without a failure. At 40% you see it almost every other request. Genuinely different system to work against.
- **Found a real gap doing this:** my exception handling in both adapters was written against the failures I'd actually seen in testing — timeouts, connection errors, bad XML. Reasonable, but narrow. At 40% I hit something that fell through all of those specific `except` clauses and became an unhandled exception, which took down the *whole* request instead of just degrading that one source. That's precisely the "bare failure page" the floor rules out.
- **Fix:** a plain `except Exception` as the last line of defence in both adapters, so nothing gets through uncaught anymore. Not clever. Honestly the fix I feel best about in the whole project, because it's the difference between "degrades gracefully in the cases I tested" and "degrades gracefully, actually."
- **Considered** adding a circuit breaker now that the source is clearly worse. **Rejected** it: this source isn't down, it's flaky — fails 4 times in 10, then works fine, repeatedly, forever. A breaker tuned for that would probably sit half-tripped all the time without saving anyone anything. Didn't have real failure-pattern data to tune it against, just a config flag.
- **Considered caching again** — the case got stronger, since retries now stack on top of an already slow source more often than not. Still didn't add it. Chose visible, honest slowness over a cache I hadn't thought through properly.
- **Checked before calling it done:**
  - `partial` actually flips true/false across repeated identical calls.
  - The error text in `sources` is readable by a human, not a raw stack trace.
  - The resident record never disappears just because the other source did.
- **In hindsight:** if I'd known this was coming, I'd have written the catch-all exception handling from day one instead of finding the gap under pressure, and I'd have tested against a forced 100% failure rate early rather than trusting the 15% default to exercise the failure path — it clearly wasn't exercising it hard enough. Got away with the gap being small this time. Won't always be true.

---

## What this doesn't do

Being straightforward here rather than reassuring:

- Does not resolve identity across all residents and benefits — only one at a time, on request, and only when certain. Deliberate scope cut, not an oversight.
- Does not cache anything. Every call is live, every time, including the slow one.
- Does not circuit-break. A source having a bad run gets called exactly as often as a healthy one.
- No persistence, no auth, no UI beyond a plain dashboard — none of it was asked for, none of it got built.
- No automated tests. Everything above was checked by running the thing and watching what happened, more than once, by hand. That's real verification, but it's not something a reviewer can rerun without doing the same manual work.

## What I'd fix first

1. **Tests.** Not because it's untested — it is, just not in a form anyone else can rerun. Right now the only proof any of this works is my word for it. Closing that gap comes before anything else on this list.
2. **A cache for the Benefits Register**, specifically, with a short expiry I could actually defend out loud — its latency is the slowest part of this system by a wide margin.
3. **Real logging instead of `print`.** Fine for a demo I'm watching live. Not fine for anything that runs unattended.
