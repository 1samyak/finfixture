"""CLI for reproducible synthetic bank fixtures."""
import argparse
import csv
import json
import sys
from pathlib import Path
from .core import generate, reconcile, example, CURRENCIES

CSV_FIELDS = ["source_row", "id", "date", "kind", "amount_minor", "narrative", "ref", "delta_minor", "balance_minor"]

def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate JSON key")
        result[k] = v
    return result

def _load(path):
    with Path(path).open("rb") as f:
        data = f.read(20_000_001)
    if len(data) > 20_000_000:
        raise ValueError("input exceeds 20 MB")
    return json.loads(data, object_pairs_hook=_unique)

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("example", help="print canonical INR example")
    g = sub.add_parser("generate", help="print synthetic JSON fixture")
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--count", type=int, default=20)
    g.add_argument("--currency", choices=list(CURRENCIES), default="INR")
    g.add_argument("--fault", choices=["none", "replay", "conflict", "missing-id", "orphan-refund", "over-refund", "closing"], default="none")
    c = sub.add_parser("check", help="reconcile a JSON fixture and print diagnostics")
    c.add_argument("file")
    x = sub.add_parser("csv", help="print accepted rows as CSV, only for clean fixtures")
    x.add_argument("file")
    args = p.parse_args(argv)
    try:
        if args.command == "example":
            result = example()
        elif args.command == "generate":
            result = generate(args.seed, args.count, args.currency, args.fault)
        else:
            result = reconcile(_load(args.file))
            code = {"ok": 0, "review": 3, "error": 2}[result["status"]]
            if args.command == "csv":
                if code:
                    print("CSV refused: run check for diagnostics", file=sys.stderr)
                    return code
                # Generated values are safe; reject spreadsheet formula-like
                # narrative rather than altering the fixture silently.
                if any(value.lstrip().startswith(("=", "+", "-", "@")) or
                       value.startswith(("\t", "\r", "\n"))
                       for row in result["accepted"]
                       for value in (row["narrative"], row["id"] or "", row["ref"] or "")):
                    print("CSV refused: unsafe narrative", file=sys.stderr)
                    return 2
                writer = csv.DictWriter(sys.stdout, fieldnames=CSV_FIELDS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(result["accepted"])
                return 0
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return code
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (ValueError, TypeError, OSError, UnicodeError) as exc:
        print(f"finfixture: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
