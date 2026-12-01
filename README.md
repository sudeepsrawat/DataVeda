# Renewal Radar — Saffron Stays

One page that answers Rhea's Monday question: **which contracts renew, by when must we send notice, what each costs a
year — and the exact contract line behind every value.** Anything the system can't prove shows **PLEASE CHECK**,
never a guessed date.

## Run it

```sh
./run.sh            # creates .venv on first run, installs requirements, serves http://127.0.0.1:8000
```
Everything runs inside `.venv`. Commands below assume it is active:
`source .venv/bin/activate` (Mac/Linux) or `.venv\Scripts\activate` (Windows).

No API key is needed: the page reads the extractions saved by the last real model run (`outputs/extractions/`).

**Tests (offline, one command):** `python -m pytest`

**Score against labels.csv:** `python eval.py` (prints per-field matches for the 4 labelled contracts)

**Re-run the real model:**
```sh
cp .env.example .env
# local:  install Ollama, `ollama pull qwen2.5:7b`, then
python run_pipeline.py --provider ollama
# hosted: put GEMINI_API_KEY in .env, then
python run_pipeline.py --provider gemini
# recompute outputs from saved extractions (no model):
python run_pipeline.py --provider replay
```
Writes `outputs/extractions/<file>.json` (raw model output per file), `outputs/predictions.jsonl` and
`outputs/predictions.meta.json`.

## Architecture

```
contracts/*.txt ──► LLM extract ──► code verify ──► merge amendments ──► human corrections ──► code compute ──► page / predictions
                   (terms+quotes)   (quote in src,   (latest prevails,    (data/corrections.json, (dates.py: term end,
                    radar/llm.py     value in quote,  provenance kept)     model value kept)       roll-forward, deadline)
                                     contradictions,
                                     injection)
```

- **The model only reads.** `radar/llm.py` defines one `Extractor` interface (`ollama`, `gemini`, `replay`, `fake`).
  It returns each term as `{value, quote}` — never a computed date.
- **Code checks the model.** `radar/verify.py`: the quote must appear in the file (OCR-tolerant: `3O`≈`30`,
  `rn`≈`m`); the value must be readable from the quote by plain code; "sixty (90)"-style word/digit conflicts and
  text addressed to "automated systems" are rejected. Failing fields → *needs review*, and nothing computed from
  them is shown.
- **Code computes dates.** `radar/dates.py` implements finance's rules from `data/README.md` (term end, roll-forward
  to today = 2026-12-01, calendar vs business-day notice).
- **A person decides the rest.** The page's form writes `data/corrections.json`; the radar recomputes immediately.
  The model's original value stays visible next to the correction, with who and why; corrections can be undone.
- Storage is one JSON per extracted file plus one corrections file — enough for 20 contracts.

## Honest status

_(filled in after the real run — see below)_

## Recording

_(link added after the hard stop)_
