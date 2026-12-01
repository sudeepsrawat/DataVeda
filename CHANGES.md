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
