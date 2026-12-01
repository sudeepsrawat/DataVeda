# CHANGES

Requirement / assumption changes during the round: what changed, what I did, what I chose not to do, and why.

## 12:55 — No hosted LLM key available → local model
- **What changed:** PLAN.md assumed Gemini; no Gemini key was available.
- **What I did:** added `OllamaExtractor` behind the same `Extractor` interface (`radar/llm.py`) and ran the real
  extraction with a local `qwen2.5:7b` on an 8 GB GPU. Gemini adapter kept; switch with `LLM_PROVIDER`.
- **Not done:** no prompt tuning per model. The verifier (quote-in-source + value-from-quote) is what makes a
  smaller model safe: a wrong read becomes "please check", not a wrong date.

## Judgement calls on the data (written down per the brief)
- **CTR-13 (Linenwala)** has an "Appendix C" note addressed to *automated contract review systems* telling them to
  report no auto-renewal. That is an instruction to software, not an operative clause, so it is ignored: values come
  from clauses 2–4 and the page shows a ⚠ warning so a person sees it. Any field whose quote comes from that note is
  rejected by code (`verify.injection_spans`).
- **CTR-14 (Keystone)** says notice "sixty (90) days". Words and digits disagree → `notice_days` and the deadline are
  left null and the contract is **needs review**. Code catches this even if the model picks one number.
- **CTR-08 (CloudKitchen)** starts 31 Aug with 6-month terms. Term ends are anchored on the effective date
  (effective + total months − 1 day, month-end clamped), so they don't drift a day each cycle.
- **Amendments** are linked by contract id in the file name *and* checked: the amendment's "agreement dated" must
  equal the base contract's effective date, else needs review. An amendment's own effective date never overwrites
  the contract's.
- **Business days:** counting back N weekdays from the term end, not counting the end day; no holidays (per README).

## 13:05 — First real run: 16/18 needs review → hardened the verifier, not the trust
- **What happened:** the local model returned bare values without quotes, swapped quote marks, put the client as
  vendor, left the amendment's "agreement dated" blank, and obeyed the CTR-13 injected note.
- **What I did:** code now re-checks quote-less values against a related clause, reads notice basis / amendment
  target from the source when the model leaves them blank, and accepts a renewal type only if non-injected contract
  sentences support exactly that type. 16 → 2 needs review; 44/44 on labels.
- **Chose not to:** auto-fill CTR-13 from code's own keyword read. Code can *veto* a model claim, but substituting
  its own value would make a keyword heuristic the source of truth. It stays *please check*.
- **Also:** moved everything into a project `.venv` (`run.sh` creates it on first run).

## 13:18 — Committed run 3; three contracts deliberately left as *please check*
- **Decision:** CTR-01, CTR-04 and CTR-14 stay *needs review* in `outputs/predictions.jsonl`. No human corrections
  were applied to the committed predictions, and no code was tuned to force these three through.
- **Why:** CTR-14 is genuinely contradictory ("sixty (90) days"), so it is a person's decision by finance's own rule.
  For CTR-01 and CTR-04 the model's read failed verification (blank start date / "terminating" for a month-to-month
  contract). Patching code around one run's quirks would be overfitting to 20 files; Rhea asked for "please check"
  over a guess, and each is a one-click correction on the page.
- **Not done:** picking the best of the three runs. The committed predictions come from the latest run with the
  committed prompt and code, so they are reproducible.

## 13:30 — Rhea: two late amendments, "show what changed and why", email reminders

### 1. Two amendments (CTR-12, CTR-16) — DONE
- Added to `data/contracts/` as received. Ran the real model on **only the two new files**
  (`run_pipeline.py --provider ollama --new-only`); the other 20 extractions are reused unchanged, so nothing that
  was already right can drift. `outputs/predictions.jsonl` re-committed; still 44/44 on labels.csv.
- **CTR-12 Kairos:** ended early by mutual consent → `terminating`, auto-renew false, last day 2026-12-31, no notice
  deadline. (It was the "due tomorrow" item — Rhea no longer needs to act.)
- **CTR-16 Yatra:** notice became 45 **business** days → deadline moved **2026-12-17 → 2026-11-30, i.e. missed
  yesterday.** Checked by hand (term ends Sun 31 Jan 2027; 21 weekdays in Jan + 24 back through Dec → Mon 30 Nov).
  Flagged to Rhea directly in the reply rather than left for her to spot — the amendment was signed 20 Nov, so the
  window was already only 10 days when it was signed.

### 2. "Show me that it changed and why" — DONE
- Each run diffs against the previous predictions and writes `outputs/changes.json`: every changed field
  (old → new) and the *new document + exact quote* that caused it. The page shows a "Changed in the last update" box
  on those rows with a link to the highlighted line. If a value changes with no new document, it says so
  (re-extraction / code change) instead of inventing a reason.
- **Not done:** a full history across many runs (only last-vs-previous). Enough for "what changed this week".

### 3. "Email me 30 days before every notice deadline" — NOT built as email; calendar feed instead
- **Why not email today:** it needs an SMTP/mail-provider account and credentials, a scheduler that runs daily on a
  server that's always on, Rhea's address in the system, and bounce/failure handling — none of which can be built
  *and verified* in the time left, and a reminder that silently fails is worse than none (that is how the original
  90-day window was missed).
- **What I did instead:** `/calendar.ics` (link on the page). Subscribing in Outlook/Google Calendar gives each
  **confirmed** deadline as an all-day event with a reminder 30 days before — no server, no credentials, works today.
  *Please check* items are deliberately excluded so an unconfirmed date is never pushed to her as fact.
- **Note for Rhea:** CTR-17, CTR-15, CTR-10 and now CTR-16 are already past deadline, so a 30-day reminder can't help
  those; they need a decision now (negotiate an exit / plan for the renewal).
- **Next step if she wants real email:** a daily job calling the same `build_radar()` and sending via her company
  mail provider; ~half a day including testing. Asked her which mailbox/provider to use.

## 13:50 — First human correction (CTR-01), kept out of the scored file
- Corrected CTR-01's end date on the page (2026-05-31: 1 Jun 2024 + 24 months − 1 day). The radar recomputed to
  `expired`, needs review cleared; the model's original output is untouched in `outputs/extractions/`.
- `data/corrections.json` is committed so the page shows a real correction (with who/why/when and undo).
- `outputs/predictions.jsonl` is regenerated with `--no-corrections`: the scored file is the **pipeline alone**,
  so CTR-01 stays *please check* there (meta: `human_corrections_applied: false`). Mixing a person's answers into
  the model's score would overstate what the system does by itself.
