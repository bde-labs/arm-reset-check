# arm-reset-check

Offline check of synthetic ARM index lookback, rate caps, payment recast, and notice dates.

[![Checks](https://github.com/bde-labs/arm-reset-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/arm-reset-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing on your own file
uvx --from git+https://github.com/bde-labs/arm-reset-check arm-reset-check path/to/loans.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/arm-reset-check
arm-reset-check path/to/loans.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/arm-reset-check.git && cd arm-reset-check
python3 -B -m arm_reset_check samples/valid.json
```

The bundled sample exits 0. An info line is not an error:

```
samples/valid.json:C-1:2027-04-15 notice-timing info: index may not be known before the 60-day minimum
samples/valid.json:A-1:2031-03-01 summary: index_date=2031-01-14 index=3.910 rate=6.625 payment=2550.12
samples/valid.json:A-1:2031-09-01 summary: index_date=2031-07-17 index=1.000 rate=5.625 payment=2323.71
samples/valid.json:B-1:2031-04-01 summary: index_date=2031-02-14 index=3.910 rate=6.500 payment=1823.33
samples/valid.json:C-1:2027-04-15 summary: index_date=2027-03-15 index=2.875 rate=5.375 payment=1433.46
samples/valid.json:D-1:2019-06-01 summary: index_date=2019-05-01 index=2.400 rate=4.625 payment=1013.31
files: 1, changes: 5, errors: 0, warnings: 0
```

The command is `python3 -B -m arm_reset_check [--json] FILE...`. No path, or an unknown flag, exits 2. Exit 1 when any finding is an error.

An offline engineering demo that rechecks adjustable-rate mortgage (ARM) rate changes on made-up loans: the index value picked by the note's lookback, the new rate (rounded to the nearest 1/8 and held inside the caps and the margin floor), the new payment, and the dates of the two federal rate-change notices. It reads JSON files and writes nothing.

**This is a demo on made-up data. It is not legal or financial advice. It is not a servicing or disclosure system.** The payment rounding (half-up to the cent) and the tie rule for an exact eighth are declared conventions, not rules found in the note. The 20(d) estimate rule ("fifteen business days") is not checked. The index table is a file you supply; nothing is downloaded.

## Run it

```
python3 -B -m arm_reset_check [--json] FILE...
bash check
```

Each file is UTF-8 JSON, at most 200,000 bytes: `{"index_table": {...}, "loans": [...]}` with 1 to 100 loans, each with 1 to 60 changes in increasing date order. The first entry of `changes` is the first rate change of the loan. Rates and money are decimal strings and are computed with `decimal.Decimal`. Output is one line per finding, `<file>:<loan>:<change_date> <check-id> <severity>: <message>`, then one `summary` line per change, then a totals line. Exit 1 if any `error`, else 0; exit 2 with one `error:` line on stderr for invalid input.

Check ids: `index-lookback`, `rate-calc`, `payment-recast`, `notice-timing`. Stated figures (`stated`, `stated_bounds`, `notices`) are optional; an omitted figure is computed and printed, not compared, and an omitted `notices` block prints the notice windows as `info`.

## What it checks

- **index-lookback** (Form 3442 section 4(B)): the lookback date is the change date minus `lookback_days` (default 45). The Current Index is the table value with the latest date on or before it; a negative value counts as 0. A stated index date after the lookback date, or a stated index that differs, is an `error`.
- **rate-calc** (Form 3442 section 4(C)-(D), Plan Matrix): margin plus index is rounded to the nearest 0.125 with `tie_rule` (`warning` on an exact tie), then held inside the bounds. First change: initial rate minus the first cap (but not below the margin) up to initial rate plus the first cap. Later changes: prior rate plus or minus the periodic cap, never below the margin. Always at most initial rate plus the lifetime cap. Plans 4926 and 4927 have a first cap of 2, plans 4928 and 4929 a first cap of 5, all a periodic cap of 1 and a lifetime cap of 5; `custom` loans give their own. A stated rate that differs is an `error` (the message says when the rate was not rounded to the nearest 1/8, CFPB Supervisory Highlights Issue 30, or when a cap or the margin floor was skipped), and so are stated bounds that differ from the derived ones.
- **payment-recast** (Form 3442 section 4(C), (E)): payment = B x r / (1 - (1 + r) ^ -n), r = rate / 1200, B the balance at the change, n the months left, rounded half-up to the cent. A stated payment off by more than $0.01 is an `error`. The first adjusted payment must fall on the first payment date after the change date.
- **notice-timing** (12 CFR 1026.20(c), (d)): none for a term of 12 months or less. The 20(d) notice (first change only) goes out 210 to 240 days before the first new payment, or at consummation when that payment is within 210 days of it. A 20(c) notice goes out 60 to 120 days before the first new payment of each change whose payment differs, or 25 to 120 days when the interval is 1 or 2 months or the loan was originated before 2015-01-10 with a lookback under 45 days. An interval of 2 months gets a `warning` (treated as "every 60 days or more frequently" by convention). Not required: 20(c) for an early first change unless `rdz_d_estimate` is true, or when the payment did not change.

## Limits

- The balance at each change is an input; the tool does not build a balance history.
- Out of scope: interest-only and negative-amortization ARMs, rate carryover, index replacement, notice content and format beyond the dates, Regulation Z APR and TRID tests, and escrow.

## Sources

Form 3442, Selling Guide B2-1.4-02 and the Plan Matrix: https://selling-guide.fanniemae.com/sel/b2-1.4-02/adjustable-rate-mortgages-arms . 12 CFR 1026.20: https://www.ecfr.gov/current/title-12/chapter-X/part-1026/subpart-C/section-1026.20 . CFPB Supervisory Highlights Issue 30: https://files.consumerfinance.gov/f/documents/cfpb_supervisory-highlights_issue-30_2023-07.pdf .

## Contributing

Bug reports and sanitized loan fixtures are welcome. Open an [issue](https://github.com/bde-labs/arm-reset-check/issues) or start a [discussion](https://github.com/bde-labs/arm-reset-check/discussions). Run `bash check` from the repository root to verify all tests offline.
