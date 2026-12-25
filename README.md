# Finfixture

**Banking test data that can explain its own balance.**

A transaction import looks easy until the same debit arrives twice, two legitimate
debits look identical, and a refund points back to one of them. Finfixture gives
you reproducible, fictional transaction histories with a known closing balance
and a small offline checker. Use it when developing reconciliation, statement
import, or ledger ingestion code without handling anybody's real statements.

No accounts, API keys, runtime dependencies, or network calls. Python 3.11+.

## Quick start

From a checkout (no install needed):

```sh
python -m finfixture example > fixture.json
python -m finfixture check fixture.json
python -m finfixture csv fixture.json > postings.csv
```

For a local install, use `python -m pip install .` with setuptools and wheel
available. The installed command is `finfixture`. No package-registry
publication is implied.

## Try a real ingestion failure without real money

The canonical example starts at INR 5,000.00. Each JSON amount is an integer
number of paise, not rupees.

| Row | ID | Event | INR |
| --- | --- | --- | ---: |
| 1 | T1 | Shop debit | -250.00 |
| 2 | T1 | Exact replay | 0.00 |
| 3 | T2 | Same shop, day and amount, different ID | -250.00 |
| 4 | R1 | Partial refund referencing T1 | +100.00 |

Three accepted postings, one replay. Net -400.00, closing 4,600.00. Two distinct
IDs must not be deduplicated because a fuzzy match happens to look convincing.

Generate a repeatable test set:

```sh
python -m finfixture generate --seed 42 --count 100 --currency INR > clean.json
python -m finfixture generate --seed 42 --count 100 --fault conflict > broken.json
python -m finfixture check clean.json
python -m finfixture check broken.json  # exit 2
```

The same arguments produce the same fixture with the tested Python runtime.
The seed does not represent a real customer, account or bank.

| Fault | Expected status | What to check |
| --- | --- | --- |
| none | ok | Balance closes, reference chain valid |
| replay | ok | Exact ID replay has no effect |
| conflict | error | Same ID with changed payload flagged |
| missing-id | review | Candidate kept, balance provisional |
| orphan-refund | error | Refund cannot point to absent debit |
| over-refund | error | Aggregate refund can't exceed debit |
| closing | error | Expected balance doesn't reconcile |

Use `check` exit status 0 (ok), 2 (invalid/error) or 3 (human review). Do not
treat exit 3 as success. It prints JSON containing the accepted rows, source-row
indices, deltas, balance after each row, issues, and provisional flag. Rejected
rows remain in the original input; the resulting balance isn't certified.
An exact replay of a previously rejected row is also ignored; the original
error remains in the report.

The CSV command exports only clean accepted postings with source-row indices,
amounts and signed deltas. It refuses formula-like text in narrative and ID
fields; it is not a general-purpose spreadsheet sanitizer. Use a proper CSV
parser and keep the source JSON for audit.

## Version 1 format

One fictional account and currency per file:

- `version`: exactly 1; `synthetic`: exactly true.
- `currency`: INR, USD, EUR (2 minor digits), or JPY (0).
- `opening_minor`, `expected_closing_minor`: signed integer minor-unit balances.
- `postings`: ordered array. Each has `id` (ASCII letters/digits/underscore/dash,
  1–64 chars, or null for unidentified input), ISO date, `kind` (credit, debit,
  refund), positive integer `amount_minor`, short `narrative`, and `ref`
  (prior accepted debit ID for refunds, null otherwise).
- Posting order is authoritative, including same-day order. Dates must not
  move backwards among accepted postings. Exact replays may arrive later.
- A null ID is not guessed or hashed from narrative. Identical missing-ID rows
  remain distinct for human review. A non-null ID with conflicting payload
  is an error and does not replace the first.

JSON rejects unknown keys, duplicate object keys, floats, booleans as amounts,
and unsupported versions. CLI input capped at 20 MB and 100,000 rows. The
generator supports 3–10,000 original postings before injecting faults.

## Python usage

```python
from finfixture import generate, reconcile

fixture = generate(seed=7, count=50, fault="replay")
report = reconcile(fixture)
assert report["status"] == "ok"
assert report["replay_count"] == 1
assert report["opening_minor"] + report["net_minor"] == report["closing_minor"]
```

## Test and scope

```sh
python -m unittest discover -s tests -v
```

This is an offline v0.1 developer QA utility, not a bank ledger,
fraud detector or production reconciliation system. It models debit-linked
refunds, not chargebacks, FX, pending versus posted status, date corrections,
fees or arbitrary reversal semantics. The synthetic marker is an assertion
made by the input author, not a privacy detector. Never submit customer data.
No empirical claim about financial institutions, and no approval to use
real statements. JSON and CSV are supported; Parquet, multi-account fixtures,
additional fault combinations and third-party property-test integration are
possible future work.

Licensed under Apache-2.0. Contributions welcome, especially minimal synthetic
counterexamples that show a wrong balance or bad identity decision.
