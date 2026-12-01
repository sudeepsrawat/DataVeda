"""Finance's date rules (data/README.md), implemented in code — never by the LLM."""
from __future__ import annotations

import calendar
from datetime import date, timedelta

TODAY = date(2026, 12, 1)


def add_months(d: date, months: int) -> date:
    """Calendar month add, clamping to month end (31 Aug + 6m -> 28/29 Feb)."""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def term_end(start: date, months: int) -> date:
    """A term of N months starting on D ends the day before D + N months."""
    return add_months(start, months) - timedelta(days=1)


def current_term_end(effective: date, initial_months: int, renewal_months: int | None,
                     auto_renew: bool, today: date = TODAY) -> date:
    """End of the current term. Auto-renewing contracts roll forward by the renewal
    term until the term ends on or after today. Ends are anchored on the effective
    date (effective + total months - 1 day) so month-end clamping never drifts."""
    total = initial_months
    end = term_end(effective, total)
    if not auto_renew or not renewal_months:
        return end
    while end < today:
        total += renewal_months
        end = term_end(effective, total)
    return end


def notice_deadline(end: date, notice_days: int, basis: str) -> date:
    """Last day to give notice. Calendar: end - N days. Business: count back N
    weekdays (Mon-Fri) from end, not counting the end itself. No holidays."""
    if basis == "calendar":
        return end - timedelta(days=notice_days)
    if basis == "business":
        d, left = end, notice_days
        while left > 0:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                left -= 1
        return d
    raise ValueError(f"unknown notice basis: {basis!r}")
