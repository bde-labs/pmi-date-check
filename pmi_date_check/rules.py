from datetime import date
from decimal import Decimal
from typing import List, NamedTuple, Optional, Tuple

from .dates import add_months, days_between, first_of_next_month
from .model import CENT, Finding, Loan
from .schedule import build_schedule, due_date, first_reach, total_payments

R_VALUE = "12 U.S.C. 4901(12)"
R_CANCEL = "12 U.S.C. 4901(2)"
R_TERM = "12 U.S.C. 4901(18)"
R_FINAL = "12 U.S.C. 4902(c)"
R_AUTO = "12 U.S.C. 4902(b)"
R_MOD = "12 U.S.C. 4902(d)"
R_RISK = "12 U.S.C. 4902(g)"
R_HISTORY = "12 U.S.C. 4901(4)"
R_STOP = "12 U.S.C. 4902(e)"
R_REFUND = "12 U.S.C. 4902(f)"
R_FAY = "CFPB Fay Servicing order 2024-CFPB-0007"
R_BULLETIN = "CFPB Bulletin 2015-03"
STOP_DAYS = 30
REFUND_DAYS = 45
SEASONING_MONTHS = 24


class Plan(NamedTuple):
    loan: Loan
    original: Decimal
    balances: List[Decimal]
    term_pct: Decimal
    cancel_number: Optional[int]
    term_number: Optional[int]
    final_date: date


def money(value: Decimal) -> str:
    return format(value.quantize(CENT), "f")


def at(loan: Loan, number: int) -> str:
    return due_date(loan, number).isoformat()


def make_plan(loan: Loan) -> Plan:
    if loan.purpose == "purchase" and loan.sales_price is not None:
        original = min(loan.sales_price, loan.appraised)
    else:
        original = loan.appraised
    balances = build_schedule(loan)
    term_pct = Decimal(77) if loan.high_risk == "mortgagee" else Decimal(78)
    cancel_number = first_reach(balances, original * 80 / 100) if loan.high_risk == "none" else None
    term_number = first_reach(balances, original * term_pct / 100) if loan.high_risk != "gse" else None
    final_date = add_months(loan.first, total_payments(loan) // 2)
    return Plan(loan, original, balances, term_pct, cancel_number, term_number, final_date)


def original_value_findings(plan: Plan) -> List[Finding]:
    loan = plan.loan
    if loan.purpose == "purchase":
        how = "the lesser of sales price %s and appraised value %s" % (money(loan.sales_price or Decimal(0)), money(loan.appraised))
    else:
        how = "the appraised value relied on for the refinance"
    out = [Finding("original-value", "info", "original value %s (%s)" % (money(plan.original), how), R_VALUE)]
    mod = loan.modification
    if mod is not None:
        out.append(Finding("original-value", "info", "modification at payment %d recalculates the dates on the modified terms; the base stays the original value" % mod.effective, R_MOD))
    servicer = loan.servicer
    if servicer is None:
        return out
    if servicer.threshold is not None:
        allowed = (Decimal(77),) if loan.high_risk == "mortgagee" else (Decimal(80), Decimal(78))
        if servicer.threshold not in allowed:
            if servicer.threshold == 75:
                text = "servicer threshold 75 is an investor guideline threshold, not an HPA threshold"
            else:
                text = "servicer threshold %s is not an HPA threshold" % format(servicer.threshold.normalize(), "f")
            out.append(Finding("original-value", "error", text, R_BULLETIN))
    if mod is not None and servicer.termination is not None and plan.term_number is not None:
        true_date = due_date(loan, plan.term_number)
        wrong: List[Tuple[str, Optional[int]]] = []
        if mod.new_value is not None:
            wrong.append(("the new appraised value %s" % money(mod.new_value), first_reach(plan.balances, mod.new_value * plan.term_pct / 100, mod.effective)))
        carried = plan.balances[mod.effective - 1]
        wrong.append(("the balance at modification %s" % money(carried), first_reach(plan.balances, carried * plan.term_pct / 100, mod.effective)))
        for label, number in wrong:
            if number is not None and due_date(loan, number) == servicer.termination and servicer.termination != true_date:
                out.append(Finding("original-value", "error", "recorded termination date %s measures %s%% of %s instead of the original value %s" % (servicer.termination.isoformat(), plan.term_pct, label, money(plan.original)), R_FAY))
    return out


def hpa_date_findings(plan: Plan) -> List[Finding]:
    loan, out = plan.loan, []
    if plan.cancel_number is not None:
        number = plan.cancel_number
        out.append(Finding("hpa-dates", "info", "cancellation_date %s (payment %d, balance %s is at or under %s = 80%% of original value %s)" % (at(loan, number), number, money(plan.balances[number]), money(plan.original * 80 / 100), money(plan.original)), R_CANCEL))
    if plan.term_number is not None:
        number = plan.term_number
        rule = R_RISK if loan.high_risk == "mortgagee" else R_TERM
        out.append(Finding("hpa-dates", "info", "termination_date %s (payment %d, balance %s is at or under %s = %s%% of original value %s)" % (at(loan, number), number, money(plan.balances[number]), money(plan.original * plan.term_pct / 100), plan.term_pct, money(plan.original)), rule))
    out.append(Finding("hpa-dates", "info", "final_termination_date %s (the month after payment %d of %d)" % (plan.final_date.isoformat(), total_payments(loan) // 2, total_payments(loan)), R_FINAL))
    return out


class Status(NamedTuple):
    findings: List[Finding]
    termination: Optional[date]
    cancellation: Optional[date]


def history_failure(loan: Loan, anchor: date) -> Optional[str]:
    """Why the borrower lacks a good payment history on anchor, or None."""
    early_start, early_end, late_end = add_months(anchor, -24), add_months(anchor, -12), anchor
    for payment in loan.payments:
        late = days_between(payment.paid, payment.due)
        if early_start <= payment.paid < early_end and late >= 60:
            return "a payment due %s was paid %d days late, within the 12 months that begin 24 months before %s" % (payment.due.isoformat(), late, anchor.isoformat())
        if early_end <= payment.paid < late_end and late >= 30:
            return "a payment due %s was paid %d days late, within the 12 months before %s" % (payment.due.isoformat(), late, anchor.isoformat())
    return None


def status_findings(plan: Plan) -> Status:
    loan, out = plan.loan, []
    termination: Optional[date] = None
    cancellation: Optional[date] = None
    if plan.term_number is not None:
        termination = due_date(loan, plan.term_number)
        overdue = [p for p in loan.payments if p.due <= termination < p.paid]
        if overdue:
            became_current = max(p.paid for p in overdue)
            termination = first_of_next_month(became_current)
            out.append(Finding("current-status", "info", "the borrower was not current on %s (%d payment(s) paid later, the last on %s); automatic termination moves to %s" % (due_date(loan, plan.term_number).isoformat(), len(overdue), became_current.isoformat(), termination.isoformat()), R_AUTO))
        elif loan.payments:
            out.append(Finding("current-status", "info", "the borrower was current on %s" % termination.isoformat(), R_AUTO))
    request = loan.request
    if request is not None:
        if loan.high_risk != "none":
            out.append(Finding("current-status", "info", "a cancellation request does not apply to a high-risk loan", R_RISK))
        elif plan.cancel_number is not None:
            anchor = max(request, due_date(loan, plan.cancel_number))
            reason = history_failure(loan, anchor)
            if reason is None:
                cancellation = anchor
                out.append(Finding("current-status", "info", "good payment history for the request, cancellation on %s" % anchor.isoformat(), R_HISTORY))
            else:
                out.append(Finding("current-status", "warning", "no good payment history for the request: %s" % reason, R_HISTORY))
    servicer = loan.servicer
    if servicer is not None and servicer.termination is not None and termination is not None:
        if servicer.termination == add_months(termination, SEASONING_MONTHS):
            out.append(Finding("current-status", "error", "recorded termination date %s adds a %d-month seasoning wait after %s that the statute does not have" % (servicer.termination.isoformat(), SEASONING_MONTHS, termination.isoformat()), R_BULLETIN))
    return Status(out, termination, cancellation)


def applicable(plan: Plan, status: Status) -> Tuple[date, str]:
    chosen, basis = plan.final_date, "final termination"
    if status.termination is not None and status.termination < chosen:
        chosen = status.termination
        basis = "automatic termination" if plan.term_number is None or chosen == due_date(plan.loan, plan.term_number) else "termination after the borrower became current"
    if status.cancellation is not None and status.cancellation < chosen:
        chosen, basis = status.cancellation, "cancellation on request"
    return chosen, basis


def premium_findings(plan: Plan, status: Status) -> List[Finding]:
    loan = plan.loan
    chosen, basis = applicable(plan, status)
    out = [Finding("premium-stop", "info", "applicable_date %s (%s)" % (chosen.isoformat(), basis), R_STOP)]
    servicer = loan.servicer
    if servicer is None:
        return out
    if servicer.termination is not None and servicer.termination > chosen:
        out.append(Finding("premium-stop", "warning", "recorded termination date %s is later than the computed %s" % (servicer.termination.isoformat(), chosen.isoformat()), R_STOP))
    if servicer.last_premium is not None:
        gap = days_between(servicer.last_premium, chosen)
        if gap > STOP_DAYS:
            out.append(Finding("premium-stop", "error", "premium charged on %s, %d days after %s (the limit is %d days)" % (servicer.last_premium.isoformat(), gap, chosen.isoformat(), STOP_DAYS), R_STOP))
    if servicer.refund is not None:
        gap = days_between(servicer.refund, chosen)
        if gap > REFUND_DAYS:
            out.append(Finding("premium-stop", "error", "refund made on %s, %d days after %s (the limit is %d days)" % (servicer.refund.isoformat(), gap, chosen.isoformat(), REFUND_DAYS), R_REFUND))
    return out


def check_loan(loan: Loan) -> List[Finding]:
    plan = make_plan(loan)
    status = status_findings(plan)
    return original_value_findings(plan) + hpa_date_findings(plan) + status.findings + premium_findings(plan, status)
