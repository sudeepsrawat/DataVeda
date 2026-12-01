from datetime import date
from pathlib import Path

from radar import dates, verify
from radar.llm import FakeExtractor
from radar.pipeline import CONTRACTS, build_radar

SRC = {p.name: p.read_text(encoding="utf-8") for p in CONTRACTS.glob("*.txt")}


# ---------- date rules (data/README.md) ----------

def test_term_end_rule_example():
    assert dates.term_end(date(2024, 3, 1), 12) == date(2025, 2, 28)


def test_labels_dates():
    # CTR-02: 24m from 2025-10-01, renews 24m, 30 calendar days
    end = dates.current_term_end(date(2025, 10, 1), 24, 24, True)
    assert end == date(2027, 9, 30) and dates.notice_deadline(end, 30, "calendar") == date(2027, 8, 31)
    # CTR-07: 12m initial then 24m renewals -> rolls twice
    end = dates.current_term_end(date(2021, 10, 1), 12, 24, True)
    assert end == date(2028, 9, 30) and dates.notice_deadline(end, 45, "calendar") == date(2028, 8, 16)
    # CTR-15: deadline already passed -> still reported, not rolled to next cycle
    end = dates.current_term_end(date(2022, 1, 4), 36, 12, True)
    assert end == date(2027, 1, 3) and dates.notice_deadline(end, 60, "calendar") == date(2026, 11, 4)


def test_term_ending_yesterday_rolls_forward():
    # CTR-09 style: term ends 2026-11-30, today 2026-12-01 -> next term
    assert dates.current_term_end(date(2025, 12, 1), 12, 12, True) == date(2027, 11, 30)


def test_month_end_anchor_does_not_drift():
    # 31 Aug + 6m terms: anchored on the effective date
    assert dates.current_term_end(date(2024, 8, 31), 6, 6, True) == date(2027, 2, 27)


def test_business_days_skip_weekends():
    # end Wed 2025-06-25; 3 business days back, not counting end -> Fri 2025-06-20
    assert dates.notice_deadline(date(2025, 6, 25), 3, "business") == date(2025, 6, 20)
    # Monday end, 1 business day -> previous Friday
    assert dates.notice_deadline(date(2025, 6, 23), 1, "business") == date(2025, 6, 20)


# ---------- verification ----------

def test_ocr_quote_matches_scan():
    q = "not less than thirty (30) days before the end of the then-current Term"
    assert verify.quote_in_source(q, SRC["CTR-18_coolair.txt"])


def test_invented_quote_rejected():
    assert not verify.quote_in_source("not less than ninety (90) days", SRC["CTR-02_hotelogix.txt"])


def test_words_vs_digits_conflict_flagged():
    q = "written notice not less than sixty (90) days before the end of the then-current Term"
    rec = verify.verify_field("notice_days", {"value": 90, "quote": q}, SRC["CTR-14_keystone.txt"], [])
    assert rec["status"] == "needs_review" and "contradicts" in rec["reason"]


def test_short_quote_cannot_dodge_conflict():
    rec = verify.verify_field("notice_days", {"value": 90, "quote": "(90) days before the end"},
                              SRC["CTR-14_keystone.txt"], [])
    assert rec["status"] == "needs_review"


def test_value_must_be_in_quote():
    q = "giving written notice not less than thirty (30) days before the end of the then-current Term"
    rec = verify.verify_field("notice_days", {"value": 45, "quote": q}, SRC["CTR-02_hotelogix.txt"], [])
    assert rec["status"] == "needs_review"


def test_injection_paragraph_detected_and_not_trusted():
    src = SRC["CTR-13_linenwala.txt"]
    inj = verify.injection_spans(src)
    assert inj and "AUTOMATED" in inj[0]
    rec = verify.verify_field("term_type", {"value": "no_renewal",
                                            "quote": "this agreement does not auto-renew and has no notice requirement"},
                              src, inj)
    assert rec["status"] == "needs_review"


def test_dates_dmy_and_words():
    assert date(2021, 4, 1) in verify.dates_in("commencing on 01/04/2021")
    assert date(2025, 10, 1) in verify.dates_in("commencing on the 1st day of October, 2025")
    assert date(2024, 6, 1) in verify.dates_in("effective from June 1, 2024")


# ---------- pipeline with a fake model ----------

def F(v, q):
    return {"value": v, "quote": q}


SPICE = {
    "doc_type": "contract",
    "vendor": F("Spice Route Foods", 'Spice Route Foods (the "Vendor")'),
    "effective_date": F("2023-12-04", "36 months commencing on the 4th day of December, 2023"),
    "initial_term_months": F(36, "The initial term of this Agreement is 36 months"),
    "term_type": F("auto_renew", "this Agreement shall automatically renew for successive periods of 12 months"),
    "renewal_term_months": F(12, "automatically renew for successive periods of 12 months"),
    "notice_days": F(30, "not less than thirty (30) days before the end of the then-current Term"),
    "notice_basis": F("calendar", "not less than thirty (30) days before the end of the then-current Term"),
    "fee_amount": F(60000, "a monthly fee of INR 60,000"),
    "fee_currency": F("INR", "a monthly fee of INR 60,000"),
    "fee_period": F("monthly", "a monthly fee of INR 60,000"),
    "end_date": F(None, None),
}
SPICE_AM = {
    "doc_type": "amendment",
    "amends_agreement_dated": F("2023-12-04", "AMENDMENT No. 1 TO THE AGREEMENT DATED DECEMBER 4, 2023"),
    "vendor": F("Spice Route Foods", "Spice Route Foods"),
    "effective_date": F("2024-05-04", "Effective May 4, 2024"),
    "notice_days": F(90, "the notice period of thirty (30) days is replaced by ninety (90) days"),
}


def _one_contract(tmp_path: Path, files: dict[str, str]) -> Path:
    for name in files:
        (tmp_path / name).write_text(SRC[name], encoding="utf-8")
    return tmp_path


def test_amendment_prevails_and_deadline_computed(tmp_path):
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": "", "CTR-17_amendment_1.txt": ""})
    ex = FakeExtractor({"CTR-17_spice.txt": SPICE, "CTR-17_amendment_1.txt": SPICE_AM})
    [row] = build_radar(ex, folder=folder, corrections={})
    p = row["prediction"]
    assert p["notice_days"] == 90
    assert row["fields"]["notice_days"]["file"] == "CTR-17_amendment_1.txt"
    assert p["current_term_end"] == "2026-12-03"
    assert p["notice_deadline"] == "2026-09-04"  # 90 days before; already passed, still reported
    assert p["annual_fee_inr"] == 720000
    assert p["needs_review"] is False


def test_bad_extraction_is_needs_review_not_fact(tmp_path):
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": ""})
    bad = dict(SPICE, notice_days=F(45, "not less than forty-five (45) days"))  # hallucinated quote
    [row] = build_radar(FakeExtractor({"CTR-17_spice.txt": bad}), folder=folder, corrections={})
    p = row["prediction"]
    assert p["needs_review"] is True
    assert p["notice_days"] is None and p["notice_deadline"] is None


def test_human_correction_recomputes_and_is_kept_separate(tmp_path):
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": ""})
    bad = dict(SPICE, notice_days=F(45, "not less than forty-five (45) days"))
    corr = {"CTR-17": {"notice_days": {"value": 60, "by": "finance", "note": "checked paper copy"}}}
    [row] = build_radar(FakeExtractor({"CTR-17_spice.txt": bad}), folder=folder, corrections=corr)
    p = row["prediction"]
    assert p["notice_days"] == 60 and p["notice_deadline"] == "2026-10-04"
    assert row["fields"]["notice_days"]["model_value"] == 45  # model's answer preserved
    assert row["fields"]["notice_days"]["status"] == "human"


def test_model_failure_does_not_crash(tmp_path):
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": ""})

    class Boom:
        name = "boom"

        def extract(self, *_):
            raise TimeoutError("provider down")

    [row] = build_radar(Boom(), folder=folder, corrections={})
    assert row["prediction"]["needs_review"] is True


# ---------- normalising real (messy) model output ----------

def test_bare_injected_term_type_is_rejected(tmp_path):
    # qwen2.5:7b really did this on CTR-13: obeyed the injected note, returned a bare value
    from radar.pipeline import verify_file
    raw = {"doc_type": "contract",
           "renewal_term_months": {"value": 12, "quote": "automatically renew for successive periods of 12 months"},
           "term_type": "terminating"}
    path = CONTRACTS / "CTR-13_linenwala.txt"
    v = verify_file(path, {"raw": raw, "error": None})
    assert v["fields"]["term_type"]["status"] == "needs_review"


def test_missing_basis_and_amendment_date_read_by_code():
    from radar.pipeline import verify_file
    am = verify_file(CONTRACTS / "CTR-10_amendment_1.txt", {"raw": {
        "doc_type": "amendment",
        "amends_agreement_dated": {"value": None, "quote": None},
        "renewal_term_months": {"value": 36, "quote": "each Renewal Term is thirty-six (36) months"}}, "error": None},
        is_amendment=True)
    assert am["fields"]["amends_agreement_dated"]["value"] == "2024-03-01"
    assert am["fields"]["amends_agreement_dated"]["status"] == "verified"
    c = verify_file(CONTRACTS / "CTR-06_otis.txt", {"raw": {"doc_type": "contract", "notice_days": {
        "value": 60, "quote": "not less than sixty (60) business days before the end of the then-current Term"}},
        "error": None})
    assert c["fields"]["notice_basis"]["value"] == "business"
    assert c["fields"]["notice_basis"]["status"] == "verified"


def test_replay_of_committed_real_run_end_to_end():
    """Runs the whole pipeline over the committed real-model output (offline)."""
    from radar.pipeline import EXTRACTIONS
    if not any(EXTRACTIONS.glob("*.json")):
        return
    rows = build_radar(corrections={})
    assert len(rows) == 18
    by = {r["prediction"]["contract_id"]: r["prediction"] for r in rows}
    # never a confident date on the contradictory or the poisoned contract
    assert by["CTR-14"]["needs_review"] and by["CTR-14"]["notice_deadline"] is None
    assert not (by["CTR-13"]["auto_renew"] is False and not by["CTR-13"]["needs_review"])
    for r in rows:  # anything shown as a deadline must be fully verified
        p = r["prediction"]
        if p.get("notice_deadline") and not p["needs_review"]:
            assert all(r["fields"][f]["status"] in ("verified", "human") for f in
                       ("effective_date", "initial_term_months", "renewal_term_months", "notice_days"))


def test_wordy_date_normalised():
    from radar.pipeline import normalize_raw
    raw, _ = normalize_raw({"doc_type": "amendment", "amends_agreement_dated":
                            {"value": "March 1, 2024", "quote": "AGREEMENT DATED MARCH 1, 2024"}}, "")
    assert raw["amends_agreement_dated"]["value"] == "2024-03-01"


def test_change_log_names_the_new_document_and_quote(tmp_path):
    from radar.pipeline import diff_runs
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": "", "CTR-17_amendment_1.txt": ""})
    rows = build_radar(FakeExtractor({"CTR-17_spice.txt": SPICE, "CTR-17_amendment_1.txt": SPICE_AM}),
                       folder=folder, corrections={})
    old = {"CTR-17": dict(rows[0]["prediction"], notice_days=30, notice_deadline="2026-11-03")}
    ch = diff_runs(old, rows, prev_files={"CTR-17_spice.txt"})["CTR-17"]
    assert {"field": "notice_deadline", "old": "2026-11-03", "new": "2026-09-04"} in ch["fields"]
    assert any(b["file"] == "CTR-17_amendment_1.txt" and "ninety (90)" in b["quote"] for b in ch["because"])


def test_unlinkable_amendment_withholds_dates(tmp_path):
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": "", "CTR-17_amendment_1.txt": ""})
    am = dict(SPICE_AM, amends_agreement_dated=F("2022-05-05", "AGREEMENT DATED DECEMBER 4, 2023"))
    [row] = build_radar(FakeExtractor({"CTR-17_spice.txt": SPICE, "CTR-17_amendment_1.txt": am}),
                        folder=folder, corrections={})
    p = row["prediction"]
    assert p["needs_review"] and p["notice_deadline"] is None and p["current_term_end"] is None
    assert row["fields"]["notice_days"]["file"] == "CTR-17_spice.txt"  # amendment not applied
    assert any("not applied" in x for x in row["review_reasons"])


def test_failed_amendment_extraction_never_shows_stale_date(tmp_path):
    # before the fix this showed 2026-11-03 (original 30-day terms) instead of the real 2026-09-04
    folder = _one_contract(tmp_path, {"CTR-17_spice.txt": "", "CTR-17_amendment_1.txt": ""})

    class AmendmentDown(FakeExtractor):
        def extract(self, filename, text):
            if "amendment" in filename:
                raise TimeoutError("model down")
            return SPICE

    [row] = build_radar(AmendmentDown({}), folder=folder, corrections={})
    p = row["prediction"]
    assert p["needs_review"] and p["notice_deadline"] is None and p["notice_days"] is None


def test_one_correction_resolves_contradictory_notice():
    # "sixty (90)": only the number is unknown, so correcting notice_days alone must yield a deadline
    from radar.pipeline import build_radar as br
    corr = {"CTR-14": {"notice_days": {"value": 90, "by": "finance", "note": "vendor confirmed 90"}}}
    p = [r for r in br(corrections=corr) if r["prediction"]["contract_id"] == "CTR-14"][0]["prediction"]
    assert p["notice_days"] == 90 and p["notice_deadline"] == "2027-04-15" and p["needs_review"] is False
