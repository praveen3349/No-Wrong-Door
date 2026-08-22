# No Wrong Door

A small, dependency-free unified read API for the supplied Resident Index (JSON/REST) and Benefits Register (XML). It is designed to give staff useful partial data when a source is slow or unavailable.

## Run from a clean clone

Requirement: Python 3.10 or later. No packages need installing.

```bash
git clone <your-repository-url>
cd no-wrong-door
python run_demo.py
```

The command starts both supplied mock services and this API. Keep it running, then in a second terminal:

```bash
python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8090/residents').read().decode())"
```

Open the dashboard at `http://127.0.0.1:8090/` in a browser. Navigation links take you to the overview, resident lookup, records, live API output, and an explanation of the website. Press `Ctrl+C` in the demo terminal to stop all three services.

## API

`GET /` serves the dashboard. `GET /health` returns API health.

`GET /residents` returns an envelope with records from each source, source status, and explicit partial-result information. The sources cannot be joined safely because they have no shared key, so the API does **not** claim that a Resident Index record and Benefits Register record belong to the same person.

`GET /resident/<resident-id>` returns one Resident Index resident plus a Benefits Register record only when there is one exact, normalised match across name, date of birth, address, and town. Near matches are disclosed as candidates and never merged silently. For example: `GET /resident/R-10318`.

Example response shape:

```json
{
  "data": {"resident_index": [], "benefits_register": []},
  "sources": {
    "resident_index": {"status": "ok", "error": null, "attempts": 4},
    "benefits_register": {"status": "unavailable", "error": "...", "attempts": 0}
  },
  "partial": true,
  "missing_sources": ["benefits_register"],
  "identity_matching": "not_attempted"
}
```

An HTTP 200 response can therefore be partial; callers must check `partial` and `sources`. This is intentional graceful degradation, not a silent empty result.

## Verification

```bash
python -m unittest discover -s tests -v
```

The tests cover de-duplication across unstable pages, retrying a transient source error, and degradation when one source is unavailable.

## Structure

- `app.py` — HTTP API, assembly logic, and independent source adapters.
- `web/dashboard.html` — responsive, dependency-free operational dashboard.
- `services/` — the supplied mock services and data, included so the demo is self-contained.
- `run_demo.py` — portable one-command demo launcher.
- `DECISIONS.md` — policy, trade-offs, and known limits.
- `AI-USAGE.md` — disclosure of AI assistance.
