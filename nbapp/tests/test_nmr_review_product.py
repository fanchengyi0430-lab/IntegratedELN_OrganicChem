"""Synthetic checks only. Run with the app's local NMR suite, if installed."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nbapp import nmr_review, nmr_review_product


class Interpretation(unittest.TestCase):
    def test_failed_search_never_approved(self):
        baseline = dict(count_check={"blocked": False}, complete=True, timed_out_phase=None,
                        all_required_testable=True, dropped_options=[], partial_map=False,
                        unmapped_rows=[], not_observed=[], mapping_correlations=["R01"],
                        count_capped=False, count_cap=1000, problems=[], mapping_count=1,
                        record_to_atom={"C1": 1})
        for override in (dict(complete=False), dict(timed_out_phase="counting mappings"), dict(count_capped=True),
                         dict(all_required_testable=False), dict(partial_map=True), dict(mapping_correlations=[]),
                         dict(record_to_atom=None), dict(mapping_count=None), dict(dropped_options=["C2"])):
            with self.subTest(override=override):
                self.assertEqual(nmr_review_product._interpret({**baseline, **override}, []), "incomplete")


@unittest.skipUnless(nmr_review.capabilities()["product"], "Optional local NMR Structure suite unavailable")
class ProductReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root, python = nmr_review._installation()
        scripts = root / "skill" / "nmr-structure" / "scripts"
        if not (scripts / "viewer_demo.py").is_file():
            raise unittest.SkipTest("Synthetic NMR Structure demo unavailable")
        code = ("import sys,json; sys.path.insert(0,sys.argv[1]); from viewer_demo import example; "
                "print(json.dumps(example()[0]))")
        raw = subprocess.check_output([str(python), "-I", "-B", "-c", code, str(scripts)], timeout=20)
        cls.record = json.loads(raw)
        cls.meta = cls.record["verdict"]["structure"]

    def check_product(self, smiles, record=None):
        payload = dict(smiles=smiles, record=self.record if record is None else record)
        return nmr_review._job("verify", payload)[0]

    def test_numerical_overlay_and_witness_by_bond(self):
        # Pre-existing reaction map numbers are unrelated to this review.
        smiles = "[CH3:45]" + self.meta[1:]
        graph, _ = nmr_review._job("product", dict(smiles=smiles))
        self.assertEqual(graph["formula"], "C10H12O3")
        self.assertEqual([a["id"] for a in graph["atoms"]], list(range(1, 14)))
        self.assertTrue(all(0 <= a["x"] <= 1 and 0 <= a["y"] <= 1 for a in graph["atoms"]))
        self.assertEqual(graph["atoms"][0]["hydrogens"], 3)
        self.assertTrue(base64.b64decode(graph["png"].split(",")[1]).startswith(b"\x89PNG"))

        reviewed = self.check_product(smiles)
        self.assertEqual(reviewed["status"], "compatible")
        self.assertEqual(reviewed["mapping_count"], 1)
        rows = {item["id"]: item for item in reviewed["readings"]}
        self.assertEqual(rows["R15"]["ends"], "H2 → C4 or C6")
        self.assertEqual(rows["R15"]["peaks"][0]["f1_ppm"], 119.35)
        self.assertEqual([p["to"] for p in rows["R15"]["paths"] if p["fits"]], ["C4", "C6"])
        self.assertTrue(rows["R15"]["possible"])
        self.assertFalse(rows["R15"]["shared"])
        self.assertFalse(rows["R16"]["used"])
        self.assertFalse(rows["R16"]["possible"])
        bonds = {b["id"]: {b["a"], b["b"]} for b in graph["bonds"]}
        self.assertEqual([bonds[b] for b in rows["R08"]["shared"]], [{1, 2}])
        assignments = {row["id"]: row for row in reviewed["assignments"]}
        self.assertEqual(assignments["C9"]["atoms"], [1])
        self.assertEqual(assignments["C9"]["protons"], [dict(id="H9", shift_ppm=1.35)])
        self.assertFalse(assignments["O1"]["fixed"])
        self.assertEqual(assignments["O1"]["possible"], [3, 5, 11])

    def test_single_fitting_endpoint_preserves_the_alternative(self):
        record = deepcopy(self.record)
        record["correlations"][14]["to_options"] = ["C4", "C5"]
        review = self.check_product(self.meta, record)
        row = next(item for item in review["readings"] if item["id"] == "R15")
        self.assertEqual(row["ends"], "H2 → C4 or C5")
        self.assertEqual([(p["to"], p["bonds"], p["fits"]) for p in row["paths"]],
                         [("C4", 3, True), ("C5", 4, False)])
        self.assertEqual(row["shared"], row["possible"])
        self.assertEqual(len(row["shared"]), 2)

    def test_other_regioisomers_have_no_inherited_assignment(self):
        # The incoming record proposes the meta isomer and has accepted bond citations.
        for smiles in ("CCOC(=O)c1ccccc1OC", "CCOC(=O)c1ccc(OC)cc1"):
            with self.subTest(smiles=smiles):
                result = self.check_product(smiles)
                self.assertEqual(result["status"], "conflict")
                self.assertEqual(result["mapping_count"], 0)
                self.assertTrue(result["conflicts"])
                self.assertFalse(result["assignments"])
                self.assertFalse(any(r["possible"] for r in result["readings"]))

    def test_ignores_supplied_verdict_and_paths(self):
        record = deepcopy(self.record)
        record["verdict"].update(structure="CCO", atom_map={"record_to_atom": {"C1": 77}})
        record["bonds"][0]["reason"] = "<script>unsafe()</script>"
        result = self.check_product(self.meta, record)
        self.assertEqual(result["status"], "compatible")
        self.assertNotIn("unsafe()", json.dumps(result))

    def test_unobserved_and_invalid_rows(self):
        record = deepcopy(self.record)
        for peak in record["peaks"]:
            peak["status"] = "uncertain"
        result = self.check_product(self.meta, record)
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["assignments"])
        record["correlations"][0]["peak"] = "missing"
        with self.assertRaisesRegex(ValueError, "missing"):
            self.check_product(self.meta, record)
