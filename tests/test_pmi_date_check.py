import io
import json
import os
import unittest
from decimal import Decimal
from fractions import Fraction
from typing import Dict, List, Optional, Tuple, Union

from pmi_date_check.cli import main
from pmi_date_check.loan import parse_loan
from pmi_date_check.model import InputError
from pmi_date_check.schedule import build_schedule, payment_amount

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
Row = Dict[str, str]
Source = Union[Dict[str, object], str]


def base(**changes: object) -> Dict[str, object]:
    """The base loan: a purchase, $300,000 price, $305,000 appraisal, $285,000 at 6.5% for 360 months."""
    loan: Dict[str, object] = {
        "purpose": "purchase",
        "sales_price": 300000,
        "appraised_value": 305000,
        "principal": 285000,
        "annual_rate": 6.5,
        "term_months": 360,
        "first_payment_date": "2027-01-01",
    }
    loan.update(changes)
    return loan


def run(sources: Dict[str, Source], extra: Optional[List[str]] = None) -> Tuple[int, List[Row], str]:
    """Run main on in-memory files with --json; returns the exit code, the rows and stderr."""
    out, err = io.StringIO(), io.StringIO()

    def reader(path: str) -> str:
        if path not in sources:
            raise InputError("cannot read the file")
        item = sources[path]
        return item if isinstance(item, str) else json.dumps(item)

    code = main(["--json"] + (extra or []) + list(sources), out, err, reader)
    rows: List[Row] = json.loads(out.getvalue()) if out.getvalue() else []
    return code, rows, err.getvalue()


def messages(rows: List[Row], check: str, severity: Optional[str] = None) -> List[str]:
    return [r["message"] for r in rows if r["check"] == check and (severity is None or r["severity"] == severity)]


def one(loan: Dict[str, object]) -> Tuple[int, List[Row]]:
    code, rows, _ = run({"loan.json": loan})
    return code, rows


def has(rows: List[Row], check: str, severity: str, text: str) -> bool:
    return any(text in m for m in messages(rows, check, severity))


def half_up_cents(value: Fraction) -> Fraction:
    return Fraction(int(value * 100 + Fraction(1, 2)), 100)


def exact_balances(principal: int, annual_percent: Fraction, months: int, count: int, final: bool, start: Optional[Fraction] = None) -> List[Fraction]:
    """An independent schedule in exact fractions with half-up cent rounding."""
    rate = annual_percent / 1200
    balance = Fraction(principal) if start is None else start
    payment = half_up_cents(balance * rate / (1 - (1 + rate) ** -months))
    out = [balance]
    for number in range(count):
        owed = balance + half_up_cents(balance * rate)
        paid = owed if (payment >= owed or (final and number == count - 1)) else payment
        balance = owed - paid
        out.append(balance)
    return out


class PmiDateCheckTests(unittest.TestCase):
    def test_base_loan_dates_and_payment(self) -> None:
        code, rows = one(base())
        self.assertEqual(code, 0)
        self.assertEqual(payment_amount(parse_loan(json.dumps(base()))), Decimal("1801.39"))
        self.assertEqual(messages(rows, "original-value"), ["original value 300000.00 (the lesser of sales price 300000.00 and appraised value 305000.00)"])
        dates = messages(rows, "hpa-dates")
        self.assertEqual(len(dates), 3)
        self.assertTrue(dates[0].startswith("cancellation_date 2037-04-01 (payment 124, balance 239625.89 is at or under 240000.00 = 80%"))
        self.assertTrue(dates[1].startswith("termination_date 2038-03-01 (payment 135, balance 233935.87 is at or under 234000.00 = 78%"))
        self.assertTrue(dates[2].startswith("final_termination_date 2042-01-01 "))

    def test_refinance_uses_appraised_value_only(self) -> None:
        loan = base(purpose="refinance")
        del loan["sales_price"]
        code, rows = one(loan)
        self.assertEqual(code, 0)
        self.assertIn("original value 305000.00", messages(rows, "original-value")[0])
        self.assertTrue(messages(rows, "hpa-dates")[0].startswith("cancellation_date 2036-08-01 (payment 116"))

    def test_purchase_uses_the_lesser_value(self) -> None:
        _, rows = one(base(sales_price=320000))
        self.assertIn("original value 305000.00", messages(rows, "original-value")[0])

    def test_investor_threshold_75_is_named(self) -> None:
        code, rows = one(base(servicer={"threshold_pct": 75}))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "original-value", "error", "investor guideline threshold, not an HPA threshold"))

    def test_other_threshold_is_an_error_and_80_or_78_pass(self) -> None:
        code, rows = one(base(servicer={"threshold_pct": 70}))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "original-value", "error", "servicer threshold 70 is not an HPA threshold"))
        for good in (80, 78):
            self.assertEqual(one(base(servicer={"threshold_pct": good}))[0], 0)

    def test_modification_keeps_the_original_value_base(self) -> None:
        mod = {"effective_payment_number": 61, "annual_rate": 5.5, "remaining_term_months": 300, "new_appraised_value": 400000}
        code, rows = one(base(modification=mod))
        self.assertEqual(code, 0)
        dates = messages(rows, "hpa-dates")
        self.assertTrue(dates[0].startswith("cancellation_date 2036-09-01 (payment 117, balance 239794.31 is at or under 240000.00 "))
        self.assertTrue(dates[1].startswith("termination_date 2037-08-01 (payment 128, balance 233724.49 is at or under 234000.00 "))
        code, rows = one(base(modification=mod, servicer={"termination_date": "2032-01-01"}))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "original-value", "error", "measures 78% of the new appraised value 400000.00 instead of the original value 300000.00"))

    def test_modification_balance_base_is_an_error(self) -> None:
        mod = {"effective_payment_number": 61, "annual_rate": 5.5, "remaining_term_months": 300}
        code, rows = one(base(modification=mod, servicer={"termination_date": "2041-02-01"}))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "original-value", "error", "of the balance at modification 266791.53 instead of the original value"))
        self.assertEqual(one(base(modification=mod, servicer={"termination_date": "2037-08-01"}))[0], 0)

    def test_borrower_not_current_moves_termination(self) -> None:
        payments = [{"due_date": "2038-03-01", "paid_date": "2038-05-17"}]
        code, rows = one(base(payments=payments))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "current-status", "info", "automatic termination moves to 2038-06-01"))
        self.assertTrue(has(rows, "premium-stop", "info", "applicable_date 2038-06-01 (termination after the borrower became current)"))

    def test_paid_on_the_termination_date_is_current(self) -> None:
        payments = [{"due_date": "2038-03-01", "paid_date": "2038-03-01"}]
        _, rows = one(base(payments=payments))
        self.assertTrue(has(rows, "current-status", "info", "the borrower was current on 2038-03-01"))
        self.assertTrue(has(rows, "premium-stop", "info", "applicable_date 2038-03-01 (automatic termination)"))

    def test_premium_charge_limit_is_30_days(self) -> None:
        late = base(servicer={"last_premium_charged_date": "2038-04-01"})
        code, rows = one(late)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "premium-stop", "error", "premium charged on 2038-04-01, 31 days after 2038-03-01"))
        self.assertEqual(one(base(servicer={"last_premium_charged_date": "2038-03-31"}))[0], 0)

    def test_refund_limit_is_45_days(self) -> None:
        code, rows = one(base(servicer={"refund_date": "2038-04-16"}))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "premium-stop", "error", "refund made on 2038-04-16, 46 days after 2038-03-01"))
        self.assertEqual(one(base(servicer={"refund_date": "2038-04-15"}))[0], 0)

    def test_request_with_good_history_cancels_on_the_request_date(self) -> None:
        code, rows = one(base(cancellation_request_date="2037-06-01"))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "current-status", "info", "good payment history for the request, cancellation on 2037-06-01"))
        self.assertTrue(has(rows, "premium-stop", "info", "applicable_date 2037-06-01 (cancellation on request)"))

    def test_30_day_late_payment_in_the_last_12_months_fails_history(self) -> None:
        payments = [{"due_date": "2036-12-01", "paid_date": "2036-12-31"}]
        code, rows = one(base(cancellation_request_date="2037-06-01", payments=payments))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "current-status", "warning", "no good payment history for the request: a payment due 2036-12-01 was paid 30 days late, within the 12 months before 2037-06-01"))
        self.assertTrue(has(rows, "premium-stop", "info", "applicable_date 2038-03-01 (automatic termination)"))

    def test_60_day_late_payment_in_the_older_window_fails_history(self) -> None:
        payments = [{"due_date": "2035-08-01", "paid_date": "2035-10-15"}]
        _, rows = one(base(cancellation_request_date="2037-06-01", payments=payments))
        self.assertTrue(has(rows, "current-status", "warning", "paid 75 days late, within the 12 months that begin 24 months before 2037-06-01"))

    def test_30_day_late_payment_in_the_older_window_is_allowed(self) -> None:
        payments = [{"due_date": "2035-08-01", "paid_date": "2035-09-05"}]
        _, rows = one(base(cancellation_request_date="2037-06-01", payments=payments))
        self.assertTrue(has(rows, "current-status", "info", "good payment history"))

    def test_seasoning_wait_is_an_error(self) -> None:
        code, rows = one(base(servicer={"termination_date": "2040-03-01"}))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "current-status", "error", "adds a 24-month seasoning wait after 2038-03-01"))

    def test_later_recorded_termination_is_a_warning(self) -> None:
        code, rows = one(base(servicer={"termination_date": "2038-05-01"}))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "premium-stop", "warning", "recorded termination date 2038-05-01 is later than the computed 2038-03-01"))
        self.assertFalse(has(rows, "premium-stop", "warning", "2038-02-01"))
        _, early = one(base(servicer={"termination_date": "2038-02-01"}))
        self.assertEqual(messages(early, "premium-stop", "warning"), [])

    def test_gse_high_risk_prints_only_final_termination(self) -> None:
        code, rows = one(base(high_risk="gse"))
        self.assertEqual(code, 0)
        dates = messages(rows, "hpa-dates")
        self.assertEqual(len(dates), 1)
        self.assertTrue(dates[0].startswith("final_termination_date 2042-01-01 "))
        self.assertTrue(has(rows, "premium-stop", "info", "applicable_date 2042-01-01 (final termination)"))

    def test_mortgagee_high_risk_uses_77_percent(self) -> None:
        code, rows = one(base(high_risk="mortgagee"))
        self.assertEqual(code, 0)
        dates = messages(rows, "hpa-dates")
        self.assertEqual(len(dates), 2)
        self.assertTrue(dates[0].startswith("termination_date 2038-09-01 (payment 141, balance 230686.72 is at or under 231000.00 = 77%"))
        self.assertEqual(one(base(high_risk="mortgagee", servicer={"threshold_pct": 77}))[0], 0)
        self.assertEqual(one(base(high_risk="mortgagee", servicer={"threshold_pct": 78}))[0], 1)

    def test_request_on_a_high_risk_loan_is_noted(self) -> None:
        _, rows = one(base(high_risk="gse", cancellation_request_date="2037-06-01"))
        self.assertTrue(has(rows, "current-status", "info", "a cancellation request does not apply to a high-risk loan"))

    def test_schedule_matches_exact_fractions(self) -> None:
        cases = [(285000, 6.5, 360), (417000, 4.125, 180), (90000, 7.875, 120)]
        for principal, rate, months in cases:
            loan = base(principal=principal, annual_rate=rate, term_months=months)
            decimal_balances = build_schedule(parse_loan(json.dumps(loan)))
            exact = exact_balances(principal, Fraction(str(rate)), months, months, True)
            self.assertEqual([Fraction(b) for b in decimal_balances], exact)
        mod = {"effective_payment_number": 61, "annual_rate": 5.5, "remaining_term_months": 300}
        decimal_balances = build_schedule(parse_loan(json.dumps(base(modification=mod))))
        first = exact_balances(285000, Fraction("6.5"), 360, 60, False)
        second = exact_balances(0, Fraction("5.5"), 300, 300, True, first[-1])
        self.assertEqual([Fraction(b) for b in decimal_balances], first + second[1:])

    def test_zero_rate_loan(self) -> None:
        loan = base(sales_price=150000, appraised_value=150000, principal=120000, annual_rate=0, term_months=120)
        code, rows = one(loan)
        self.assertEqual(code, 0)
        self.assertTrue(messages(rows, "hpa-dates")[0].startswith("cancellation_date 2027-01-01 (payment 1, balance 119000.00"))
        self.assertTrue(messages(rows, "hpa-dates")[2].startswith("final_termination_date 2032-01-01 "))

    def test_malformed_json_exits_2(self) -> None:
        code, rows, err = run({"bad.json": "{"})
        self.assertEqual((code, rows, err), (2, [], "error: bad.json: not valid JSON" + chr(10)))
        out, err_io = io.StringIO(), io.StringIO()
        self.assertEqual(main([os.path.join(SAMPLES, "malformed.json")], out, err_io), 2)
        self.assertEqual(out.getvalue(), "")

    def test_invalid_fields_exit_2(self) -> None:
        bad = {
            "unknown field": base(extra=1),
            "boolean amount": base(principal=True),
            "decimals": json.dumps(base()).replace("285000", "100.001"),
            "date not the 1st": base(first_payment_date="2027-01-02"),
            "not a date": base(first_payment_date="2027-02-30"),
            "purchase without price": {k: v for k, v in base().items() if k != "sales_price"},
            "refinance with price": base(purpose="refinance"),
            "bad purpose": base(purpose="gift"),
            "bad risk": base(high_risk="fha"),
            "payments not a list": base(payments={}),
            "modification too late": base(modification={"effective_payment_number": 361, "annual_rate": 5, "remaining_term_months": 10}),
            "not an object": "[1, 2]",
            "nan": json.dumps(base()).replace("6.5", "NaN"),
        }
        for label, loan in bad.items():
            text = loan if isinstance(loan, str) else json.dumps(loan)
            code, rows, err = run({"loan.json": text})
            self.assertEqual((code, rows), (2, []), label)
            self.assertTrue(err.startswith("error: loan.json: "), label)

    def test_usage_errors_exit_2(self) -> None:
        usage = "error: expected [--json] LOAN.json..." + chr(10)
        for argv in ([], ["--json"], ["--bogus", "a.json"], ["--json", "--json", "a.json"]):
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main(argv, out, err, lambda path: ""), 2, argv)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", usage), argv)

    def test_text_output_line_shape(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        code = main(["a.json"], out, err, lambda path: json.dumps(base(servicer={"threshold_pct": 75})))
        self.assertEqual(code, 1)
        lines = out.getvalue().split(chr(10))
        self.assertEqual(lines[-1], "")
        self.assertTrue(lines[0].startswith("a.json original-value info: original value 300000.00 "))
        self.assertIn("a.json original-value error: servicer threshold 75 is an investor guideline threshold, not an HPA threshold [CFPB Bulletin 2015-03]", lines)

    def test_json_output_keys(self) -> None:
        _, rows = one(base())
        self.assertEqual(sorted(rows[0]), ["check", "file", "message", "rule", "severity"])
        self.assertEqual(rows[0]["file"], "loan.json")

    def test_files_are_reported_in_argument_order_and_a_bad_file_stops_output(self) -> None:
        code, rows, _ = run({"b.json": base(), "a.json": base(servicer={"threshold_pct": 75})})
        self.assertEqual(code, 1)
        self.assertEqual([r["file"] for r in rows if r["check"] == "original-value" and r["severity"] == "info"], ["b.json", "a.json"])
        code, rows, err = run({"ok.json": base(), "bad.json": "{"})
        self.assertEqual((code, rows, err), (2, [], "error: bad.json: not valid JSON" + chr(10)))

    def test_unreadable_file_exits_2(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(main([os.path.join(SAMPLES, "missing.json")], out, err), 2)
        self.assertTrue(err.getvalue().endswith(": cannot read the file" + chr(10)))

    def test_committed_samples_have_the_expected_exit_codes(self) -> None:
        expected = {
            "base": 0, "refinance": 0, "high-risk-gse": 0, "high-risk-mortgagee": 0, "history-fail": 0, "late-current": 0,
            "investor-threshold": 1, "modified-new-value": 1, "modified-balance-base": 1, "premium-late": 1, "refund-late": 1, "seasoning": 1,
            "malformed": 2,
        }
        self.assertEqual(sorted(os.listdir(SAMPLES)), sorted(name + ".json" for name in expected))
        for name, code in expected.items():
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main([os.path.join(SAMPLES, name + ".json")], out, err), code, name)


if __name__ == "__main__":
    unittest.main()
