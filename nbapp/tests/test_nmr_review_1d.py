"""Exercise the optional 1D worker and browser review using generated spectra."""
from array import array
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nbapp import nmr_review


def trace(nucleus="1H"):
    # Build a full-resolution spectrum in the format used by the notebook.
    size = 65536
    offset = 10 if nucleus == "1H" else 150
    step = (11 if nucleus == "1H" else 300) / size
    rng = random.Random(10)
    y = array("d", (rng.gauss(0, .001) for _ in range(size)))

    def add(center, weights, height):
        for i, weight in enumerate(weights):
            ppm = center + (i - (len(weights) - 1) / 2) * 7.2 / 500
            index = (offset - ppm) / step
            for k in range(round(index) - 60, round(index) + 61):
                y[k] += height * weight * math.exp(-0.5 * ((k - index) / 6) ** 2)

    if nucleus == "1H":
        add(7.25, [1], .65)
        add(3.63, [1, 3, 3, 1], .25)
        add(2.04, [1], .03)
        add(1.14, [1, 2, 1], .75)
        ref = dict(correction=.01, target=7.26, found=7.25, solvent="CDCl3")
    else:
        add(115 if nucleus == "13C" else -62, [1], .8)
        ref = None
    spec = SimpleNamespace(si=size, y=y, offset=offset, step=step, nucleus=nucleus, solvent="CDCl3",
                           sfo1={"1H": 500, "13C": 126, "19F": 470}[nucleus],
                           solvent_shift=lambda: ref, processing={"source": "topspin"})
    return nmr_review._spectrum_data(spec)


@unittest.skipUnless(nmr_review.capabilities()["one"], "Optional local 1D suite unavailable")
class Review1D(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.engine = nmr_review._job("1d", trace())

    def test_splitting_flags_and_no_implicit_proton_count(self):
        self.assertEqual(self.engine["module"], "peak_tables.py")
        self.assertEqual(self.data["points"], 65536)
        solvent, quartet, minor, triplet = self.data["regions"]
        self.assertAlmostEqual(solvent["center_ppm"], 7.26, places=3)
        self.assertIn("possible_solvent", solvent["flag"])
        self.assertEqual(minor["disposition"], "minor_or_unscaled")
        self.assertIn("EtOAc", minor["possible_impurities"])
        self.assertEqual(len(self.data["peaks"]), 9)
        for row, expected in ((quartet, "q"), (triplet, "t")):
            self.assertEqual(row["multiplicity"], expected)
            self.assertAlmostEqual(float(row["j_hz"]), 7.2, delta=.05)
            self.assertNotIn("integral_relative", row)
        self.assertAlmostEqual(triplet["integral_area"] / quartet["integral_area"], 1.5, delta=.03)
        self.assertNotIn("integration_scale", self.data["audit"])

    def test_unreferenced_nonproton_spectra(self):
        for nucleus, expected in (("13C", 115), ("19F", -62)):
            with self.subTest(nucleus=nucleus):
                data, _ = nmr_review._job("1d", trace(nucleus))
                self.assertIsNone(data["reference"])
                self.assertTrue(any("Axis as processed" in w for w in data["audit"]["warnings"]))
                region, = data["regions"]
                self.assertAlmostEqual(region["center_ppm"], expected, places=3)
                self.assertEqual(region["multiplicity"], "line")
                self.assertFalse(region["integral_area"])
                self.assertFalse(region["possible_impurities"])

    def test_reject_bad_axis(self):
        with self.assertRaisesRegex(ValueError, "descending"):
            nmr_review._job("1d", dict(trace(), step=-.01))

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_selection_and_copy(self):
        script = Path(__file__).with_name("nmr_review_1d.cjs")
        result = subprocess.run(["node", str(script)], input=json.dumps(self.data), capture_output=True,
                                encoding="utf-8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
