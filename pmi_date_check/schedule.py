from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import List, Optional

from .dates import add_months
from .model import CENT, Loan


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def level_payment(balance: Decimal, annual_rate: Decimal, months: int) -> Decimal:
    """The level monthly payment, rounded half up to cents."""
    if annual_rate == 0:
        return cents(balance / months)
    monthly = annual_rate / Decimal(1200)
    factor = (1 + monthly) ** months
    return cents(balance * monthly * factor / (factor - 1))


def run_segment(balances: List[Decimal], annual_rate: Decimal, payment: Decimal, count: int, final: bool) -> None:
    """Append the balance after each of count payments; a final segment ends exactly at zero."""
    balance = balances[-1]
    for number in range(count):
        owed = balance + cents(balance * annual_rate / Decimal(1200))
        paid = owed if (payment >= owed or (final and number == count - 1)) else payment
        balance = owed - paid
        balances.append(balance)


def total_payments(loan: Loan) -> int:
    if loan.modification is None:
        return loan.term
    return loan.modification.effective - 1 + loan.modification.remaining


def build_schedule(loan: Loan) -> List[Decimal]:
    """balances[k] is the scheduled balance after payment k (balances[0] is the principal)."""
    with localcontext() as context:
        context.prec = 60
        balances = [loan.principal]
        mod = loan.modification
        original_payment = level_payment(loan.principal, loan.rate, loan.term)
        if mod is None:
            run_segment(balances, loan.rate, original_payment, loan.term, True)
            return balances
        run_segment(balances, loan.rate, original_payment, mod.effective - 1, False)
        new_payment = level_payment(balances[-1], mod.rate, mod.remaining)
        run_segment(balances, mod.rate, new_payment, mod.remaining, True)
        return balances


def payment_amount(loan: Loan) -> Decimal:
    with localcontext() as context:
        context.prec = 60
        return level_payment(loan.principal, loan.rate, loan.term)


def due_date(loan: Loan, number: int) -> date:
    return add_months(loan.first, number - 1)


def first_reach(balances: List[Decimal], limit: Decimal, start: int = 1) -> Optional[int]:
    """The first payment number from start on whose balance is at or under limit."""
    for number in range(start, len(balances)):
        if balances[number] <= limit:
            return number
    return None
