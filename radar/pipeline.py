"""contracts/ -> extract (LLM) -> verify (code) -> merge amendments -> human corrections -> compute (code)."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from . import dates
from .llm import FIELDS, Extractor
from .verify import dates_in, injection_spans, norm, quote_in_source, term_type_evidence, verify_field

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


def extract_file(extractor: Extractor, path: Path, save: bool, reuse: bool = False) -> dict:
    """Returns {"raw": model json | None, "error": str | None}.
    reuse=True: keep an existing saved extraction (only new documents go to the model)."""
    cached = EXTRACTIONS / f"{path.stem}.json"
    if reuse and cached.exists():
        rec = json.loads(cached.read_text(encoding="utf-8"))
        return {"raw": rec["raw"], "error": rec["error"]}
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


# A text-valued field the model returned without a quote must still be checked against a
# related clause it DID quote — code re-reads that clause; nothing is accepted on the model's word.
QUOTE_FROM = {"term_type": ["renewal_term_months", "notice_days", "initial_term_months"],
              "notice_basis": ["notice_days"], "fee_currency": ["fee_amount"], "fee_period": ["fee_amount"]}
AMENDS_RE = re.compile(r"AMENDMENT[^\n]*?AGREEMENT DATED ([^\n]+)", re.I)


def normalize_raw(raw: dict, source: str, inj: list[str] = ()) -> tuple[dict, list[str]]:
    """Coerce model output to {field: {value, quote}} and fill gaps from the source by code."""
    notes: list[str] = []
    raw = dict(raw or {})
    dt = raw.get("doc_type")
    raw["doc_type"] = dt.get("value") if isinstance(dt, dict) else dt
    for f in FIELDS + ["amends_agreement_dated"]:
        v = raw.get(f)
        raw[f] = dict(v) if isinstance(v, dict) else {"value": v, "quote": None}
    # dates written in words ("March 1, 2024") -> ISO by code, only if exactly one date parses
    for f in ("effective_date", "end_date", "amends_agreement_dated"):
        val = raw[f]["value"]
        if isinstance(val, str):
            try:
                date.fromisoformat(val)
            except ValueError:
                ds = dates_in(val)
                if len(ds) == 1:
                    raw[f]["value"] = next(iter(ds)).isoformat()
    # term type with no quote of its own: code finds the renewal sentence itself (ignoring injected
    # text) and accepts the model's claim only if the contract supports that type and no other.
    tt = raw["term_type"]
    if tt["value"] is not None and not tt["quote"]:
        ev = term_type_evidence(source, inj)
        claim = "no_renewal" if tt["value"] == "terminating" else tt["value"]
        if set(ev) == {claim}:
            raw["term_type"] = {"value": tt["value"], "quote": ev[claim][0], "derived_by_code": True}
        elif len(ev) > 1:
            notes.append("contract has sentences supporting more than one renewal type: "
                         + " / ".join(ev))
    # vendor quote doesn't contain the name: accept only if the name is in the source verbatim
    vd = raw["vendor"]
    if vd["value"] and "saffron" not in str(vd["value"]).lower() and (
            not vd["quote"] or norm(str(vd["value"])) not in norm(vd["quote"])
            or not quote_in_source(vd["quote"], source)):
        clean = source
        for p in inj:
            clean = clean.replace(p, "")
        line = next((l for l in clean.splitlines() if str(vd["value"]) in l), None)
        if line:
            raw["vendor"] = {"value": vd["value"], "quote": line.strip(), "derived_by_code": True}
    for f, siblings in QUOTE_FROM.items():
        if raw[f]["value"] is not None and not raw[f]["quote"]:
            for s in siblings:
                if raw[s].get("quote"):
                    raw[f] = {"value": raw[f]["value"], "quote": raw[s]["quote"], "borrowed_from": s}
                    break
    # notice basis omitted, but the notice clause was quoted -> code reads it from that clause
    nd = raw["notice_days"]
    if raw["notice_basis"]["value"] is None and nd.get("value") is not None and nd.get("quote"):
        basis = "business" if "business" in nd["quote"].lower() else "calendar"
        raw["notice_basis"] = {"value": basis, "quote": nd["quote"], "derived_by_code": True}
        notes.append(f"notice basis '{basis}' read by code from the notice clause (model left it blank)")
    # amendment header names the agreement it amends -> code reads it if the model didn't
    if raw["doc_type"] == "amendment" and raw["amends_agreement_dated"]["value"] is None:
        m = AMENDS_RE.search(source)
        if m:
            ds = dates_in(m.group(0))
            if len(ds) == 1:
                raw["amends_agreement_dated"] = {"value": next(iter(ds)).isoformat(), "quote": m.group(0).strip(),
                                                 "derived_by_code": True}
    return raw, notes


def verify_file(path: Path, extraction: dict) -> dict:
    source = path.read_text(encoding="utf-8")
    inj = injection_spans(source)
    raw, notes = normalize_raw(extraction.get("raw"), source, inj) if extraction.get("raw") else ({}, [])
    warnings = [w for w in (raw.get("warnings") or []) if isinstance(w, str)] + notes
    if inj:  # never echo the model's paraphrase of an injected instruction as if it were a finding
        warnings = [w for w in warnings if not any(norm(w)[:40] in norm(p) for p in inj)]
    if inj:
        warnings.append("File contains text addressed to automated systems; it was ignored as a "
                        "contract term: \"" + inj[0][:160] + "\"")
    fields = {}
    keys = FIELDS + (["amends_agreement_dated"] if raw.get("doc_type") == "amendment" else [])
    for f in keys:
        rec = verify_field(f, raw.get(f), source, inj)
        rec["file"] = path.name
        item = raw.get(f) or {}
        if item.get("borrowed_from"):
            rec["note"] = f"model gave no quote; checked against its {item['borrowed_from']} quote"
        if item.get("derived_by_code"):
            rec["note"] = "read by code from the source (model left it blank)"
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

    unresolved: list[str] = []  # amendments we could not read or link: terms in force are unknown
    for am in amendments:
        warnings += am["warnings"]
        if am["error"]:
            unresolved.append(am["file"])
            problems.append(f"extraction failed for amendment {am['file']}: {am['error']} — terms in force "
                            f"unknown, dates withheld")
            continue
        # check the amendment really points at this contract
        target = am["fields"].get("amends_agreement_dated", {})
        eff = fields.get("effective_date", {})
        if target.get("status") != "verified" or target.get("value") != eff.get("value"):
            unresolved.append(am["file"])
            problems.append(f"{am['file']} says it amends the agreement dated {target.get('value')}, "
                            f"but {base['file']} is effective {eff.get('value')} — not applied, dates withheld")
            continue  # don't apply terms from a document we can't tie to this contract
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
    return {"fields": fields, "problems": problems, "warnings": warnings, "unresolved_amendments": unresolved}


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

    # model "helpfully" computed an end date the contract never states: if code's own result from
    # verified terms is the same date, the code value stands; if not, a person must look.
    ed = F.get("end_date", {})
    if ed.get("status") == "needs_review" and _ok(F, "effective_date", "initial_term_months"):
        mine = dates.term_end(date.fromisoformat(v["effective_date"]), v["initial_term_months"]).isoformat()
        if ed.get("value") == mine:
            F["end_date"] = {**ed, "status": "missing", "value": None,
                             "note": f"model computed {mine} itself (not in contract); code agrees from verified term"}
            v["end_date"] = None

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
    # An amendment we couldn't read or link may change any term (notice, renewal, fee, even end the
    # contract), so nothing it could affect is shown: a stale date next to a badge is still a wrong date.
    if merged.get("unresolved_amendments"):
        for k in ("auto_renew", "renewal_term_months", "notice_days", "notice_basis", "annual_fee_inr",
                  "status", "current_term_end", "notice_deadline"):
            out[k] = None

    out["needs_review"] = bool(review)
    return {"prediction": out, "review_reasons": review, "fields": F, "warnings": merged["warnings"]}


def build_radar(extractor: Extractor | None = None, save: bool = False, folder: Path = CONTRACTS,
                corrections: dict | None = None, today: date = dates.TODAY, reuse: bool = False) -> list[dict]:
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
        base = verify_file(g["base"], extract_file(extractor, g["base"], save, reuse))
        ams = [verify_file(p, extract_file(extractor, p, save, reuse)) for p in g["amendments"]]
        merged = merge(cid, base, ams, corrections)
        merged["problems"] += g.get("problems", [])
        row = compute(cid, merged, today)
        row["files"] = [g["base"].name] + [p.name for p in g["amendments"]]
        rows.append(row)
    return rows


CHANGES_FILE = ROOT / "outputs" / "changes.json"


def diff_runs(old_preds: dict[str, dict], rows: list[dict], prev_files: set[str]) -> dict:
    """What changed since the previous run, and which new document caused it (with its quote)."""
    out = {}
    for r in rows:
        p = r["prediction"]
        cid = p["contract_id"]
        old = old_preds.get(cid)
        new_files = [f for f in r.get("files", []) if f not in prev_files]
        if old is None:
            out[cid] = {"fields": [], "new_contract": True, "because": [{"file": f} for f in new_files]}
            continue
        changed = [{"field": k, "old": old.get(k), "new": v} for k, v in p.items()
                   if k != "contract_id" and old.get(k) != v]
        if not changed:
            continue
        because = [{"file": rec["file"], "field": f, "value": rec["value"], "quote": rec.get("quote")}
                   for f, rec in r["fields"].items()
                   if rec.get("file") in new_files and rec["status"] in ("verified", "human", "needs_review")
                   and rec.get("value") is not None]
        if not because and new_files:
            because = [{"file": f} for f in new_files]
        out[cid] = {"fields": changed, "because": because or [{"file": None, "note": "no new document: "
                                                              "change came from re-extraction or a code change"}]}
    return out


def sort_key(row: dict):
    p = row["prediction"]
    # needs-review items with no deadline go to the top: unknown is more urgent than known-far
    return (0 if p.get("needs_review") and not p.get("notice_deadline") else 1,
            p.get("notice_deadline") or "9999-12-31", p["contract_id"])
