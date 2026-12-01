"""Compare outputs/predictions.jsonl with data/labels.csv and print per-field matches.

  python eval.py [predictions.jsonl] [labels.csv]
"""
import csv
import json
import sys

FIELDS = ["vendor", "effective_date", "auto_renew", "renewal_term_months", "notice_days", "notice_basis",
          "annual_fee_inr", "status", "current_term_end", "notice_deadline", "needs_review"]


def norm(field, v):
    if v is None or v == "" or v == "null":
        return None
    if field in ("auto_renew", "needs_review"):
        return str(v).lower() == "true"
    if field in ("renewal_term_months", "notice_days", "annual_fee_inr"):
        return int(float(v))
    return str(v).strip()


def main(pred_path="outputs/predictions.jsonl", label_path="data/labels.csv"):
    preds = {}
    for line in open(pred_path, encoding="utf-8"):
        if line.strip():
            p = json.loads(line)
            preds[p["contract_id"]] = p
    labels = list(csv.DictReader(open(label_path, encoding="utf-8")))

    per_field = {f: 0 for f in FIELDS}
    total = 0
    for lab in labels:
        cid = lab["contract_id"]
        p = preds.get(cid, {})
        print(f"\n{cid}  {lab['vendor']}")
        for f in FIELDS:
            want, got = norm(f, lab[f]), norm(f, p.get(f))
            ok = want == got
            per_field[f] += ok
            total += ok
            print(f"  {'OK  ' if ok else 'MISS'} {f:20} want={want!s:14} got={got}")
    n = len(labels)
    print("\nPer field:")
    for f in FIELDS:
        print(f"  {f:20} {per_field[f]}/{n}")
    print(f"\nOverall: {total}/{n * len(FIELDS)} field matches "
          f"({100 * total / (n * len(FIELDS)):.0f}%) on {n} labelled contracts")


if __name__ == "__main__":
    main(*sys.argv[1:])
