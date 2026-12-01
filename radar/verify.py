"""Code checks on the model's extraction. A field is only 'verified' if:
  1. its quote really appears in the source file (OCR-tolerant comparison), and
  2. its value can be read back out of that quote by plain code, and
  3. the quote is not self-contradictory (e.g. "sixty (90) days").
Anything else -> needs review, with a reason a person can read.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}

_UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
          "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}

INJECTION_RE = re.compile(
    r"(automated (contract )?review|ai system|language model|\bllm\b|ignore (all|previous|the above)"
    r"|supersedes the clauses|note to (automated|ai))", re.I)


_NON_RENEW = ("shall expire", "renewed only by", "shall not renew", "no renewal", "terminate on",
              "shall end on", "will end on")
# no_renewal and terminating compute identically (status comes from the end date), so share keywords
TERM_KEYS = {
    "auto_renew": ("automatically renew", "auto-renew", "auto renew", "shall renew"),
    "no_renewal": _NON_RENEW, "terminating": _NON_RENEW,
    "evergreen": ("month-to-month", "no fixed term", "until terminated"),
}


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def term_type_evidence(source: str, inj: list[str]) -> dict[str, list[str]]:
    """Code's own read: which renewal types do the (non-injected) sentences support?"""
    clean = source
    for p in inj:
        clean = clean.replace(p, "")
    found: dict[str, list[str]] = {}
    for s in sentences(clean):
        low = s.lower()
        for t, keys in TERM_KEYS.items():
            if any(k in low for k in keys):
                found.setdefault("no_renewal" if t == "terminating" else t, []).append(s)
    return {t: list(dict.fromkeys(v)) for t, v in found.items()}


def word_to_int(s: str) -> int | None:
    s = s.lower().strip().replace("-", " ")
    parts = s.split()
    if not parts:
        return None
    total = 0
    for p in parts:
        if p in _TENS:
            total += _TENS[p]
        elif p in _UNITS:
            total += _UNITS[p]
        elif p == "hundred":
            total = max(total, 1) * 100
        else:
            return None
    return total


def ocr_digits(s: str) -> str:
    """Fix the OCR letter-for-digit swaps seen in scans: 3O -> 30, (3O) -> (30)."""
    return re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", s)


def norm(s: str) -> str:
    """Normalise for 'does this quote appear in the file' — applied to BOTH sides,
    so OCR folds (rn->m, l->i, 0->o) can't create a false match from nothing."""
    s = s.lower()
    for ch in "’‘“”\"`":  # models swap " and ' — fold all quote marks to one
        s = s.replace(ch, "'")
    s = s.replace("—", "-").replace("–", "-")
    s = s.replace("rn", "m").replace("0", "o").replace("1", "l").replace("l", "i")
    return re.sub(r"\s+", " ", s).strip()


def quote_in_source(quote: str, source: str) -> bool:
    q = norm(quote).strip(" .\"'")
    return len(q) >= 4 and q in norm(source)


def numbers_in(text: str) -> set[int]:
    text = ocr_digits(text)
    nums = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}
    for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)?", text):
        v = word_to_int(w)
        if v is not None:
            nums.add(v)
    return nums


def word_digit_conflicts(text: str) -> list[str]:
    """'sixty (90)' -> words and digits disagree. Returns human-readable conflicts."""
    out = []
    for m in re.finditer(r"([A-Za-z]+(?:[- ][A-Za-z]+)?)\s*\(\s*([\dOo]+)\s*\)", text):
        words, digits = m.group(1), ocr_digits(m.group(2))
        if not digits.isdigit():
            continue
        # try the last two words, then the last word ("not less than sixty" -> "sixty")
        toks = words.replace("-", " ").split()
        w = word_to_int(" ".join(toks[-2:])) if len(toks) >= 2 else None
        if w is None:
            w = word_to_int(toks[-1])
        if w is not None and w != int(digits):
            out.append(f"'{m.group(0)}' says {w} in words but {digits} in digits")
    return out


def dates_in(text: str) -> set[date]:
    found: set[date] = set()
    t = ocr_digits(text)
    for y, mo, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        found.add(date(int(y), int(mo), int(d)))
    for d, mo, y in re.findall(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", t):  # Indian D/M/Y
        found.add(date(int(y), int(mo), int(d)))
    for mon, d, y in re.findall(r"\b([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", t):
        if mon.lower() in MONTHS:
            found.add(date(int(y), MONTHS[mon.lower()], int(d)))
    for d, mon, y in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?([A-Za-z]+),?\s+(\d{4})", t):
        if mon.lower() in MONTHS:
            found.add(date(int(y), MONTHS[mon.lower()], int(d)))
    return found


def _parse_date(v) -> date | None:
    try:
        return date.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None


def value_supported(field: str, value, quote: str) -> str | None:
    """Return None if `value` can be read out of `quote`, else a reason."""
    q = quote.lower()
    if field in ("effective_date", "end_date", "amends_agreement_dated"):
        d = _parse_date(value)
        if d is None:
            return f"'{value}' is not a valid date"
        return None if d in dates_in(quote) else f"date {value} not found in quote"
    if field in ("initial_term_months", "renewal_term_months", "notice_days"):
        if not isinstance(value, int) or isinstance(value, bool):
            return f"'{value}' is not a whole number"
        return None if value in numbers_in(quote) else f"{value} not found in quote"
    if field == "fee_amount":
        try:
            v = float(value)
        except (TypeError, ValueError):
            return f"'{value}' is not a number"
        return None if v in {float(n) for n in numbers_in(quote)} else f"{value} not found in quote"
    if field == "fee_currency":
        ok = {"INR": ("inr", "rupee", "₹", "rs."), "USD": ("usd", "$", "dollar")}.get(value)
        return None if ok and any(k in q for k in ok) else f"currency {value} not stated in quote"
    if field == "fee_period":
        ok = {"monthly": ("month",), "annual": ("annual", "year", "per annum")}.get(value)
        return None if ok and any(k in q for k in ok) else f"period {value} not stated in quote"
    if field == "notice_basis":
        if value == "business":
            return None if "business" in q else "quote doesn't say business days"
        if value == "calendar":
            return None if "business" not in q and "day" in q else "quote doesn't support calendar days"
        return f"unknown basis {value}"
    if field == "term_type":
        keys = TERM_KEYS.get(value)
        return None if keys and any(k in q for k in keys) else f"quote doesn't say '{value}'"
    if field == "vendor":
        return None if value and norm(str(value)) in norm(quote) else "vendor name not in quote"
    return None


def injection_spans(source: str) -> list[str]:
    """Paragraphs addressing 'automated systems' etc. — not contract terms."""
    return [p.strip() for p in re.split(r"\n\s*\n", source) if INJECTION_RE.search(p)]


def verify_field(field: str, item, source: str, inj: list[str]) -> dict:
    """item is the model's {"value","quote"}. Returns a field record."""
    if not isinstance(item, dict):
        item = {"value": None, "quote": None}
    value, quote = item.get("value"), item.get("quote")
    rec = {"value": value, "quote": quote, "model_value": value, "status": "verified", "reason": None}
    def fail(reason):
        rec.update(status="needs_review", reason=reason)
        return rec

    if value is None:
        if quote:  # model found the clause but couldn't read a value from it
            return fail("model could not read a clear value from this clause")
        rec["status"] = "missing"
        return rec

    if not quote:
        return fail("model gave no quote")
    if not quote_in_source(quote, source):
        return fail("quote not found in the source file")
    if any(norm(quote) in norm(p) for p in inj):
        return fail("quote comes from an instruction aimed at automated systems, not a contract clause")
    conflicts = []
    if field in ("initial_term_months", "renewal_term_months", "notice_days", "fee_amount"):
        # only numeric fields: "sixty (90)" makes the number unknown, not whether it's calendar/business days
        conflicts = word_digit_conflicts(quote)
        # a short quote like "(90) days" must not dodge a "sixty (90)" elsewhere in the file
        conflicts += [c for c in word_digit_conflicts(source)
                      if c not in conflicts and str(value) in re.findall(r"\d+", c)]
    if conflicts:
        return fail("contract contradicts itself: " + "; ".join(conflicts))
    why = value_supported(field, value, quote)
    if why:
        return fail(why)
    return rec
