# Data pack: Saffron Stays vendor contracts

Saffron Stays (6 boutique hotels) has these vendor contracts and amendments in a shared folder. They came from different
vendors and templates, and some are scans. Treat **today as Tuesday, 1 December 2026**.

- `contracts/`: one text file per contract, plus amendments (`..._amendment_N.txt`). An amendment changes the contract it
  names; where they conflict, the amendment prevails, and a later amendment prevails over an earlier one.
- `labels.csv`: the correct answers for 4 contracts, worked out by Saffron's finance team. Use them to check your system.

## Definitions (finance's rules)

- **Term end**: a term of N months starting on date D ends on the day before D + N months (1 Mar 2024 + 12 months → 28 Feb 2025).
  An auto-renewing contract rolls forward by its renewal term until the current term ends on or after today.
- **Notice deadline**: the last day notice can be given to stop the next renewal. N days' notice → term end minus N calendar days.
  N **business** days' notice → count back N weekdays (Mon–Fri) from the term end, not counting the term end itself.
  Ignore public holidays.
- **status**: `active`, `expired` (not renewing and already ended), `evergreen` (no fixed term; ends only on notice) or
  `terminating` (ends on an agreed date with no renewal).
- **annual_fee_inr**: yearly cost in rupees before tax. Monthly fees × 12. **1 USD = ₹84.**
- Dates written like 01/03/2025 are day/month/year (Indian convention).
- **needs_review**: true when the contract itself is ambiguous or contradictory, so a person must decide. Don't guess.
- **Contracts that do not renew** (`expired` or `terminating`): auto_renew = false; renewal_term_months, notice_days,
  notice_basis and notice_deadline are null; current_term_end is the last day the contract runs.
- **Evergreen** contracts: auto_renew = true, renewal_term_months = null, current_term_end = null, notice_deadline = null;
  notice_days is the notice needed to end it.
- **Deadlines already passed**: still report the deadline for the current term, even if it is in the past. Don't roll
  forward to the next cycle; finance wants to see what was missed.

## outputs/predictions.jsonl (you produce this)

One line per contract, same fields as labels.csv. Dates as YYYY-MM-DD, `null` when not applicable or unknown:

```json
{"contract_id": "CTR-99", "vendor": "Example Vendor Ltd", "effective_date": "2023-07-15", "auto_renew": true, "renewal_term_months": 12,
 "notice_days": 30, "notice_basis": "calendar", "annual_fee_inr": 300000, "status": "active",
 "current_term_end": "2027-07-14", "notice_deadline": "2027-06-14", "needs_review": false}
```

We hold the correct answers for every contract and score this file, including on contracts that are not in labels.csv.
