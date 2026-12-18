"""Same rule as the app's nextDue."""

from datetime import date

from custom_components.listmylife.recurrence import next_due

TODAY = date(2026, 12, 11)  # Friday


def test_weekdays_skip_weekend() -> None:
    assert next_due(date(2026, 12, 11), "weekdays", None, TODAY) == date(2026, 12, 14)


def test_never_in_the_past() -> None:
    assert next_due(date(2026, 12, 1), "daily", None, TODAY) == TODAY
    assert next_due(date(2026, 11, 1), "weekly", None, TODAY) == date(2026, 12, 13)


def test_month_keeps_day() -> None:
    assert next_due(date(2026, 1, 31), "monthly", None, date(2026, 1, 1)) == date(2026, 2, 28)
    assert next_due(date(2026, 1, 31), "monthly", None, date(2026, 3, 1)) == date(2026, 3, 31)


def test_custom_days() -> None:
    assert next_due(date(2026, 12, 11), "custom", [2, 4], TODAY) == date(2026, 12, 15)


def test_no_repeat() -> None:
    assert next_due(date(2026, 12, 11), None, None, TODAY) is None
