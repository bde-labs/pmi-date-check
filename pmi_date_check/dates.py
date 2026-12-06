import calendar
import re
from datetime import date
from .model import InputError

DATE_RE = re.compile("[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_date(value: object, where: str) -> date:
    if not isinstance(value, str) or DATE_RE.fullmatch(value) is None:
        raise InputError("%s must be a YYYY-MM-DD date" % where)
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    if year < 1990 or year > 2200:
        raise InputError("%s must be in the years 1990 to 2200" % where)
    try:
        return date(year, month, day)
    except ValueError:
        raise InputError("%s is not a real date" % where)


def add_months(day: date, months: int) -> date:
    """Move by whole months; a day past the end of the target month becomes its last day."""
    index = day.year * 12 + (day.month - 1) + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def first_of_next_month(day: date) -> date:
    return add_months(date(day.year, day.month, 1), 1)


def days_between(later: date, earlier: date) -> int:
    return (later - earlier).days
