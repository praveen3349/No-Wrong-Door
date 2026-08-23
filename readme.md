# No Wrong Door

## Project structure

```
No-Wrong-Door/
├── app.py                 # Unified API: source adapters, matching, HTTP server
├── demo.py                # One command launcher for all three services
├── readme.md               # You are here
├── DECISIONS.md           # What was chosen, rejected, cut, and why written as it happened
├── AI-USAGE.md             # Disclosure of where AI assistance was used
├── services/
│   ├── rest_service.py    # Supplied Resident Index mock (REST/JSON)
│   ├── xml_service.py     # Supplied Benefits Register mock (XML, unreliable)
│   ├── run_both.sh         # Starts just the two upstream mocks
│   └── _rest_data.json / _xml_data.json   # Supplied fixture data
└── web/
    └── dashboard.html      # Operational dashboard served at /
```

A small, dependency-free **unified read API** that sits in front of two systems that were never designed to talk to each other:

| Source | Protocol | Port | Notes |
|---|---|---|---|
| Resident Index | REST / JSON, paginated | `8081` | 620 records. Pages can overlap — the same record can legitimately appear on two consecutive pages. |
| Benefits Register | Legacy XML | `8082` | 540 records. Fails on **40% of calls** and takes 0.7–2.4s to respond, even when it succeeds. |

A caseworker should never have to know that. They ask "who is this person and what do we know about them," and they get an answer — complete when both systems cooperate, honest and partial when one of them doesn't.

The whole thing is Python standard library only. No `pip install`, no database, no build step.

---

## Running it from a clean clone

**Requirement:** Python 3.10+. Nothing else.

```bash
git clone https://github.com/praveen3349/No-Wrong-Door.git
cd No-Wrong-Door
python demo.py
```

`demo.py` starts all three processes for you the Resident Index, the Benefits Register (pre-configured at its **40% failure rate**), and the unified API — and keeps them running in the foreground. It refuses to start if ports `8081`, `8082`, or `8090` are already busy, and it tells you exactly which one.

Open **http://127.0.0.1:8090/** in a browser for the dashboard, or hit the API directly:

```bash
curl http://127.0.0.1:8090/residents
curl http://127.0.0.1:8090/resident/R-10575
```

If you'd rather run the two mock services on their own (for example, to tune the failure rate manually), `services/run_both.sh` does the same job for the two upstream services only:

```bash
BENEFITS_FAILURE_RATE=0.40 services/run_both.sh
```

---

## The API — `http://127.0.0.1:8090`

| Endpoint | What it does |
|---|---|
| `GET /` | The dashboard (see below). |
| `GET /health` | Liveness check for the unified API itself. `{"status": "ok"}` |
| `GET /residents` | Every record from **both** sources, side by side, with per-source status. Never merges across sources. |
| `GET /resident/<id>` | One resident, plus their benefits record **only if it can be matched with confidence** — see [Matching](#matching-two-systems-with-no-shared-key) below. |

### `GET /residents`

Pulls every page from the Resident Index and de-duplicates by `id` (see [Pagination](#pagination-that-lies-a-little)), and the full record set from the Benefits Register. Returns both lists as-is, next to a `sources` block reporting what actually happened on the wire.

```json
{
  "data": {
    "resident_index": [ /* 620 deduplicated records */ ],
    "benefits_register": [ /* records, or fewer/none if the source failed */ ]
  },
  "sources": {
    "resident_index": { "status": "ok", "error": null, "attempts": 27 },
    "benefits_register": { "status": "ok", "error": null, "attempts": 1 }
  },
  "partial": false,
  "missing_sources": [],
  "identity_matching": "not_attempted"
}
```

`identity_matching: "not_attempted"` is deliberate here — the two lists have no shared key, so this endpoint makes no claim about which resident owns which benefit record. It reports data, not conclusions.

### `GET /resident/<id>` — the merged view

This is the one endpoint that *does* attempt a match, because a single resident gives enough context (name, date of birth, address, town) to do it safely. It looks up the resident by ID, fetches the full benefits list in parallel, and checks for **one unique, exact, normalised match**.

**Confirmed match** — `GET /resident/R-10575`:

```json
{
  "resident": {
    "id": "R-10575",
    "first_name": "James",
    "last_name": "Underhill",
    "date_of_birth": "2004-03-27",
    "address_line": "193 Ash Ave",
    "city": "Northgate",
    "phone": "555-977-2268",
    "program_status": "Closed",
    "last_contact": "2025-11-13"
  },
  "benefit": {
    "ref": "NO/2018/4575",
    "name": "UNDERHILL, James",
    "born": "2004-03-27",
    "address": "193 Ash Avenue",
    "town": "Northgate",
    "benefit_code": "TRN-1",
    "review_due": "2026-08-23"
  },
  "match": {
    "status": "confirmed",
    "confidence": 1.0,
    "method": "exact normalised name, date of birth, address and town"
  },
  "partial": false,
  "missing_sources": [],
  "sources": {
    "resident_index": { "status": "ok", "error": null, "attempts": 1 },
    "benefits_register": { "status": "ok", "error": null, "attempts": 1 }
  }
}
```

**No confident match** — e.g. `GET /resident/R-10574`. The resident is real and returned in full; the benefit is not, because nothing cleared the bar:

```json
{
  "resident": {
    "id": "R-10574",
    "first_name": "Linda",
    "last_name": "Jarrett",
    "date_of_birth": "2001-07-21",
    "address_line": "444 Maple Ave",
    "city": "Ash Hill",
    "phone": "555-651-8068",
    "program_status": "Closed",
    "last_contact": "2026-02-12"
  },
  "benefit": null,
  "match": {
    "status": "not_confirmed",
    "candidates": [],
    "reason": "No unique exact match; records were not merged."
  },
  "partial": false,
  "missing_sources": [],
  "sources": {
    "resident_index": {
      "status": "ok",
      "error": null,
      "attempts": 1
    },
    "benefits_register": {
      "status": "ok",
      "error": null,
      "attempts": 2
    }
  }
}
```

**Benefits Register unavailable** — the resident is still returned, `partial` flips to `true`, and the caller is told exactly why the benefit is missing rather than being handed an empty field that looks the same as "no benefit exists":

```json
{
  "resident": { "id": "R-10001", "...": "..." },
  "benefit": null,
  "match": { "status": "not_confirmed", "candidates": [], "reason": "No unique exact match; records were not merged." },
  "partial": true,
  "missing_sources": ["benefits_register"],
  "sources": {
    "resident_index": { "status": "ok", "error": null, "attempts": 1 },
    "benefits_register": {
      "status": "unavailable",
      "error": "URLError: <urlopen error [Errno 111] Connection refused>",
      "attempts": 3
    }
  }
}
```

An HTTP **200** can be partial. Callers must check `partial` and `sources` — a 200 is not a promise of completeness, it's a promise that the API did not crash or lie.

---

## How a request actually flows

```mermaid
flowchart TD
    C(["Caseworker / client"]) -->|"GET /resident/id"| API["Unified API :8090"]

    API --> P1["Fetch resident\nby ID"]
    API --> P2["Fetch full benefits list"]
    P1 -.->|"in parallel"| P2

    P1 --> RI[("Resident Index REST :8081")]
    P2 --> BR[("Benefits Register XML :8082\n40% failure . 0.7-2.4s")]

    RI -->|"200"| RIOK["resident record"]
    RI -->|"404"| RI404["404 resident_not_found"]

    BR -->|"200"| BROK["benefit records"]
    BR -->|"500 or timeout\nretried x2, backoff"| BRFail["source marked\nunavailable"]

    RIOK --> M{"Normalise & compare\nname, DOB, address, town"}
    BROK --> M
    BRFail --> Partial["benefit: null\npartial: true\nmissing_sources: benefits_register"]

    M -->|"exactly one\nexact match"| Confirmed["match: confirmed\nconfidence 1.0\nbenefit merged in"]
    M -->|"zero, or more\nthan one candidate"| NotConfirmed["match: not_confirmed\nbenefit: null\nnever guesses"]

    Confirmed --> Resp(["200 JSON response\nresident + benefit + match + sources"])
    NotConfirmed --> Resp
    Partial --> Resp
    RI404 --> Resp404(["404 JSON response"])
```

Two rules hold everywhere on this diagram: **a failure in one source never blocks the other**, and **an uncertain match is reported as uncertain, never silently merged.**

---

## Pagination that lies a little

The Resident Index's page boundaries are not stable — a record can appear on two consecutive pages if it moves near a boundary between requests (this mirrors a real index sorted by a field that other processes are updating live). `GET /residents` walks every page and **de-duplicates by `id`** before returning anything, so the unified view never contains the same resident twice. This is covered directly by the sample data: 620 unique residents come back even though the raw pages, summed naively, contain more rows than that.

## Matching two systems with no shared key

There is no ID that both systems agree on. Matching is done by normalising and comparing **name, date of birth, address, and town**, and a merge only happens on a unique, exact, weighted-score match (see `DECISIONS.md` for the exact policy and why near-matches are surfaced, never guessed at). If it isn't certain, `benefit` is `null` and the reason is explicit. Being wrong quietly is worse than not merging at all.

## The Benefits Register is unreliable, and that's expected

At the currently configured **40% failure rate**, roughly two in five calls to `/records` return a `500`. The unified API retries transient failures (exponential backoff, capped at 2 retries), and if the source is still down after retrying, it returns everything it *does* have — from the Resident Index — with `partial: true` and the reason clearly stated. It never returns a bare error page for a single-source failure, and it never pretends the missing source had nothing to say.

---



