"""Run the pipeline over data/contracts/ and write outputs/predictions.jsonl, predictions.meta.json, changes.json.

  python run_pipeline.py --provider ollama              # real local model; saves outputs/extractions/*.json
  python run_pipeline.py --provider ollama --new-only   # only documents without a saved extraction
  python run_pipeline.py --provider gemini              # hosted model (GEMINI_API_KEY in .env)
  python run_pipeline.py --provider replay              # recompute from saved extractions (no model, no key)
"""
import argparse
import json
import os
from datetime import datetime, timezone

from radar import pipeline
from radar.llm import get_extractor


def load_dotenv(path=".env"):
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def main():
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default=os.environ.get("LLM_PROVIDER", "replay"))
    ap.add_argument("--with-corrections", action="store_true",
                    help="apply data/corrections.json (default: pipeline alone, so the scored file is the model+code)")
    ap.add_argument("--new-only", action="store_true",
                    help="send only documents without a saved extraction to the model; reuse the rest")
    a = ap.parse_args()

    out = pipeline.ROOT / "outputs"
    out.mkdir(exist_ok=True)
    # snapshot the previous run so we can say what changed and why
    old_preds = {}
    if (out / "predictions.jsonl").exists():
        for line in open(out / "predictions.jsonl", encoding="utf-8"):
            if line.strip():
                p = json.loads(line)
                old_preds[p["contract_id"]] = p
    prev_meta = {}
    if (out / "predictions.meta.json").exists():
        prev_meta = json.loads((out / "predictions.meta.json").read_text(encoding="utf-8"))
    prev_files = set(prev_meta.get("files") or
                     [p.stem + ".txt" for p in pipeline.EXTRACTIONS.glob("*.json")])

    ex = get_extractor(a.provider, pipeline.EXTRACTIONS)
    rows = pipeline.build_radar(ex, save=(a.provider != "replay"), reuse=a.new_only,
                                corrections=None if a.with_corrections else {})
    changes = pipeline.diff_runs(old_preds, rows, prev_files)
    if changes or not pipeline.CHANGES_FILE.exists():
        pipeline.CHANGES_FILE.write_text(json.dumps({
            "compared_to_run_at": prev_meta.get("predictions_written_at") or prev_meta.get("run_at"),
            "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "changes": changes}, indent=2), encoding="utf-8", newline="\n")
    for cid, c in changes.items():
        print(f"CHANGED {cid}: " + ", ".join(f"{x['field']} {x['old']} -> {x['new']}" for x in c["fields"]))
        for b in c["because"]:
            print(f"         because {b.get('file')}: {b.get('field', '')} {b.get('quote') or b.get('note') or ''}")
    with open(out / "predictions.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for r in sorted(rows, key=lambda r: r["prediction"]["contract_id"]):
            f.write(json.dumps(r["prediction"]) + "\n")
    # describe the model run that actually produced the extractions (a replay doesn't re-run the model)
    extractions = [json.loads(p.read_text(encoding="utf-8")) for p in pipeline.EXTRACTIONS.glob("*.json")]
    meta = {"model": ",".join(sorted({x["model"] for x in extractions})) or "none",
            "model_run_at": max((x["extracted_at"] for x in extractions), default=None),
            "first_extraction_at": min((x["extracted_at"] for x in extractions), default=None),
            "predictions_written_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "provider": a.provider,
            "today_rule": pipeline.dates.TODAY.isoformat(),
            "human_corrections_applied": a.with_corrections,
            "contracts": len(rows), "needs_review": sum(r["prediction"]["needs_review"] for r in rows),
            "files": sorted(f for r in rows for f in r.get("files", []))}
    (out / "predictions.meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8", newline="\n")
    for r in sorted(rows, key=pipeline.sort_key):
        p = r["prediction"]
        flag = "REVIEW" if p["needs_review"] else "ok    "
        print(f"{flag} {p['contract_id']:7} {str(p.get('notice_deadline')):11} {p.get('vendor')}")
        for why in r["review_reasons"]:
            print(f"         - {why}")
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
