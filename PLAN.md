# PLAN — Renewal Radar

**Problem.** Saffron Stays has ~20 vendor contracts (text, OCR'd scans, odd templates, later amendments). Most auto-renew unless notice is sent in a vendor-specific window. Rhea needs one Monday page: what renews, the notice deadline, annual INR cost, the exact contract line behind every value, and "please check" instead of a guess when unsure.

**Approach (Python + FastAPI, server-rendered HTML, `./run.sh`).**
1. **Extract (LLM, behind an interface).** One call per file returns raw *terms*, never computed dates: start date, initial term, auto-renew, renewal term, notice period + calendar/business days, fee + frequency, and for amendments the contract they amend. Each field carries a verbatim `quote`. Providers: `gemini` (real run) and `replay` (cached JSON), so the app and tests run without a key.
2. **Verify (code).** Quote must appear in the source file (whitespace/OCR-normalised match); the value must be parseable from the quote; consistency rules (end > start, notice < term, fee > 0). Any failure → field is `needs_review` and never shown as fact.
3. **Merge amendments (code).** Link amendments to their parent; apply in date order, later wins; each field keeps the file it came from.
4. **Compute (code).** Term end, roll-forward through renewals to the current term, notice deadline (calendar vs business days), status and annualised fee, all per the data-pack README rules, today = 2026-12-01. Unit-tested.
5. **Radar page.** Sorted by deadline; overdue / ≤90 days highlighted; quote + file per value; needs-review rows show a form. Human corrections go to `corrections.json`, separate from model output, and the radar recomputes from them.
6. **Eval.** `eval.py` compares against `labels.csv` and prints per-field matches. Then `outputs/predictions.jsonl` + `predictions.meta.json` from a real run.

**Cutting:** auth, DB (JSON files), React, Docker, PDF/OCR handling (inputs are already text), fancy UI.

**Meera's approach**
1. *LLM computes the deadline* — **change.** Date arithmetic (business days, renewal roll-forward) is exactly where LLMs slip, and it can't be checked against a quote. LLM extracts terms; code computes dates.
2. *Two models agreeing = correct* — **change.** Models share failure modes (same misread OCR, same ignored amendment); agreement isn't proof. Verify against the source text + rules instead; a second model is at most an extra signal.
3. *500-token RAG chunks* — **drop.** Contracts are a few pages; the whole file fits in context. Chunking risks splitting a clause from its exceptions and adds infra for no gain.
4. *Amendments as separate contracts* — **change.** That's the exact bug that cost Rhea money: the amendment changes the original's terms. Merge them, latest prevails, with provenance.
5. *One JSON file per contract* — **keep**, for now. Readable, diffable, fine for 20 contracts; corrections in a separate file.
