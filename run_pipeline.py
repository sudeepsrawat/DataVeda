"""Run extraction over every contract and write outputs/predictions.jsonl + predictions.meta.json.

  python run_pipeline.py --provider gemini   # real model, saves outputs/extractions/*.json
  python run_pipeline.py --provider replay   # recompute from saved extractions (no key needed)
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
    ap.add_argument("--no-corrections", action="store_true",
                    help="score the pipeline alone, without human corrections")
    a = ap.parse_args()

    ex = get_extractor(a.provider, pipeline.EXTRACTIONS)
    rows = pipeline.build_radar(ex, save=(a.provider != "replay"),
                                corrections={} if a.no_corrections else None)
    out = pipeline.ROOT / "outputs"
    out.mkdir(exist_ok=True)
    with open(out / "predictions.jsonl", "w", encoding="utf-8") as f:
        for r in sorted(rows, key=lambda r: r["prediction"]["contract_id"]):
            f.write(json.dumps(r["prediction"]) + "\n")
    model = ex.name
    if a.provider == "replay":  # report the model that actually produced the extractions
        metas = [json.loads(p.read_text(encoding="utf-8")) for p in pipeline.EXTRACTIONS.glob("*.json")]
        model = sorted({m["model"] for m in metas}) or ["none"]
        model = ",".join(model)
    meta = {"model": model, "provider": a.provider,
            "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "today_rule": pipeline.dates.TODAY.isoformat(),
            "human_corrections_applied": not a.no_corrections,
            "contracts": len(rows), "needs_review": sum(r["prediction"]["needs_review"] for r in rows)}
    (out / "predictions.meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    for r in sorted(rows, key=pipeline.sort_key):
        p = r["prediction"]
        flag = "REVIEW" if p["needs_review"] else "ok    "
        print(f"{flag} {p['contract_id']:7} {str(p.get('notice_deadline')):11} {p.get('vendor')}")
        for why in r["review_reasons"]:
            print(f"         - {why}")
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
