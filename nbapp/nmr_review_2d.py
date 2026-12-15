"""Read one linked Bruker acquisition in the isolated NMR Structure worker.

The suite performs the Fourier processing. The display picks are local extrema,
not assigned correlations. No discovery, processed-file writing or donor search.
"""
import base64
import hashlib
import io
import math
from pathlib import Path


MAX_PEAKS = 150
THRESHOLD = 8
MIB = 1024 * 1024
INPUTS = ("acqus", "acqu2s", "ser", "nuslist", "pulseprogram")


def _inputs(folder):
    """Check even the optional children the Bruker reader can open."""
    stamps = {}
    for name in INPUTS:
        path = folder / name
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"Use the original {name} inside the linked 2D acquisition.")
        if not path.exists() and name in ("nuslist", "pulseprogram"):
            continue
        if not path.is_file():
            raise ValueError(f"Missing {name}. Select a complete Bruker 2D acquisition.")
        stat = path.stat()
        if ((not stat.st_size and name in ("acqus", "acqu2s", "ser"))
                or stat.st_size > (128 if name == "ser" else 1) * MIB):
            raise ValueError(f"The 2D input {name} is empty or exceeds the review size limit.")
        stamps[name] = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return stamps


def _digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(MIB), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _process(folder):
    import bruker_io
    import bruker_processing
    from process_dataset import process_experiment
    from varian_processing import processing_settings

    params = bruker_io.read_parameters(folder)
    if any(len(str(params.get(key, ""))) > 200 for key in ("PULPROG", "SOLVENT")):
        raise ValueError("Check the 2D pulse program and solvent parameters.")
    kind, reason = bruker_io.classify(params)
    if reason or kind not in {"hsqc", "hmbc", "cosy", "dqfcosy"}:
        raise ValueError((reason[:250] + ". " if reason else "") +
                         "Choose a Bruker HSQC, HMBC or COSY supported by NMR Structure.")
    # Bound allocations *before* the suite constructs a sampling schedule or FFT.
    indirect = params["acqu2s"]
    td, rows = params.get("TD"), indirect.get("TD")
    full = indirect.get("NusTD") if params.get("FnTYPE") == 2 else rows
    if (any(type(n) is not int for n in (td, rows, full)) or not 16 <= td <= 32768
            or not 4 <= rows <= full <= 8192 or td * rows > 16 * MIB):
        raise ValueError("Missing, invalid or oversized TD dimensions for local 2D review.")
    experiment = bruker_io.read_experiment(folder, params)
    grid = experiment.grid_size
    aperture = (grid + 1) // 2 if indirect["FnMODE"] == 3 else grid
    settings = processing_settings(experiment, recipes=bruker_processing.RECIPES, f1_size=aperture)
    n1, n2 = settings["f1_points"], settings["f2_points"]
    if kind == "hmbc":
        # Bruker's HMBC recipe also zero-fills to twice the complex direct length.
        n2 = max(n2, 1 << (td - 1).bit_length())
    if n1 * n2 > 16 * MIB or full * n2 > 8 * MIB:
        raise ValueError("The 2D transform exceeds the local review limit of 16 million grid points "
                         "or 8 million intermediate complex points.")
    return process_experiment(experiment, overrides={"f1_points": n1, "f2_points": n2})


def _image(data, x, y, noise, background, width, height):
    """Peak-preserving signed bins. Left and bottom edges are high ppm."""
    import numpy as np
    from PIL import Image

    def reduce_plane(op):
        plane = data
        for axis, limit in enumerate((height, width)):
            n = plane.shape[axis]
            if n > limit:
                plane = op.reduceat(plane, np.arange(limit) * n // limit, axis=axis)
        return plane

    high, low = reduce_plane(np.maximum), reduce_plane(np.minimum)
    plane = np.where(high >= -low, high, low)[::-1]
    strength = (np.abs(plane.astype(float)) - background) / noise
    # Four-bit levels, transparent below four global noise units. An image
    # may show weak/local-noise features that are absent from the pick list.
    level = np.clip(np.floor(np.log2(np.maximum(strength, 1))) - 1, 0, 7)
    index = np.where((plane < 0) & (level > 0), level + 7, level).astype("uint8")
    img = Image.fromarray(index)
    img.putpalette(bytes.fromhex("000000 bbdff1 8dc8e9 5fa8d5 3982ba 236497 154875 0a2b4b "
                                 "f8c9bc f09983 e2735e ce4d3b b62f27 8a1c1b 5d0a10"))
    buf = io.BytesIO()
    img.save(buf, "PNG", bits=4, transparency=0)
    return dict(xhi=float(x[0]), xlo=float(x[-1]), yhi=float(y[0]), ylo=float(y[-1]),
                png=base64.b64encode(buf.getvalue()).decode("ascii"))


def _candidates(spec, noise, background, homonuclear, warnings):
    import numpy as np
    from scipy.ndimage import maximum_filter

    x, y = spec.axes["f2"], spec.axes["f1"]
    n1, n2 = spec.data.shape
    # Half an acquired frequency interval on either side, at least one FFT bin.
    # Retain individual lobes, including COSY mirror partners and HMBC doublets.
    shape = spec.meta["acquired_shape"]
    rx, ry = max(1, round(n2 / shape[-1] / 2)), max(1, round(n1 / shape[0] / 2))
    dx, dy = float(x[0] - x[1]), float(y[0] - y[1])
    sigma = np.maximum(noise, spec.noise_sigma_f2.astype(float))
    magnitude = np.abs(spec.data)
    mask = (magnitude >= background + THRESHOLD * sigma)
    mask &= magnitude == maximum_filter(magnitude, size=(2 * ry + 1, 2 * rx + 1))
    del magnitude
    if mask.sum() > 100000:
        raise ValueError("Too many maxima for 2D review. Check the acquisition and noise level.")
    rows, cols = np.nonzero(mask)
    heights = np.abs(spec.data[rows, cols].astype(float))
    snr = (heights - background) / sigma[cols]
    diagonal = (np.abs(x[cols] - y[rows]) <= max(.025, 2 * dx * rx, 2 * dy * ry)) & homonuclear
    order = np.lexsort((-snr, diagonal))
    if len(order) > MAX_PEAKS:
        warnings.append(f"Showing {MAX_PEAKS} of {len(order)} maxima by signal-to-noise ratio, "
                        "with COSY diagonal signals last.")
    if not len(order):
        warnings.append("No maxima passed the noise threshold. Check the map and processing.")
    # A local image spans at least three acquired resolution elements each way.
    wx = min(n2, max(6 * rx, math.ceil((.15 if homonuclear else .40) / dx)))
    wy = min(n1, max(6 * ry, math.ceil((.15 if homonuclear else 2.5) / dy)))
    peaks = []
    for k in order[:MAX_PEAKS]:
        i, j = int(rows[k]), int(cols[k])
        flags = []
        if diagonal[k]:
            flags.append("On or near the COSY diagonal")
        if snr[k] < 12:
            flags.append("Near the detection threshold")
        if sigma[j] > 3 * noise:
            flags.append("High background in this F2 column")
        if min(i, n1 - 1 - i) < 2 * ry or min(j, n2 - 1 - j) < 2 * rx:
            flags.append("Near the sweep edge")
        if mask[max(i - 4 * ry, 0):i + 4 * ry + 1, max(j - 4 * rx, 0):j + 4 * rx + 1].sum() > 1:
            flags.append("Nearby maximum, possible overlap or splitting")
        if np.any((np.abs(rows - i) <= 2 * ry) & (np.abs(cols - j) <= 2 * wx)
                  & (heights > 20 * heights[k])):
            flags.append("Possible side lobe of a much stronger signal")
        sy, sx = slice(max(i - wy, 0), i + wy + 1), slice(max(j - wx, 0), j + wx + 1)
        tile = _image(spec.data[sy, sx], x[sx], y[sy], noise, background, 144, 112)
        peaks.append(dict(id=f"p{len(peaks) + 1}", x=float(x[j]), y=float(y[i]),
                          intensity=float(spec.data[i, j]), snr=float(snr[k]), flags=flags,
                          local_noise=float(sigma[j]), tile=tile))
    return peaks


def _review(spec):
    import numpy as np

    m = spec.meta
    x, y = spec.axes["f2"], spec.axes["f1"]
    if (spec.data.shape != (len(y), len(x)) or not np.isfinite(spec.data).all()
            or any(len(a) < 2 or not np.isfinite(a).all() or not (np.diff(a) < 0).all() for a in (x, y))):
        raise ValueError("The processed 2D spectrum needs finite data and descending ppm axes.")
    mode = m["settings"]["mode"]
    noise = float(m["noise"]["sigma"])
    background = float(m["noise"]["median"]) if mode == "magnitude" else 0.
    if (not math.isfinite(noise) or noise <= 0 or not math.isfinite(background)
            or not np.isfinite(spec.noise_sigma_f2).all()):
        raise ValueError("Cannot estimate 2D noise. Check the source and acquisition parameters.")
    warnings = [str(s)[:300] for s in m["warnings"]]
    homo = m["kind"] in ("cosy", "dqfcosy")
    warnings.append("Local maxima can be split lobes, overlap, solvent or artifacts. Check the "
                    "chemical shift references and inspect each region before assigning it.")
    if homo:
        warnings.append("A diagonal signal is not a cross-peak. Mirror partners can show the same correlation.")
    elif m["kind"] == "hmbc":
        warnings.append("Check for one-bond leakage before interpreting a maximum as a long-range correlation.")
    if mode == "magnitude":
        warnings.append("Magnitude processing does not retain polarity.")
    peaks = _candidates(spec, noise, background, homo, warnings)
    overview = _image(spec.data, x, y, noise, background, 800, 560)

    def axis(name, values):
        info = m["axes"][name]
        return dict(nucleus=info["nucleus"], mhz=float(info["frequency_mhz"]),
                    hi=float(values[0]), lo=float(values[-1]))

    # Omit local paths, raw parameter dictionaries, long sampling lists and
    # phase diagnostic windows from the portable review evidence.
    processing = {k: m[k] for k in ("reader", "reader_version", "seqfil", "solvent", "settings",
                  "axes", "acquired_shape", "shape", "digital_filter", "referencing", "noise",
                  "multiplicity_edited", "f2_carbon_coupled")}
    processing["phases"] = {k: v for k, v in m["phases"].items()
                            if k in ("decision", "reason", "sign_rule", "f1", "f2")}
    processing["sampling"] = {k: v for k, v in m["sampling"].items() if k != "indices"}
    processing["picking"] = ("Absolute local maxima, S/N ≥ 8 using the higher of global and "
                             "F2-column MAD noise. Magnitude S/N subtracts the global median. "
                             "Map shows signed binned extrema from 4 global noise units.")
    return dict(kind=m["kind"], f2=axis("f2", x), f1=axis("f1", y), mode=mode,
                noise=noise, threshold=THRESHOLD, warnings=warnings, peaks=peaks, overview=overview,
                processing=processing)


def analyze(data):
    """The caller resolves folder from the selected notebook experiment."""
    folder = Path(data["folder"])
    acq = str(data["acq"])
    if (not acq.isascii() or not acq.isdigit() or folder.name != acq or not folder.is_absolute()
            or folder.is_symlink() or not folder.is_dir() or folder.resolve() != folder):
        raise ValueError("Select a linked, numbered Bruker acquisition folder.")
    before = _inputs(folder)
    hashes = {name: _digest(folder / name) for name in before}
    result = _review(_process(folder))
    if before != _inputs(folder):
        raise ValueError("The 2D acquisition changed during analysis. Run the review again.")
    result.update(sample=data["sample"], acq=acq)
    result["processing"]["files"] = hashes
    return result
