"""Next date of a repeating to-do, the same rule as the app (mobile/src/core/todos/due.ts)."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

REPEATS = ("daily", "weekly", "weekdays", "monthly", "yearly", "custom")


def _step_month_year(day: date, due: date, months: int) -> date:
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(due.day, last))


def _step(day: date, due: date, repeat: str, repeat_days: list[int] | None) -> date:
    if repeat == "daily":
        return day + timedelta(days=1)
    if repeat == "weekly":
        return day + timedelta(days=7)
    if repeat == "weekdays":
        nxt = day + timedelta(days=1)
        while nxt.isoweekday() > 5:
            nxt += timedelta(days=1)
        return nxt
    if repeat == "custom":
        days = repeat_days or [1]
        nxt = day + timedelta(days=1)
        for _ in range(8):
            if nxt.isoweekday() in days:
                break
            nxt += timedelta(days=1)
        return nxt
    return _step_month_year(day, due, 1 if repeat == "monthly" else 12)


def next_due(
    due: date, repeat: str | None, repeat_days: list[int] | None, today: date
) -> date | None:
    """Next date after `due`, at least today; None if the to-do does not repeat."""
    if repeat not in REPEATS:
        return None
    nxt = _step(due, due, repeat, repeat_days)
    for _ in range(400):
        if nxt >= today:
            break
        nxt = _step(nxt, due, repeat, repeat_days)
    return nxt
