import json
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from .dates import parse_date
from .model import MAX_PAYMENTS, InputError, Loan, Modification, Payment, Servicer

TOP_KEYS = ("purpose", "sales_price", "appraised_value", "principal", "annual_rate", "term_months", "first_payment_date", "high_risk", "modification", "payments", "cancellation_request_date", "servicer")
MOD_KEYS = ("effective_payment_number", "annual_rate", "remaining_term_months", "new_appraised_value")
SERVICER_KEYS = ("termination_date", "last_premium_charged_date", "refund_date", "threshold_pct")
PAYMENT_KEYS = ("due_date", "paid_date")


def reject_constant(name: str) -> None:
    raise ValueError("constant not allowed")


def parse_text(text: str) -> Dict[str, object]:
    try:
        data = json.loads(text, parse_float=Decimal, parse_constant=reject_constant)
    except (ValueError, RecursionError, ArithmeticError):
        raise InputError("not valid JSON")
    if not isinstance(data, dict):
        raise InputError("the top level must be a JSON object")
    return data


def obj(value: object, where: str, allowed: Sequence[str], required: Sequence[str]) -> Dict[str, object]:
    if not isinstance(value, dict):
        raise InputError("%s must be an object" % where)
    for key in value:
        if key not in allowed:
            raise InputError("%s has an unknown field: %s" % (where, key if len(key) <= 40 else key[:40]))
    for key in required:
        if key not in value:
            raise InputError("%s is missing %s" % (where, key))
    return value


def number(value: object, where: str, low: Decimal, high: Decimal, places: int) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise InputError("%s must be a number" % where)
    number_value = Decimal(value)
    if number_value < low or number_value > high:
        raise InputError("%s must be between %s and %s" % (where, low, high))
    exponent = number_value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -places:
        raise InputError("%s has more than %d decimal places" % (where, places))
    return number_value


def money(value: object, where: str) -> Decimal:
    return number(value, where, Decimal("0.01"), Decimal(100000000), 2)


def percent_rate(value: object, where: str) -> Decimal:
    return number(value, where, Decimal(0), Decimal(30), 4)


def whole(value: object, where: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
        raise InputError("%s must be a whole number from %d to %d" % (where, low, high))
    return value


def optional_date(data: Dict[str, object], key: str, where: str) -> Optional[date]:
    return parse_date(data[key], where + "." + key) if key in data else None


def parse_modification(value: object, term: int) -> Modification:
    data = obj(value, "modification", MOD_KEYS, MOD_KEYS[:3])
    new_value = money(data["new_appraised_value"], "modification.new_appraised_value") if "new_appraised_value" in data else None
    return Modification(
        whole(data["effective_payment_number"], "modification.effective_payment_number", 2, term),
        percent_rate(data["annual_rate"], "modification.annual_rate"),
        whole(data["remaining_term_months"], "modification.remaining_term_months", 1, 600),
        new_value,
    )


def parse_servicer(value: object) -> Servicer:
    data = obj(value, "servicer", SERVICER_KEYS, ())
    threshold = number(data["threshold_pct"], "servicer.threshold_pct", Decimal("0.01"), Decimal(100), 2) if "threshold_pct" in data else None
    return Servicer(
        optional_date(data, "termination_date", "servicer"),
        optional_date(data, "last_premium_charged_date", "servicer"),
        optional_date(data, "refund_date", "servicer"),
        threshold,
    )


def parse_payments(value: object) -> List[Payment]:
    if not isinstance(value, list) or len(value) > MAX_PAYMENTS:
        raise InputError("payments must be a list of at most %d items" % MAX_PAYMENTS)
    payments: List[Payment] = []
    for index, item in enumerate(value):
        where = "payments[%d]" % index
        data = obj(item, where, PAYMENT_KEYS, PAYMENT_KEYS)
        payments.append(Payment(parse_date(data["due_date"], where + ".due_date"), parse_date(data["paid_date"], where + ".paid_date")))
    return payments


def parse_loan(text: str) -> Loan:
    data = parse_text(text)
    obj(data, "loan", TOP_KEYS, ("purpose", "appraised_value", "principal", "annual_rate", "term_months", "first_payment_date"))
    purpose = data["purpose"]
    if purpose not in ("purchase", "refinance"):
        raise InputError("purpose must be purchase or refinance")
    if purpose == "purchase" and "sales_price" not in data:
        raise InputError("a purchase needs sales_price")
    if purpose == "refinance" and "sales_price" in data:
        raise InputError("a refinance has no sales_price")
    sales_price = money(data["sales_price"], "sales_price") if "sales_price" in data else None
    high_risk = data.get("high_risk", "none")
    if high_risk not in ("none", "gse", "mortgagee"):
        raise InputError("high_risk must be none, gse or mortgagee")
    term = whole(data["term_months"], "term_months", 2, 600)
    first = parse_date(data["first_payment_date"], "first_payment_date")
    if first.day != 1:
        raise InputError("first_payment_date must be the 1st of a month")
    modification: Optional[Modification] = parse_modification(data["modification"], term) if "modification" in data else None
    return Loan(
        str(purpose),
        sales_price,
        money(data["appraised_value"], "appraised_value"),
        money(data["principal"], "principal"),
        percent_rate(data["annual_rate"], "annual_rate"),
        term,
        first,
        str(high_risk),
        modification,
        parse_payments(data["payments"]) if "payments" in data else [],
        optional_date(data, "cancellation_request_date", "loan"),
        parse_servicer(data["servicer"]) if "servicer" in data else None,
    )
