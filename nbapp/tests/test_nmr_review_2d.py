"""Synthetic Bruker 2D review. No live data or network access."""
import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nbapp import nmr_review, nmr_review_2d


def synthetic_2d(folder, kind="hmbc"):
    """Two known correlations in a small noisy gradient or States acquisition."""
    import numpy as np

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    sequence = {"hmbc": "hmbcqf", "cosy": "cosygpqf", "hsqc": "hsqcph"}[kind]
    hsqc = kind == "hsqc"
    cosy = kind == "cosy"
    n1, n2 = 128, 256
    y_mhz, y_center, y_width = (400, 5, 10) if cosy else (100, 100, 200)
    peaks = [(7, 3, 1), (3, 7, .7), (7, 7, 2)] if cosy else [(7, 125, 1), (3, 50, .7)]
    y, x = np.arange(n1)[:, None], np.arange(n2)[None, :]
    z = np.zeros((n1 * (2 if hsqc else 1), n2), complex)
    for x_ppm, y_ppm, amplitude in peaks:
        frequency = (x_ppm - 5) / 10
        angle = 2 * np.pi * (y_ppm - y_center) / y_width * y
        direct = amplitude * np.exp(2j * np.pi * frequency * x - x / 80 - y / 40)
        if hsqc:
            z[0::2] += np.cos(angle) * direct
            z[1::2] += np.sin(angle) * direct
        else:
            z += np.exp(-1j * angle) * direct
    raw = z.view(np.float64)
    raw += np.random.default_rng(24).normal(0, .01, raw.shape)
    np.rint(raw * 1e5).astype("<i4").tofile(folder / "ser")

    def params(filename, **fields):
        body = "".join(f"##${key}= {value}\n" for key, value in fields.items())
        (folder / filename).write_text("##TITLE= synthetic\n" + body + "##END=\n", encoding="ascii")

    params("acqus", PULPROG=f"<{sequence}>", PARMODE=1, TD=2 * n2, AQ_mod=3, BYTORDA=0,
           DTYPA=0, GRPDLY=0, NUC1="<1H>", BF1=400, O1=2000, SFO1=400.002, SW_h=4000,
           SOLVENT="<CDCl3>")
    params("acqu2s", TD=len(z), FnMODE=4 if hsqc else 1, NUC1="<1H>" if cosy else "<13C>",
           BF1=y_mhz, SFO1=y_mhz * (1 + y_center / 1e6), O1=y_center * y_mhz, SW_h=y_width * y_mhz)


class InputChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "12"
        self.folder.mkdir()
        self.data = dict(folder=str(self.folder), acq="12", sample="demo")

    def test_incomplete_and_unlinked(self):
        with self.assertRaisesRegex(ValueError, "Missing acqus"):
            nmr_review_2d.analyze(self.data)
        for acq in ("", "11", "../12"):
            with self.subTest(acq=acq), self.assertRaisesRegex(ValueError, "linked"):
                nmr_review_2d.analyze(dict(self.data, acq=acq))

    def test_oversize_before_reading(self):
        with (self.folder / "acqus").open("wb") as out:
            out.truncate(1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "size limit"):
            nmr_review_2d.analyze(self.data)

    def test_stale_source_refused(self):
        for name in ("acqus", "acqu2s", "ser"):
            (self.folder / name).write_bytes(b"test")
        with patch.object(nmr_review_2d, "_process", return_value=None), \
                patch.object(nmr_review_2d, "_review",
                             side_effect=lambda _: (self.folder / "pulseprogram").write_bytes(b"changed")):
            with self.assertRaisesRegex(ValueError, "changed"):
                nmr_review_2d.analyze(self.data)

    def test_signed_map_orientation_and_transparency(self):
        try:
            import numpy as np
            from PIL import Image
        except ImportError:
            self.skipTest("Optional array and image libraries unavailable in test interpreter")
        plane = np.zeros((10, 12))
        plane[0, 0], plane[1, 0], plane[9, 11] = 100, -30, -100
        tile = nmr_review_2d._image(plane, np.arange(12)[::-1], np.arange(10)[::-1], 1, 0, 6, 5)
        img = Image.open(io.BytesIO(base64.b64decode(tile["png"]))).convert("RGBA")
        self.assertEqual(img.size, (6, 5))
        blue, red = img.getpixel((0, 4)), img.getpixel((5, 0))
        self.assertGreater(blue[2], blue[0])
        self.assertGreater(red[0], red[2])
        self.assertEqual(img.getpixel((0, 0))[3], 0)


@unittest.skipUnless(nmr_review.capabilities()["two"], "Optional NMR Structure suite unavailable")
class BrukerReview(unittest.TestCase):
    def make(self, kind):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve() / "42"
        try:
            synthetic_2d(folder, kind)
        except ImportError:
            # The notebook can be distributed without NumPy.
            _, python = nmr_review._installation()
            code = ("import sys; sys.path.insert(0,sys.argv[1]); "
                    "from test_nmr_review_2d import synthetic_2d; synthetic_2d(*sys.argv[2:])")
            subprocess.run([str(python), "-I", "-B", "-c", code, str(Path(__file__).resolve().parent),
                            str(folder), kind], timeout=30, check=True)
        return folder

    @staticmethod
    def run_review(folder):
        return nmr_review._job("2d", dict(folder=str(folder), acq="42", sample="demo"))[0]

    def test_transform_and_pick(self):
        for kind in ("hmbc", "hsqc", "cosy"):
            with self.subTest(kind=kind):
                folder = self.make(kind)
                old = {p.name: p.read_bytes() for p in folder.iterdir()}
                review = self.run_review(folder)
                self.assertEqual(old, {p.name: p.read_bytes() for p in folder.iterdir()})
                self.assertEqual(review["processing"]["files"]["ser"], hashlib.sha256(old["ser"]).hexdigest())
                self.assertEqual(review["kind"], kind)
                self.assertEqual(review["sample"], "demo")
                self.assertEqual(review["acq"], "42")
                self.assertEqual(review["f1"]["nucleus"], "1H" if kind == "cosy" else "13C")
                self.assertEqual(review["mode"], "phase-sensitive" if kind == "hsqc" else "magnitude")
                self.assertGreater(review["noise"], 0)
                self.assertTrue(review["warnings"])
                self.assertLessEqual(len(review["peaks"]), 150)
                self.assertLess(len(json.dumps(review, allow_nan=False)), 4 * 1024 * 1024)
                self.assertNotIn(str(folder), str(review))
                self.assertTrue(base64.b64decode(review["overview"]["png"]).startswith(b"\x89PNG"))
                expected = [(7, 3), (3, 7)] if kind == "cosy" else [(7, 125), (3, 50)]
                for x, y in expected:
                    peak = min(review["peaks"][:2], key=lambda p: abs(p["x"] - x))
                    self.assertAlmostEqual(peak["x"], x, delta=.02)
                    self.assertAlmostEqual(peak["y"], y, delta=.05)
                    self.assertGreaterEqual(peak["snr"], review["threshold"])
                    self.assertGreater(peak["local_noise"], 0)
                    tile = peak["tile"]
                    self.assertTrue(tile["xlo"] < x < tile["xhi"])
                    self.assertTrue(tile["ylo"] < y < tile["yhi"])
                    self.assertTrue(base64.b64decode(tile["png"]).startswith(b"\x89PNG"))
                if kind == "cosy":
                    self.assertTrue(any("diagonal" in flag for p in review["peaks"] for flag in p["flags"]))

    def test_bad_grid_and_unknown_sequence(self):
        folder = self.make("cosy")
        path = folder / "acqu2s"
        path.write_text(path.read_text().replace("TD= 128", "TD= 999999999"), encoding="ascii")
        with self.assertRaisesRegex(ValueError, "TD dimensions"):
            self.run_review(folder)
        path = folder / "acqus"
        path.write_text(path.read_text().replace("cosygpqf", "unsupported"), encoding="ascii")
        with self.assertRaisesRegex(ValueError, "supported"):
            self.run_review(folder)
