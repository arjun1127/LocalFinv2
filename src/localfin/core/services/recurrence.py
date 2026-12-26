"""Pure date calculations for recurring financial schedules."""

import calendar
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol, runtime_checkable


@runtime_checkable
class RecurringSchedule(Protocol):
    """Fields required by the shared recurrence engine."""

    frequency: StrEnum
    interval_count: int
    start_date: date
    end_date: date | None
    is_active: bool


def _validate_date(value: date, field_name: str) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise TypeError(f"{field_name} must be a date")


def _add_months(anchor: date, months: int) -> date:
    """Calculate a month offset from the original anchor date."""

    month_index = anchor.year * 12 + anchor.month - 1 + months
    year, month_index = divmod(month_index, 12)
    month = month_index + 1

    last_day = calendar.monthrange(year, month)[1]
    day = min(anchor.day, last_day)

    return date(year, month, day)


def _add_years(anchor: date, years: int) -> date:
    """Calculate a year offset from the original anchor date."""

    year = anchor.year + years
    last_day = calendar.monthrange(year, anchor.month)[1]
    day = min(anchor.day, last_day)

    return date(year, anchor.month, day)


def generate_due_dates(
    schedule: RecurringSchedule,
    *,
    through_date: date,
    from_date: date | None = None,
) -> list[date]:
    """Generate scheduled due dates within an inclusive date range.

    Works with both income and expense schedules.

    The recurrence is anchored to schedule.start_date.

    Args:
        schedule: An income or expense schedule.
        through_date: Inclusive end of the requested date range.
        from_date: Inclusive beginning of the requested date range.
            Defaults to schedule.start_date.

    Returns:
        Chronologically ordered scheduled dates.

    Notes:
        - Inactive schedules produce no new dates.
        - end_date is inclusive.
        - Monthly and yearly schedules preserve the original anchor day.
        - This function does not create or modify database records.
    """

    if not isinstance(schedule, RecurringSchedule):
        raise TypeError("schedule must satisfy the RecurringSchedule interface")

    _validate_date(through_date, "through_date")

    if from_date is not None:
        _validate_date(from_date, "from_date")

    if from_date is not None and from_date > through_date:
        raise ValueError("from_date cannot be after through_date")

    if not schedule.is_active:
        return []

    lower_bound = max(
        schedule.start_date,
        from_date if from_date is not None else schedule.start_date,
    )

    upper_bound = through_date

    if schedule.end_date is not None:
        upper_bound = min(upper_bound, schedule.end_date)

    if lower_bound > upper_bound:
        return []

    anchor = schedule.start_date
    interval = schedule.interval_count
    frequency = schedule.frequency.value

    if frequency == "once":
        return [anchor] if lower_bound <= anchor <= upper_bound else []

    if frequency == "weekly":
        step_days = interval * 7
        days_from_anchor = (lower_bound - anchor).days

        periods = max(
            0,
            (days_from_anchor + step_days - 1) // step_days,
        )

        candidate = anchor + timedelta(days=periods * step_days)
        result: list[date] = []

        while candidate <= upper_bound:
            result.append(candidate)
            candidate += timedelta(days=step_days)

        return result

    if frequency == "monthly":
        month_difference = (
            (lower_bound.year - anchor.year) * 12 + lower_bound.month - anchor.month
        )

        periods = max(
            0,
            (month_difference + interval - 1) // interval,
        )

        candidate = _add_months(anchor, periods * interval)

        if candidate < lower_bound:
            periods += 1
            candidate = _add_months(anchor, periods * interval)

        result = []

        while candidate <= upper_bound:
            result.append(candidate)
            periods += 1
            candidate = _add_months(anchor, periods * interval)

        return result

    if frequency == "yearly":
        year_difference = lower_bound.year - anchor.year

        periods = max(
            0,
            (year_difference + interval - 1) // interval,
        )

        candidate = _add_years(anchor, periods * interval)

        if candidate < lower_bound:
            periods += 1
            candidate = _add_years(anchor, periods * interval)

        result = []

        while candidate <= upper_bound:
            result.append(candidate)
            periods += 1
            candidate = _add_years(anchor, periods * interval)

        return result

    raise ValueError(f"Unsupported frequency: {schedule.frequency}")
