from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable


DASHBOARD_PATH = Path(__file__).parent / "web" / "dashboard.html"


@dataclass
class SourceResult:
    name: str
    records: list[dict[str, Any]]
    status: str
    error: str | None = None
    attempts: int = 1

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "records": self.records,
                "error": self.error, "attempts": self.attempts}


class SourceAdapter:
    name: str

    def fetch_all(self) -> SourceResult:
        raise NotImplementedError


class SourceRequestError(RuntimeError):
    def __init__(self, message: str, attempts: int):
        super().__init__(message)
        self.attempts = attempts


class HttpAdapter(SourceAdapter):
    def __init__(self, name: str, base_url: str, retries: int = 2,
                 timeout: float = 3.0, opener: Callable[..., Any] = urllib.request.urlopen):
        self.name, self.base_url = name, base_url.rstrip("/")
        self.retries, self.timeout, self.opener = retries, timeout, opener

    def get(self, path: str) -> tuple[bytes, int]:
        request = urllib.request.Request(self.base_url + path, method="GET")
        last_error: str | None = None
        for attempt in range(1, self.retries + 2):
            try:
                with self.opener(request, timeout=self.timeout) as response:
                    if response.status >= 500:
                        raise urllib.error.HTTPError(request.full_url, response.status, "server error", {}, None)
                    return response.read(), attempt
            except urllib.error.HTTPError as exc:
                if 400 <= exc.code < 500:
                    raise
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt <= self.retries:
                    time.sleep(0.1 * (2 ** (attempt - 1)))
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt <= self.retries:
                    time.sleep(0.1 * (2 ** (attempt - 1)))
        raise SourceRequestError(last_error or "source request failed", self.retries + 1)


class ResidentIndexAdapter(HttpAdapter):
    def __init__(self, base_url: str, **kwargs: Any):
        super().__init__("resident_index", base_url, **kwargs)

    def fetch_all(self) -> SourceResult:
        try:
            page, unique, attempts = 1, {}, 0
            while True:
                body, request_attempts = self.get(f"/residents?page={page}&page_size=25")
                attempts += request_attempts
                payload = json.loads(body)
                for record in payload["results"]:
                    unique[record["id"]] = record
                if not payload["has_more"]:
                    break
                page += 1
            return SourceResult(self.name, list(unique.values()), "ok", attempts=attempts)
        except SourceRequestError as exc:
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=exc.attempts)
        except urllib.error.HTTPError as exc:
            return SourceResult(self.name, [], "unavailable", f"{type(exc).__name__}: {exc}", attempts=1)
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=0)
        except Exception as exc:
            return SourceResult(self.name, [], "unavailable", f"unexpected error: {exc}", attempts=0)

    def fetch_one(self, resident_id: str) -> SourceResult:
        try:
            body, attempts = self.get(f"/residents/{urllib.parse.quote(resident_id)}")
            return SourceResult(self.name, [json.loads(body)], "ok", attempts=attempts)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return SourceResult(self.name, [], "not_found", attempts=1)
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=1)
        except SourceRequestError as exc:
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=exc.attempts)
        except (ValueError, json.JSONDecodeError) as exc:
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=0)


class BenefitsRegisterAdapter(HttpAdapter):
    def __init__(self, base_url: str, **kwargs: Any):
        super().__init__("benefits_register", base_url, **kwargs)

    def fetch_all(self) -> SourceResult:
        try:
            body, attempts = self.get("/records")
            root = ET.fromstring(body)
            records = []
            for record in root.findall("Record"):
                records.append({
                    "ref": record.findtext("Ref"), "name": record.findtext("Name"),
                    "born": record.findtext("Born"), "address": record.findtext("Addr"),
                    "town": record.findtext("Town"), "benefit_code": record.findtext("BenefitCode"),
                    "review_due": record.findtext("ReviewDue"),
                })
            return SourceResult(self.name, records, "ok", attempts=attempts)
        except SourceRequestError as exc:
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=exc.attempts)
        except urllib.error.HTTPError as exc:
            return SourceResult(self.name, [], "unavailable", f"{type(exc).__name__}: {exc}", attempts=1)
        except ET.ParseError as exc:
            return SourceResult(self.name, [], "unavailable", str(exc), attempts=0)
        except Exception as exc:  # noqa: BLE001 - last line of defence, see DECISIONS.md
            return SourceResult(self.name, [], "unavailable", f"unexpected error: {exc}", attempts=0)


class UnifiedService:
    def __init__(self, adapters: list[SourceAdapter]):
        self.adapters = adapters

    def read_all(self) -> dict[str, Any]:
        with ThreadPoolExecutor(max_workers=len(self.adapters)) as pool:
            results = list(pool.map(lambda adapter: adapter.fetch_all(), self.adapters))
        sources = {result.name: result.as_dict() for result in results}
        unavailable = [name for name, result in sources.items() if result["status"] != "ok"]
        return {
            "data": {name: result["records"] for name, result in sources.items()},
            "sources": {name: {key: value for key, value in result.items() if key != "records"}
                        for name, result in sources.items()},
            "partial": bool(unavailable),
            "missing_sources": unavailable,
            "identity_matching": "not_attempted",
        }

    @staticmethod
    def _normalise(value: str | None) -> str:
        replacements = {"avenue": "ave", "road": "rd", "street": "st", "lane": "ln"}
        words = re.findall(r"[a-z0-9]+", (value or "").lower())
        return " ".join(replacements.get(word, word) for word in words)

    def _match_benefit(self, resident: dict[str, Any], benefits: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        resident_name = " ".join(sorted(self._normalise(
            f"{resident.get('first_name', '')} {resident.get('last_name', '')}").split()))
        candidates = []
        for benefit in benefits:
            benefit_name = " ".join(sorted(self._normalise(benefit.get("name")).split()))
            name_same = resident_name == benefit_name
            dob_same = resident.get("date_of_birth") == benefit.get("born")
            address_same = self._normalise(resident.get("address_line")) == self._normalise(benefit.get("address"))
            city_same = self._normalise(resident.get("city")) == self._normalise(benefit.get("town"))
            score = .45 * name_same + .35 * dob_same + .15 * address_same + .05 * city_same
            if score >= .8:
                candidates.append({"record": benefit, "confidence": round(score, 2)})
        confirmed = [candidate for candidate in candidates if candidate["confidence"] == 1]
        return (confirmed[0] if len(confirmed) == 1 else None), candidates[:5]

    def read_one(self, resident_id: str) -> tuple[int, dict[str, Any]]:
        resident_adapter = next(adapter for adapter in self.adapters if adapter.name == "resident_index")
        benefits_adapter = next(adapter for adapter in self.adapters if adapter.name == "benefits_register")
        with ThreadPoolExecutor(max_workers=2) as pool:
            resident_future = pool.submit(resident_adapter.fetch_one, resident_id)
            benefits_future = pool.submit(benefits_adapter.fetch_all)
            resident_result, benefits_result = resident_future.result(), benefits_future.result()
        source_meta = {result.name: {key: value for key, value in result.as_dict().items() if key != "records"}
                       for result in (resident_result, benefits_result)}
        if resident_result.status == "not_found":
            return 404, {"error": "resident_not_found", "resident_id": resident_id, "sources": source_meta}
        if resident_result.status != "ok":
            return 200, {"resident": None, "benefit": None, "match": {"status": "unavailable"},
                         "partial": True, "missing_sources": ["resident_index"], "sources": source_meta}
        confirmed, candidates = self._match_benefit(resident_result.records[0], benefits_result.records)
        partial = benefits_result.status != "ok"
        match = ({"status": "confirmed", "confidence": confirmed["confidence"],
                  "method": "exact normalised name, date of birth, address and town"}
                 if confirmed else {"status": "not_confirmed", "candidates": candidates,
                                    "reason": "No unique exact match; records were not merged."})
        return 200, {"resident": resident_result.records[0], "benefit": confirmed["record"] if confirmed else None,
                     "match": match, "partial": partial,
                     "missing_sources": ["benefits_register"] if partial else [], "sources": source_meta}


def make_handler(service: UnifiedService):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, code: int, body: dict[str, Any]) -> None:
            encoded = json.dumps(body, indent=2).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def send_html(self) -> None:
            encoded = DASHBOARD_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:
            try:
                path = urllib.parse.urlparse(self.path).path
                if path == "/":
                    self.send_html()
                elif path == "/health":
                    self.send_json(200, {"status": "ok"})
                elif path == "/residents":
                    self.send_json(200, service.read_all())
                elif path.startswith("/resident/"):
                    resident_id = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                    if not resident_id:
                        self.send_json(400, {"error": "resident_id_required"})
                    else:
                        code, body = service.read_one(resident_id)
                        self.send_json(code, body)
                else:
                    self.send_json(404, {"error": "not_found", "endpoints": ["/", "/health", "/residents", "/resident/<id>"]})
            except Exception as exc:  
                print(f"[api] unhandled error serving {self.path}: {type(exc).__name__}: {exc}")
                try:
                    self.send_json(500, {"error": "internal_error", "detail": "The API hit an unexpected problem handling this request."})
                except Exception:
                    pass

        def log_message(self, fmt: str, *args: Any) -> None:
            print("[api] " + fmt % args)
    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--resident-url", default="http://127.0.0.1:8081")
    parser.add_argument("--benefits-url", default="http://127.0.0.1:8082")
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args()
    service = UnifiedService([
        ResidentIndexAdapter(args.resident_url, retries=args.retries, timeout=args.timeout),
        BenefitsRegisterAdapter(args.benefits_url, retries=args.retries, timeout=args.timeout),
    ])
    print(f"Unified API on http://127.0.0.1:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(service)).serve_forever()


if __name__ == "__main__":
    main()
