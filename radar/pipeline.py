"""contracts/ -> extract (LLM) -> verify (code) -> merge amendments -> human corrections -> compute (code)."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from . import dates
from .llm import FIELDS, Extractor
from .verify import injection_spans, verify_field

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "data" / "contracts"
EXTRACTIONS = ROOT / "outputs" / "extractions"      # raw model output, one JSON per file (= replay cache)
CORRECTIONS = ROOT / "data" / "corrections.json"     # human decisions, kept apart from model output
USD_TO_INR = 84

# fields an amendment may NOT override (they describe the amendment itself)
AMENDMENT_SELF_FIELDS = {"vendor", "effective_date"}


def group_files(folder: Path = CONTRACTS) -> dict[str, dict]:
    groups: dict[str, dict] = {}
    for p in sorted(folder.glob("*.txt")):
        cid = p.name.split("_")[0]
        g = groups.setdefault(cid, {"base": None, "amendments": []})
        m = re.search(r"_amendment_(\d+)", p.name)
        if m:
            g["amendments"].append((int(m.group(1)), p))
        else:
            if g["base"] is not None:
                g.setdefault("problems", []).append(f"two base contracts: {g['base'].name}, {p.name}")
            g["base"] = p
    for g in groups.values():
        g["amendments"] = [p for _, p in sorted(g["amendments"])]  # later amendment applied last
    return groups


def extract_file(extractor: Extractor, path: Path, save: bool) -> dict:
    """Returns {"raw": model json | None, "error": str | None}."""
    text = path.read_text(encoding="utf-8")
    try:
        raw = extractor.extract(path.name, text)
        out = {"raw": raw, "error": None}
    except Exception as e:  # a failed call must not hide the contract — it becomes needs review
        out = {"raw": None, "error": f"{type(e).__name__}: {e}"}
    if save:
        EXTRACTIONS.mkdir(parents=True, exist_ok=True)
        rec = {"file": path.name, "model": extractor.name,
               "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **out}
        (EXTRACTIONS / f"{path.stem}.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return out


def verify_file(path: Path, extraction: dict) -> dict:
    source = path.read_text(encoding="utf-8")
    inj = injection_spans(source)
    raw = extraction.get("raw") or {}
    warnings = list(raw.get("warnings") or [])
    if inj:
        warnings.append("File contains text addressed to automated systems; it was ignored as a "
                        "contract term: \"" + inj[0][:160] + "\"")
    fields = {}
    keys = FIELDS + (["amends_agreement_dated"] if raw.get("doc_type") == "amendment" else [])
    for f in keys:
        rec = verify_field(f, raw.get(f), source, inj)
        rec["file"] = path.name
        fields[f] = rec
    return {"file": path.name, "doc_type": raw.get("doc_type"), "fields": fields,
            "warnings": warnings, "error": extraction.get("error")}


def load_corrections(path: Path = CORRECTIONS) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def merge(cid: str, base: dict, amendments: list[dict], corrections: dict) -> dict:
    fields = {f: dict(r) for f, r in base["fields"].items()}
    problems: list[str] = []
    warnings = list(base["warnings"])
    if base["error"]:
        problems.append(f"extraction failed for {base['file']}: {base['error']}")

    for am in amendments:
        warnings += am["warnings"]
        if am["error"]:
            problems.append(f"extraction failed for amendment {am['file']}: {am['error']}")
            continue
        # check the amendment really points at this contract
        target = am["fields"].get("amends_agreement_dated", {})
        eff = fields.get("effective_date", {})
        if target.get("status") != "verified" or target.get("value") != eff.get("value"):
            problems.append(f"{am['file']} says it amends the agreement dated {target.get('value')}, "
                            f"but {base['file']} is effective {eff.get('value')}")
        for f, rec in am["fields"].items():
            if f in AMENDMENT_SELF_FIELDS or f == "amends_agreement_dated" or rec["status"] == "missing":
                continue
            rec = dict(rec)
            rec["overrides"] = {"value": fields[f]["value"], "file": fields[f]["file"]}
            fields[f] = rec  # amendment prevails; later amendment applied later, so it wins

    for f, c in (corrections.get(cid) or {}).items():
        if f not in fields:
            continue
        fields[f] = {**fields[f], "value": c["value"], "status": "human",
                     "reason": c.get("note"), "corrected_by": c.get("by"), "corrected_at": c.get("at")}
    return {"fields": fields, "problems": problems, "warnings": warnings}


def _ok(fields, *names) -> bool:
    return all(fields[n]["status"] in ("verified", "human") for n in names)


def compute(cid: str, merged: dict, today: date = dates.TODAY) -> dict:
    """Deterministic: everything a date depends on must be verified (or set by a human)."""
    F = merged["fields"]
    v = {f: r["value"] for f, r in F.items()}
    review: list[str] = list(merged["problems"])
    out = {"contract_id": cid, "vendor": v["vendor"] if _ok(F, "vendor") else None,
           "effective_date": v["effective_date"] if _ok(F, "effective_date") else None,
           "auto_renew": None, "renewal_term_months": None, "notice_days": None, "notice_basis": None,
           "annual_fee_inr": None, "status": None, "current_term_end": None, "notice_deadline": None}

    for f, r in F.items():
        if r["status"] == "needs_review":
            review.append(f"{f}: {r['reason']}")

    # fee
    if _ok(F, "fee_amount", "fee_currency", "fee_period"):
        amt = float(v["fee_amount"]) * (USD_TO_INR if v["fee_currency"] == "USD" else 1)
        out["annual_fee_inr"] = round(amt * (12 if v["fee_period"] == "monthly" else 1))
    else:
        review.append("annual fee could not be confirmed")

    tt = v["term_type"] if _ok(F, "term_type") else None
    if tt is None:
        review.append("could not confirm whether/how the contract renews")
    elif tt == "evergreen":
        out.update(auto_renew=True, status="evergreen")
        if _ok(F, "notice_days", "notice_basis"):
            out.update(notice_days=v["notice_days"], notice_basis=v["notice_basis"])
    elif tt in ("no_renewal", "terminating"):
        out["auto_renew"] = False
        end = None
        if _ok(F, "end_date"):
            end = date.fromisoformat(v["end_date"])
        elif _ok(F, "effective_date", "initial_term_months"):
            end = dates.term_end(date.fromisoformat(v["effective_date"]), v["initial_term_months"])
        else:
            review.append("cannot work out when the contract ends")
        if end:
            out["current_term_end"] = end.isoformat()
            out["status"] = "expired" if end < today else "terminating"
    elif tt == "auto_renew":
        out["auto_renew"] = True
        out["status"] = "active"
        if _ok(F, "renewal_term_months"):
            out["renewal_term_months"] = v["renewal_term_months"]
        if _ok(F, "notice_days", "notice_basis"):
            out.update(notice_days=v["notice_days"], notice_basis=v["notice_basis"])
        if _ok(F, "effective_date", "initial_term_months", "renewal_term_months"):
            end = dates.current_term_end(date.fromisoformat(v["effective_date"]), v["initial_term_months"],
                                         v["renewal_term_months"], True, today)
            out["current_term_end"] = end.isoformat()
            if out["notice_days"] is not None:
                out["notice_deadline"] = dates.notice_deadline(end, out["notice_days"],
                                                               out["notice_basis"]).isoformat()
        else:
            review.append("cannot work out the current term end")
        if out["notice_deadline"] is None:
            review.append("notice deadline could not be confirmed")

    # needs review only if something still unresolved (human corrections clear their field)
    out["needs_review"] = bool(review)
    return {"prediction": out, "review_reasons": review, "fields": F, "warnings": merged["warnings"]}


def build_radar(extractor: Extractor | None = None, save: bool = False, folder: Path = CONTRACTS,
                corrections: dict | None = None, today: date = dates.TODAY) -> list[dict]:
    """extractor=None -> read saved extractions (replay)."""
    from .llm import ReplayExtractor
    extractor = extractor or ReplayExtractor(EXTRACTIONS)
    corrections = load_corrections() if corrections is None else corrections
    rows = []
    for cid, g in group_files(folder).items():
        if g["base"] is None:
            rows.append({"prediction": {"contract_id": cid, "needs_review": True},
                         "review_reasons": ["amendment found but no base contract"], "fields": {}, "warnings": []})
            continue
        base = verify_file(g["base"], extract_file(extractor, g["base"], save))
        ams = [verify_file(p, extract_file(extractor, p, save)) for p in g["amendments"]]
        merged = merge(cid, base, ams, corrections)
        merged["problems"] += g.get("problems", [])
        row = compute(cid, merged, today)
        row["files"] = [g["base"].name] + [p.name for p in g["amendments"]]
        rows.append(row)
    return rows


def sort_key(row: dict):
    p = row["prediction"]
    # needs-review items with no deadline go to the top: unknown is more urgent than known-far
    return (0 if p.get("needs_review") and not p.get("notice_deadline") else 1,
            p.get("notice_deadline") or "9999-12-31", p["contract_id"])
