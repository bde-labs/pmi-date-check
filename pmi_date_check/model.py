from datetime import date
from decimal import Decimal
from typing import List, NamedTuple, Optional

MAX_FILE_BYTES = 65536
MAX_PAYMENTS = 600
CENT = Decimal("0.01")


class InputError(Exception):
    """A file that cannot be checked: the CLI prints it and exits 2."""


class Payment(NamedTuple):
    due: date
    paid: date


class Modification(NamedTuple):
    effective: int
    rate: Decimal
    remaining: int
    new_value: Optional[Decimal]


class Servicer(NamedTuple):
    termination: Optional[date]
    last_premium: Optional[date]
    refund: Optional[date]
    threshold: Optional[Decimal]


class Loan(NamedTuple):
    purpose: str
    sales_price: Optional[Decimal]
    appraised: Decimal
    principal: Decimal
    rate: Decimal
    term: int
    first: date
    high_risk: str
    modification: Optional[Modification]
    payments: List[Payment]
    request: Optional[date]
    servicer: Optional[Servicer]


class Finding(NamedTuple):
    check: str
    severity: str
    message: str
    rule: str
