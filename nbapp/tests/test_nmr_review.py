"""Checks that also run on a clean download without either optional NMR engine."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nbapp import nmr_review, server


class ReviewDistribution(unittest.TestCase):
    def test_missing_suite_preserves_the_notebook(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, NB_NMR_SUITE=str(Path(root) / "missing"), NB_NMR_PYTHON=""
        ):
            app = server.App(root)
            self.assertFalse(any(nmr_review.capabilities().values()))
            with self.assertRaisesRegex(ValueError, "NB_NMR_PYTHON"):
                nmr_review._job("product", {"smiles": "CCO"})
            self.assertEqual(app.project.case_names(), [])

    def test_product_comes_from_material_or_record(self):
        rec = {"materials": [{"id": "R1", "smiles": "C"}, {"id": "P1", "name": "Product"}],
               "smiles": {"P1": "CCO"}}
        self.assertEqual([x["smiles"] for x in nmr_review.products(rec)], ["CCO"])
        rec["materials"][1]["smiles"] = "CO"
        self.assertEqual([x["smiles"] for x in nmr_review.products(rec)], ["CO"])

    @unittest.skipUnless(shutil.which("node"), "Node unavailable")
    def test_bond_paths(self):
        subprocess.run(["node", str(Path(__file__).with_name("nmr_paths.cjs"))], check=True, timeout=20)
