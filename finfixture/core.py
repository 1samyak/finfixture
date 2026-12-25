"""Offline QA fixtures. Money is represented in integer minor units."""
import random
import re
from datetime import date, timedelta
from collections import defaultdict

VERSION = 1
CURRENCIES = {"INR": 2, "USD": 2, "EUR": 2, "JPY": 0}
MAX_ROWS = 100_000
MAX_AMOUNT = 10**15
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
FIELDS = {"id", "date", "kind", "amount_minor", "narrative", "ref"}
ROOT_FIELDS = {"version", "synthetic", "currency", "opening_minor", "expected_closing_minor", "postings"}


def _integer(n, *, positive=False):
    return type(n) is int and (0 < n <= MAX_AMOUNT if positive else abs(n) <= MAX_AMOUNT)


def _date(s):
    try:
        return isinstance(s, str) and date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def _identifier(s):
    return isinstance(s, str) and bool(IDENTIFIER.fullmatch(s))


def _validate_root(doc):
    if not isinstance(doc, dict) or set(doc) != ROOT_FIELDS:
        raise ValueError("fixture fields must match the version 1 schema")
    if type(doc["version"]) is not int or doc["version"] != VERSION or doc["synthetic"] is not True:
        raise ValueError("unsupported schema or missing synthetic marker")
    if not isinstance(doc["currency"], str) or doc["currency"] not in CURRENCIES:
        raise ValueError("unsupported currency")
    for key in ("opening_minor", "expected_closing_minor"):
        if not _integer(doc[key]):
            raise ValueError(f"invalid {key}")
    if not isinstance(doc["postings"], list) or len(doc["postings"]) > MAX_ROWS:
        raise ValueError("invalid postings list or row limit exceeded")


def _row_error(row):
    if not isinstance(row, dict) or set(row) != FIELDS:
        return "malformed_row"
    if row["id"] is not None and not _identifier(row["id"]):
        return "invalid_id"
    if not _date(row["date"]):
        return "invalid_date"
    if not _integer(row["amount_minor"], positive=True):
        return "invalid_amount"
    if not isinstance(row["narrative"], str) or len(row["narrative"]) > 120:
        return "invalid_narrative"
    if row["kind"] not in ("credit", "debit", "refund"):
        return "invalid_kind"
    if row["kind"] == "refund":
        if not _identifier(row["ref"]):
            return "invalid_ref"
    elif row["ref"] is not None:
        return "unexpected_ref"
    return None


def reconcile(doc):
    """Return deterministic diagnostics; exact ID replays never change balance.

    Review rows without IDs remain separate. Any hard error or missing ID
    makes balance provisional; never equate a matching total with clean data.
    """
    _validate_root(doc)
    balance = doc["opening_minor"]
    seen, accepted_by_id, refunds = {}, {}, defaultdict(int)
    issues, accepted, replays = [], [], 0
    last_date = None
    def issue(index, code, severity="error"):
        issues.append({"row": index, "code": code, "severity": severity})

    for i, row in enumerate(doc["postings"], 1):
        err = _row_error(row)
        if err:
            issue(i, err)
            continue
        rid = row["id"]
        if rid is not None and rid in seen:
            if seen[rid] == row:
                replays += 1
                continue
            issue(i, "conflicting_id")
            continue
        if rid is not None:
            seen[rid] = row.copy()
        if last_date is not None and row["date"] < last_date:
            issue(i, "out_of_order")
            continue
        if rid is None:
            issue(i, "missing_id_review", "review")
        if row["kind"] == "refund":
            ref = row["ref"]
            debit = accepted_by_id.get(ref)
            if debit is None or debit["kind"] != "debit":
                issue(i, "refund_without_prior_debit")
                continue
            if refunds[ref] + row["amount_minor"] > debit["amount_minor"]:
                issue(i, "refund_exceeds_debit")
                continue
            refunds[ref] += row["amount_minor"]
        delta = -row["amount_minor"] if row["kind"] == "debit" else row["amount_minor"]
        balance += delta
        last_date = row["date"]
        accepted.append({**row, "source_row": i, "delta_minor": delta, "balance_minor": balance})
        if rid is not None:
            accepted_by_id[rid] = row
    if balance != doc["expected_closing_minor"]:
        issue(None, "closing_mismatch")
    errors = sum(x["severity"] == "error" for x in issues)
    reviews = sum(x["severity"] == "review" for x in issues)
    status = "error" if errors else "review" if reviews else "ok"
    return {
        "version": VERSION, "currency": doc["currency"], "minor_scale": CURRENCIES[doc["currency"]],
        "status": status, "provisional": status != "ok",
        "input_count": len(doc["postings"]), "accepted_count": len(accepted), "replay_count": replays,
        "opening_minor": doc["opening_minor"], "closing_minor": balance,
        "net_minor": balance - doc["opening_minor"], "expected_closing_minor": doc["expected_closing_minor"],
        "issues": issues, "accepted": accepted,
    }


def _posting(rid, day, kind, amount, narrative, ref=None):
    return {"id": rid, "date": day, "kind": kind, "amount_minor": amount, "narrative": narrative, "ref": ref}


def example():
    """Three unique postings, one exact replay, distinct lookalike debit."""
    a = _posting("T1", "2026-01-01", "debit", 25_000, "Synthetic shop")
    b = _posting("T2", "2026-01-01", "debit", 25_000, "Synthetic shop")
    c = _posting("R1", "2026-01-02", "refund", 10_000, "Synthetic refund", "T1")
    return {"version": VERSION, "synthetic": True, "currency": "INR",
            "opening_minor": 500_000, "expected_closing_minor": 460_000,
            "postings": [a, a.copy(), b, c]}


def generate(seed=42, count=20, currency="INR", fault="none"):
    """Seeded, chronological fictional data with credits, debits and refunds.

    count is the number of original postings before fault injection. The
    independently accumulated expected closing is never adjusted for replays
    or hard faults. Missing-ID injection keeps the amount but flags review.
    """
    if type(seed) is not int or type(count) is not int or not 3 <= count <= 10_000:
        raise ValueError("count must be an integer from 3 to 10000; seed must be integer")
    if currency not in CURRENCIES:
        raise ValueError("unsupported currency")
    if fault not in ("none", "replay", "conflict", "missing-id", "orphan-refund", "over-refund", "closing"):
        raise ValueError("unsupported fault")
    rng = random.Random(seed)
    opening = 100_000
    total = opening
    rows = []
    refundable = []
    for i in range(count):
        rid = f"T{i+1}"
        day = (date(2026, 1, 1) + timedelta(days=i // 3)).isoformat()
        if i == 0 or (i > 2 and rng.randrange(4) == 0):
            kind = "debit"
        elif i == 1 or (refundable and rng.randrange(3) == 0):
            kind = "refund"
        else:
            kind = "credit"
        ref = None
        if kind == "refund":
            j = rng.randrange(len(refundable))
            ref, remain = refundable[j]
            amount = rng.randint(1, remain)
            if amount == remain:
                refundable.pop(j)
            else:
                refundable[j] = (ref, remain - amount)
        else:
            amount = rng.randint(100, 25_000)
            if kind == "debit":
                refundable.append((rid, amount))
        total += -amount if kind == "debit" else amount
        rows.append(_posting(rid, day, kind, amount, "Synthetic " + kind, ref))
    if fault == "replay":
        rows.insert(1, rows[0].copy())
    elif fault == "conflict":
        rows.insert(1, {**rows[0], "amount_minor": rows[0]["amount_minor"] + 1})
    elif fault == "missing-id":
        rows[-1] = {**rows[-1], "id": None}
    elif fault == "orphan-refund":
        rows[1] = {**rows[1], "ref": "NO_SUCH_ID"}
    elif fault == "over-refund":
        rows[1] = {**rows[1], "amount_minor": rows[0]["amount_minor"] + 1}
    elif fault == "closing":
        total += 1
    return {"version": VERSION, "synthetic": True, "currency": currency,
            "opening_minor": opening, "expected_closing_minor": total, "postings": rows}
