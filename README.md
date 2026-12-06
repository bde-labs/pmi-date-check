# pmi-date-check

Find the dates when a loan's private mortgage insurance must end under the Homeowners Protection Act, and catch premiums charged or refunds paid too late.

[![Checks](https://github.com/bde-labs/pmi-date-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/pmi-date-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

An offline checker for the three dates that the Homeowners Protection Act (HPA, 12 U.S.C. 4901 and 4902) sets for ending private mortgage insurance (PMI), and for a servicer's recorded dates, premium charges and refund. It reads made-up loan files (JSON) and prints one line per finding. It only reads the files you name.

**This is an engineering demo on made-up loans. It is not legal advice.** Investor rules can allow earlier cancellation on current value; this tool does not model that.

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/pmi-date-check pmi-date-check loan.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/pmi-date-check
pmi-date-check --json loan.json other-loan.json

# Or clone the repository and run the module on bundled samples
git clone https://github.com/bde-labs/pmi-date-check.git && cd pmi-date-check
python3 -B -m pmi_date_check samples/base.json
python3 -B -m pmi_date_check samples/premium-late.json
bash check
```

Example output for `python3 -B -m pmi_date_check samples/premium-late.json` (exit status 1; `samples/base.json` prints the same five `info` lines without the `error` line and exits 0):

```text
samples/premium-late.json original-value info: original value 300000.00 (the lesser of sales price 300000.00 and appraised value 305000.00) [12 U.S.C. 4901(12)]
samples/premium-late.json hpa-dates info: cancellation_date 2037-04-01 (payment 124, balance 239625.89 is at or under 240000.00 = 80% of original value 300000.00) [12 U.S.C. 4901(2)]
samples/premium-late.json hpa-dates info: termination_date 2038-03-01 (payment 135, balance 233935.87 is at or under 234000.00 = 78% of original value 300000.00) [12 U.S.C. 4901(18)]
samples/premium-late.json hpa-dates info: final_termination_date 2042-01-01 (the month after payment 180 of 360) [12 U.S.C. 4902(c)]
samples/premium-late.json premium-stop info: applicable_date 2038-03-01 (automatic termination) [12 U.S.C. 4902(e)]
samples/premium-late.json premium-stop error: premium charged on 2038-04-01, 31 days after 2038-03-01 (the limit is 30 days) [12 U.S.C. 4902(e)]
```

## Run

```
python3 -B -m pmi_date_check [--json] LOAN.json...
bash check
```

Output: one line per finding, `<file> <check-id> <severity>: <message> [rule]`, where `[rule]` is a statute cite or a CFPB source tag. Exit 1 if any finding is an `error`, 0 otherwise, 2 (nothing on stdout, one `error:` line on stderr) for a file that cannot be read or is invalid. `--json` prints the same findings as a list of objects with the keys `file`, `check`, `severity`, `message`, `rule`.

## Loan file

Required: `purpose` (`purchase` or `refinance`), `appraised_value`, `principal`, `annual_rate` (percent, fixed rate), `term_months`, `first_payment_date` (the 1st of a month; `YYYY-MM-DD`). A purchase also needs `sales_price`; a refinance must not have one. Optional: `high_risk` (`none`, `gse`, `mortgagee`), `modification` (`effective_payment_number`, `annual_rate`, `remaining_term_months`, optional `new_appraised_value`), `payments` (a list of `due_date` and `paid_date`), `cancellation_request_date`, and a `servicer` block (`termination_date`, `last_premium_charged_date`, `refund_date`, `threshold_pct`). Any other field is an error (exit 2).

## Conventions

- The level payment and each month's interest are rounded half up to cents (`decimal`, no binary floating point). The last payment clears the balance.
- "Reaches X%" means the scheduled balance after a payment is at or under X% of the original value. The date is that payment's due date.
- The original value is the lesser of the sales price and the appraised value for a purchase, and the appraised value for a refinance. A modification recalculates the dates on the modified terms, but the base stays the original value.
- A modification's `effective_payment_number` is the first payment made on the new terms; the balance carried in is the balance after the payment before it.
- The final termination date is the first day of the month after payment number (total payments / 2, rounded down) and is not moved for a borrower who is behind.
- A borrower is current on a date if every payment due on or before it was paid on or before it. If not, automatic termination is the first day of the first month after the last of those payments was paid.
- A cancellation request is tested for a good payment history on the later of the request date and the cancellation date: no payment 60 or more days late that was paid in the 12 months that begin 24 months earlier, and none 30 or more days late paid in the 12 months before.
- `high_risk: gse` prints only the final termination date. `high_risk: mortgagee` uses 77 percent for termination and has no borrower cancellation.

## Not covered

Adjustable-rate loans, balloon loans, lender-paid PMI, FHA and VA insurance, current-value cancellation under investor rules, annual HPA disclosures and escrow projections.

## Contributing

Bug reports and new made-up loan edge cases are welcome. Open an issue at https://github.com/bde-labs/pmi-date-check/issues or start a conversation at https://github.com/bde-labs/pmi-date-check/discussions. Run `bash check` before you send a pull request.
