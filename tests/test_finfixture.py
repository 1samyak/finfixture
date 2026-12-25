import copy
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from finfixture import example, generate, reconcile


class BalanceTests(unittest.TestCase):
    def test_canonical(self):
        r = reconcile(example())
        self.assertEqual((r["accepted_count"], r["replay_count"], r["net_minor"], r["closing_minor"]),
                         (3, 1, -40_000, 460_000))
        self.assertEqual(r["status"], "ok")
        self.assertEqual([p["id"] for p in r["accepted"]], ["T1", "T2", "R1"])

    def test_conflict(self):
        doc = example()
        doc["postings"][1]["amount_minor"] += 1
        r = reconcile(doc)
        self.assertEqual(r["status"], "error")
        self.assertEqual(r["closing_minor"], 460_000)
        self.assertIn("conflicting_id", [i["code"] for i in r["issues"]])

    def test_no_id_lookalikes(self):
        doc = example()
        doc["postings"][1]["id"] = None
        doc["postings"][2]["id"] = None
        doc["expected_closing_minor"] -= 25_000
        r = reconcile(doc)
        self.assertEqual((r["accepted_count"], r["replay_count"], r["status"]), (4, 0, "review"))
        self.assertTrue(r["provisional"])
        self.assertEqual(r["closing_minor"], 435_000)
        self.assertEqual([i["code"] for i in r["issues"]], ["missing_id_review"] * 2)

    def test_aggregate_refund_ceiling(self):
        doc = example()
        doc["postings"].append({**doc["postings"][-1], "id": "R2", "amount_minor": 15_001})
        r = reconcile(doc)
        self.assertEqual(r["issues"][-1]["code"], "refund_exceeds_debit")

    def test_refund_exact_remaining(self):
        doc = example()
        doc["postings"].append({**doc["postings"][-1], "id": "R2", "amount_minor": 15_000})
        doc["expected_closing_minor"] += 15_000
        self.assertEqual(reconcile(doc)["status"], "ok")

    def test_refund_replay(self):
        doc = example()
        doc["postings"].append(doc["postings"][-1].copy())
        r = reconcile(doc)
        self.assertEqual((r["status"], r["replay_count"]), ("ok", 2))

    def test_order(self):
        doc = example()
        doc["postings"][-1]["date"] = "2025-12-31"
        self.assertIn("out_of_order", [i["code"] for i in reconcile(doc)["issues"]])

    def test_bad_row(self):
        for field, bad in [("date", "20260101"), ("amount_minor", True), ("amount_minor", 2.5),
                           ("amount_minor", 0), ("id", []), ("kind", "invalid"), ("ref", "T2"),
                           ("narrative", None)]:
            with self.subTest(field=field, bad=bad):
                doc = example()
                doc["postings"][0][field] = bad
                self.assertEqual(reconcile(doc)["status"], "error")

    def test_invalid_root(self):
        for key, bad in [("currency", "ZZZ"), ("version", True), ("synthetic", False),
                         ("opening_minor", 1.3), ("postings", "bad")]:
            with self.subTest(key=key):
                doc = example()
                doc[key] = bad
                with self.assertRaises(ValueError):
                    reconcile(doc)

    def test_does_not_mutate(self):
        doc = example()
        original = copy.deepcopy(doc)
        reconcile(doc)
        self.assertEqual(doc, original)


class GeneratorTests(unittest.TestCase):
    def test_seed_reproducibility_and_invariants(self):
        for seed in range(100):
            with self.subTest(seed=seed):
                original = generate(seed, 50)
                self.assertEqual(original, generate(seed, 50))
                r = reconcile(original)
                self.assertEqual(r["status"], "ok")
                self.assertEqual(r["accepted_count"], 50)
                self.assertEqual(sum(x["delta_minor"] for x in r["accepted"]), r["net_minor"])
                self.assertEqual(r["opening_minor"] + r["net_minor"], r["closing_minor"])
                self.assertEqual(reconcile(generate(seed, 50, fault="replay"))["closing_minor"], r["closing_minor"])

    def test_seed_difference(self):
        self.assertNotEqual(generate(1), generate(2))

    def test_faults(self):
        for fault, expected, code in [("replay", "ok", None), ("conflict", "error", "conflicting_id"),
                                     ("missing-id", "review", "missing_id_review"),
                                     ("orphan-refund", "error", "refund_without_prior_debit"),
                                     ("over-refund", "error", "refund_exceeds_debit"),
                                     ("closing", "error", "closing_mismatch")]:
            with self.subTest(fault=fault):
                result = reconcile(generate(42, fault=fault))
                self.assertEqual(result["status"], expected)
                if code:
                    self.assertIn(code, [i["code"] for i in result["issues"]])

    def test_jpy_scale(self):
        self.assertEqual(reconcile(generate(currency="JPY"))["minor_scale"], 0)

    def test_bad_generation(self):
        for kwargs in [{"count": 2}, {"count": 10001}, {"seed": True}, {"currency": "X"}, {"fault": "X"}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                generate(**kwargs)


class CLITests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "finfixture", *args], text=True, capture_output=True)

    def test_example_check_csv(self):
        out = self.run_cli("example")
        self.assertEqual(out.returncode, 0)
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "fixture.json"
            file.write_text(out.stdout)
            checked = self.run_cli("check", str(file))
            self.assertEqual(checked.returncode, 0)
            self.assertEqual(json.loads(checked.stdout)["closing_minor"], 460_000)
            exported = self.run_cli("csv", str(file))
            self.assertEqual(exported.returncode, 0)
            self.assertEqual(len(list(csv.DictReader(io.StringIO(exported.stdout)))), 3)

    def test_bad_imports(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "fixture.json"
            file.write_text('{"version":1,"version":2}')
            self.assertEqual(self.run_cli("check", str(file)).returncode, 2)
            file.write_text(json.dumps(generate(fault="missing-id")))
            self.assertEqual(self.run_cli("check", str(file)).returncode, 3)
            self.assertEqual(self.run_cli("csv", str(file)).returncode, 3)
            file.write_text(json.dumps(generate(fault="conflict")))
            self.assertEqual(self.run_cli("check", str(file)).returncode, 2)

    def test_csv_formula_refusal(self):
        doc = example()
        doc["postings"][2]["narrative"] = " =1+1"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fixture.json"
            p.write_text(json.dumps(doc))
            self.assertEqual(self.run_cli("csv", str(p)).returncode, 2)


if __name__ == "__main__":
    unittest.main()
