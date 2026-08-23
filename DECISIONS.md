# Decisions

I'm writing this as I go, not after the fact. If I waited until the end I'd smooth over the parts where I changed my mind, and those parts are the useful ones.

---

## Day 1

Before writing any code I sat with the brief for a while, mainly the line about identity matching being a rabbit hole and not the floor. That's the kind of problem I could happily lose a whole day to — it's interesting, it's got no clean answer, and it would feel like "real work." Which is exactly why I decided not to touch it until the actual requirements were solid. Graceful degradation, idempotency, no duplicate records, runs from a clean clone — none of that is glamorous, all of it is the floor, and none of it works if I spend the day chasing a fuzzy-matching algorithm instead.

So the shape I landed on: two endpoints. `/residents` just shows what's in each source, next to each other, and doesn't pretend to know that a row in one relates to a row in the other. `/resident/<id>` is the only place I attempt an actual match, because with one person you've got name, DOB, address, and town all at once — enough to be confident or not. Trying to do that matching for all 620 residents against 540 benefit rows in one go felt like a different, much harder problem, and a wrong bulk match is a genuinely bad thing to hand someone. I'd rather answer one query well than guess at six hundred.

For the match itself I went with: normalise everything, score across name/DOB/address/town, and only call it a match if the score is a clean 1.0 *and* there's exactly one candidate at that score. Anything short of that — including two records that both hit 1.0 — comes back as `not_confirmed`. I went back and forth on whether to allow, say, 0.9 as "close enough," and decided against it pretty quickly once I thought about what it would actually mean in practice: a benefits record attached to the wrong person because their name was similar. That's not a bug you catch in testing, that's a bug someone finds out about months later. Near matches still show up as candidates so nothing's actually hidden, they just don't get merged automatically.

Pagination turned out to have a nasty little detail baked into the mock service — record boundaries shift, so the same resident can show up on two consecutive pages. First time I ran `/residents` I got a total that was clearly too high and had to go dig through the REST service code to understand why. De-duping by `id` while walking every page fixed it. Small thing, but it's exactly the kind of small thing that would have quietly broken the "no duplicates" requirement if I hadn't gone looking.

Retries: backoff, capped at two, only on things that are actually retryable (5xx, connection errors) — not 4xx, since retrying a 404 is just wasting time. Didn't have to think hard about idempotency because there's no write path here at all. Everything's a GET. That one came for free.

The bit I spent the most actual thought on was what to return when a source is down. My first instinct was to return an error status if the Benefits Register failed. But that felt wrong as soon as I looked at it from the caller's side — I still have a real, correct resident record. Failing the whole request throws that away for no reason. So: 200, `partial: true`, `missing_sources` naming exactly what's absent, and the real error message so it's not a black box. The response tells the truth about what it knows and doesn't know, and lets the caller decide what that's worth.

Didn't build caching or a circuit breaker. Both are called out as "if you have time" in the brief, and I didn't have time to do either one properly — caching especially, since getting the expiry wrong is worse than not caching at all, and I'd rather ship nothing than ship a bad guess at staleness.

---

## Day 2

Woke up to the news that the Benefits Register is staying at 40% failure, permanently, not going back down. Fine — that's the whole point of this exercise, I think: build something, then see what breaks when reality gets worse.

First thing I did was just run the demo a bunch of times and watch it. At 15% (the old default) you can go five or six calls without seeing a failure. At 40% you see it constantly — almost every other request. That's a genuinely different experience of the system, not just a bigger number.

And it found something. My exception handling in the two source adapters was written against the failures I'd actually seen while testing — timeouts, connection errors, malformed XML. Reasonable, specific, and wrong, because "the failures I've seen" isn't the same set as "the failures that can happen." At 40% I hit something that fell through all of those specific `except` clauses and turned into an unhandled exception, which meant the whole request died instead of just that one source degrading. Which is the exact failure mode the floor rules out — a bare error page instead of partial data.

Fix was small: add a plain `except Exception` as the last line in both adapters, so nothing gets through uncaught. Not clever, not interesting, just necessary. If I'm honest, this is the fix I feel best about out of the whole project, because it's the difference between "graceful degradation in the cases I tested" and "graceful degradation, actually."

I thought about whether this was the moment to add a circuit breaker — the source is clearly worse now, so maybe it earns backing off. Decided against it. A breaker makes sense for a source that's comprehensively down. This one isn't down, it's just flaky — it'll fail four times out of ten and then work fine, over and over, forever. A breaker tuned for that would probably just be permanently half-tripped, adding complexity without actually saving anyone anything. Didn't feel worth doing without real numbers on the failure pattern to tune it against, and I don't have that here — I have a config flag.

Didn't add caching either, for the same reason as day 1, though I'll admit the case for it got stronger. Every request that touches the Benefits Register now eats the retry delay on top of the base 0.7–2.4s more often than not. It's slow and it's honest about being slow. I'm choosing to leave that as visible cost rather than paper over it with a cache I haven't thought through.

Before calling this done I ran it against the live 40% register for a while and specifically watched for: `partial` actually flipping true and false across repeated identical calls, the error text in `sources` being something a person could read and act on rather than a raw stack trace, and the resident record never disappearing just because the other source did. All held.

Looking back, if I'd known on day 1 that this was coming, I'd have written the catch-all exception handling from the start instead of finding the gap under pressure on day 2. I'd also have tested against a forced 100% failure rate early on, rather than trusting the default 15% to exercise the failure path — it clearly wasn't exercising it hard enough. I got away with the gap being small this time. That won't always be true.

---

## What this doesn't do

I want this section to be honest rather than reassuring.

- It does not resolve identity across all residents and benefits — only one at a time, on request, and only when it's sure. That's a deliberate scope cut, not an oversight.
- It does not cache anything. Every call is live, every time, including the slow one.
- It does not circuit-break. A source having a bad run gets called just as often as a healthy one.
- It has no persistence, no auth, no UI beyond a plain dashboard — none of that was asked for and none of it got built.
- It has no automated tests. Everything above was checked by running the thing and watching what happened, by hand, more than once. That's real verification, but it's not repeatable, and a reviewer can't re-run it without doing the same manual work I did.

## What I'd fix first

1. Tests. Not because the thing is untested — it is, just not in a form anyone else can rerun — but because right now the only proof any of this works is my word for it. That's the gap I'd close before anything else on this list.
2. A cache for the Benefits Register specifically, with a short expiry I could actually defend out loud, because its latency is the slowest part of this system by a wide margin.
3. Real logging instead of `print` statements. Fine for a demo I'm watching live. Not fine for anything that runs unattended.
