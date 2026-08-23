# AI Usage
 
A plain account of where AI was used on this project, and where it wasn't.
 
## Where AI was used
 
**Building the dashboard (`web/dashboard.html`).** The operational dashboard layout, styling, the resident lookup form, the combined-records browser, the plain language explanation panel was built with AI assistance. This is presentation code with no bearing on the correctness of the API underneath it, so I leaned on AI more heavily here than anywhere else in the repository: getting a clean, responsive, dependency-free single HTML file to a reasonable visual standard quickly is exactly the kind of task where AI assistance is a clear time win, and getting it wrong has no consequence for the floor requirements (the brief explicitly does not require a UI).
 
**Fixing bugs found during testing.** While testing against the live services including after the Benefits Register's failure rate was raised to 40% I used AI to help diagnose and fix specific issues as I found them, mainly in `app.py`'s exception handling in the source adapters. For example: widening the `except` clauses in `ResidentIndexAdapter.fetch_all` and `BenefitsRegisterAdapter.fetch_all` so an unanticipated exception type degrades that one source to `unavailable` instead of propagating up and breaking the whole request. This is recorded with more context in `DECISIONS.md` under "Day 2," since it was a direct response to the failure rate change.
 
**Minor spots throughout.** A handful of small things elsewhere in the codebase and this documentation docstring wording, error message phrasing, tidying up a few repetitive lines had AI input as I went, rather than being written from scratch by hand every time. Nothing here changed the design or the behaviour of the system; it's the kind of assistance that's closer to a better autocomplete than to decision making.
 
## Where AI was not used
 
The core design decisions what counts as a confirmed match and why, the choice to split `/residents` and `/resident/<id>` instead of attempting a bulk merge, the decision not to build caching or a circuit breaker under time pressure, how to handle the pagination overlap, what to return on a partial failure and why a 200 rather than a 5xx were mine, made and recorded as I went in `DECISIONS.md`. AI assistance on implementation details doesn't change any of that reasoning, and I didn't ask it to make those calls for me.
 
## Why it's split up this way
 
The dashboard is disclosed most fully because it's the largest single piece of AI assisted output in the repository. The bug fixes are disclosed with a pointer to `DECISIONS.md` because the *fix* was AI assisted but the *reasoning about what the fix needed to guarantee* (graceful degradation must hold for exception types I hadn't explicitly enumerated) was not that distinction seemed worth keeping visible rather than collapsing into one blanket statement.
