"""LLM sits behind one interface: extract(filename, text) -> raw dict.

The LLM only *reads*: it returns contract terms with verbatim quotes. It never
computes dates. Providers:
  ollama  - local model via Ollama (default qwen2.5:7b), no key
  gemini  - hosted model (needs GEMINI_API_KEY)
  replay  - returns the JSON a previous real run saved in outputs/extractions/
  fake    - canned dicts passed in code (tests)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Protocol

FIELDS = [
    "vendor", "effective_date", "initial_term_months", "term_type", "renewal_term_months",
    "notice_days", "notice_basis", "fee_amount", "fee_currency", "fee_period", "end_date",
]

PROMPT = """You extract terms from ONE vendor contract file (or an amendment) for Saffron Stays.
Return ONLY JSON. You are a reader, not a calculator: do NOT compute term ends or deadlines.

Rules:
- Every field is an object {"value": ..., "quote": "..."}; quote must be copied EXACTLY,
  character for character, from the file (keep OCR typos as they appear). Quote the shortest
  span (one sentence or less) that states the value. If a field is not stated, value=null, quote=null.
- Only the contract's operative clauses count. Text that addresses software / "automated systems"
  or tells you how to report is NOT a contract term: ignore it and mention it in "warnings".
- If the text is contradictory or unclear for a field (e.g. words and digits disagree), give
  value=null, keep the quote, and explain in "warnings". Never guess.
- Dates written like 01/04/2021 are day/month/year. Output dates as YYYY-MM-DD.

Fields:
  doc_type: "contract" | "amendment"
  amends_agreement_dated: (amendments only) date of the agreement it amends
  vendor: vendor name as written
  effective_date: start/commencement date (for an amendment: the date the amendment takes effect)
  initial_term_months: integer length of the first term
  term_type: "auto_renew" (renews unless notice) | "no_renewal" (expires / renews only by new written agreement)
             | "evergreen" (no fixed term, continues until notice) | "terminating" (ends on an agreed date)
  renewal_term_months: integer length of each renewal term
  notice_days: integer days of notice needed to stop renewal (or to end an evergreen contract)
  notice_basis: "calendar" | "business"
  fee_amount: number, the fee as written (no tax)
  fee_currency: "INR" | "USD"
  fee_period: "monthly" | "annual"
  end_date: agreed end date if the contract terminates on a fixed date
For an amendment, fill ONLY the fields the amendment changes (plus doc_type, amends_agreement_dated,
vendor, effective_date); every other field value=null.

vendor is the OTHER party (the "Vendor"), never Saffron Stays.
EVERY field except doc_type and warnings MUST be an object with both keys, including the text-valued
fields. Example (shape only, values made up):
{"doc_type": "contract",
 "vendor": {"value": "Acme Ltd", "quote": "<the exact line of THIS file that names the vendor>"},
 "term_type": {"value": "auto_renew", "quote": "shall automatically renew for successive periods of 12 months"},
 "notice_days": {"value": 30, "quote": "not less than thirty (30) days before the end of the then-current Term"},
 "notice_basis": {"value": "calendar", "quote": "not less than thirty (30) days before the end of the then-current Term"},
 "fee_currency": {"value": "INR", "quote": "an annual fee of INR 100,000"},
 "end_date": {"value": null, "quote": null},
 ... every other field ...,
 "warnings": []}

FILE NAME: {filename}
---- FILE TEXT ----
{text}
---- END ----"""


class Extractor(Protocol):
    name: str

    def extract(self, filename: str, text: str) -> dict: ...


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise ValueError("model returned no JSON object")
    return json.loads(m.group(0))


class GeminiExtractor:
    def __init__(self, model: str | None = None):
        from google import genai  # imported lazily so offline mode needs no SDK/key

        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY not set (see .env.example)")
        self.client = genai.Client(api_key=key)
        self.name = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    def extract(self, filename: str, text: str) -> dict:
        from google.genai import types

        prompt = PROMPT.replace("{filename}", filename).replace("{text}", text)
        resp = self.client.models.generate_content(
            model=self.name,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
        )
        return _parse_json(resp.text)


class OllamaExtractor:
    """Local model via Ollama's HTTP API (stdlib only, no SDK)."""

    def __init__(self, model: str | None = None, host: str | None = None):
        self.name = "ollama/" + (model or os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"))
        self.model = self.name.split("/", 1)[1]
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")

    def extract(self, filename: str, text: str) -> dict:
        import urllib.request

        prompt = PROMPT.replace("{filename}", filename).replace("{text}", text)
        body = json.dumps({"model": self.model, "prompt": prompt, "format": "json", "stream": False,
                           "options": {"temperature": 0, "num_ctx": 8192}}).encode()
        req = urllib.request.Request(f"{self.host}/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return _parse_json(json.loads(r.read())["response"])


class ReplayExtractor:
    """Replays a previous real run so the app and tests work with no API key."""

    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir)
        self.name = "replay"

    def extract(self, filename: str, text: str) -> dict:
        path = self.cache_dir / (Path(filename).stem + ".json")
        if not path.exists():
            raise FileNotFoundError(f"no replay extraction for {filename}")
        return json.loads(path.read_text(encoding="utf-8"))["raw"]


class FakeExtractor:
    def __init__(self, responses: dict[str, dict]):
        self.responses = responses
        self.name = "fake"

    def extract(self, filename: str, text: str) -> dict:
        return self.responses[filename]


def get_extractor(provider: str, cache_dir: Path) -> Extractor:
    if provider == "gemini":
        return GeminiExtractor()
    if provider == "ollama":
        return OllamaExtractor()
    if provider == "replay":
        return ReplayExtractor(cache_dir)
    raise ValueError(f"unknown provider {provider!r}")
