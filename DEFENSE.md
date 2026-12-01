# DEFENSE

Answers to the three questions about commit `8c1d891`. *Drafted with Claude Code from my walkthrough of the code and
reviewed by me; each behaviour below was checked by running it, not just by reading the code.*

## 1. CTR-15: from terms to term end and deadline

CTR-15's initial term is **36 months** from 2022-01-04, then 12-month renewals, with 60 calendar days' notice.
`compute()` takes the auto-renew branch only once effective date, initial term and renewal term are all verified. It
then calls `current_term_end()`, which counts months from the effective date and keeps adding renewal terms until
the term ends on or after today. 36 months ends 2025-01-03 (past), 48 months ends 2026-01-03 (past), and 60 months
ends **2027-01-03**. Each end is "effective date + total months − 1 day", counted from the effective date rather than
term to term, so a 31st or month-end start date never drifts. `notice_deadline(2027-01-03, 60, "calendar")` is
2027-01-03 minus 60 days = **2026-11-04**, which matches labels.csv.

That date is before today, and I think showing it is right. Finance's rule says to report the current term's deadline
even if it has passed. More importantly, it is exactly Rhea's problem: the contract will renew on 4 Jan 2027, and the
window to stop it closed 27 days ago. Rolling on to next year's deadline (2027-11-04) would hide the miss and make an
already-committed renewal look safe. The page shows it as **OVERDUE 27 days**, so she can decide whether to
negotiate an exit.

With business days, nothing in `compute()` changes. `notice_basis` would be `"business"`, and `notice_deadline()`
takes its other branch: it steps back from the term end one day at a time, does not count the end day, and counts
only Mon–Fri until 60 have been counted (no holidays, per finance's rule). For CTR-15 that lands about 12 weeks
before the term end instead of 60 days. The basis itself comes from the contract text: the verifier rejects
"calendar" if the quoted clause says "business".

## 2. A fee quote that doesn't match the source

`verify_field()` first checks that the quote really appears in the file (OCR-tolerant). If it doesn't, `fee_amount`
becomes `needs_review` with the reason "quote not found in the source file". In `compute()`,
`_ok(F, "fee_amount", "fee_currency", "fee_period")` is false, so **`annual_fee_inr` stays blank**, "annual fee could
not be confirmed" is added, and `needs_review` is true. Outputs that don't depend on the fee are still computed.
The notice deadline still shows because it is built only from verified dates and notice terms. Rhea sees a PLEASE
CHECK badge, "please check" in the fee column, and the proof section opened with ✗ and the reason next to a
correction form.

A correction from that form (`POST /correct/{cid}`) is type-checked and written to **`data/corrections.json`** as
`{contract: {field: {value, by, note, at}}}`. `merge()` applies corrections **last**, after amendments. It replaces
the value and sets `status: "human"` with `corrected_by` and `corrected_at`. `_ok()` accepts `human`, so the fee is
computed and the row recomputes on the next page load. You can always tell the two apart: the model's raw output
in `outputs/extractions/` is never modified; the field keeps `model_value`; and the page shows ✎ "set by a person",
"model said: …", who and why, plus an undo button. At 8c1d891 `run_pipeline.py` applied corrections by default;
I've since made the scored `predictions.jsonl` pipeline-only unless `--with-corrections` is passed, and the meta
records which.

## 3. When the amendment check fails, or its extraction fails

At 8c1d891 the behaviour was **not what I want**, which I found while answering this. If `amends_agreement_dated`
didn't match the base contract's effective date, `merge()` recorded a problem, but it **still applied the
amendment's values** and computed a deadline from them. Rhea would see a date *and* a PLEASE CHECK badge. If the
amendment's extraction failed, `merge()` skipped it (`continue`), so the deadline was computed from the **original**
terms. In a test with CTR-17 that showed 2026-11-03 instead of the real 2026-09-04: a stale date that was flagged,
but still displayed and still written to predictions.jsonl. A date next to a badge is still a date someone might act
on, and Rhea said a wrong date is worse than none.

**Fixed in `13cafd5`.** If any amendment can't be read or can't be tied to its contract, it is not applied, and
every output an amendment could change is left blank: renewal, notice, fee, status, term end and deadline. Vendor
and effective date are kept, and the reason is shown ("… not applied, dates withheld"). Two regression tests cover
both cases. A person resolves it by fixing or re-reading the amendment, then re-running. I kept file-name grouping
plus the date cross-check deliberately: the file name alone could misfile an amendment, and the model's claim alone
could be wrong, so both must agree.
