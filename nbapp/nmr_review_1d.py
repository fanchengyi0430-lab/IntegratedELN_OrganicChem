"""Review notebook spectra in the optional local NMR suite's worker process."""
import math


def analyze(data):
    """Pick the full processed trace. Keep the notebook viewer and table on the same axis."""
    import numpy as np
    from peak_tables import analyze_spectrum

    nucleus = data["nucleus"]
    if nucleus not in ("1H", "13C", "19F"):
        raise ValueError("1D review supports 1H, 13C and 19F acquisitions.")
    mhz = float(data["mhz"])
    solvent = str(data.get("solvent") or "").strip()
    reference = data.get("reference")
    correction = float(reference["correction"]) if reference else 0.
    if not math.isfinite(correction):
        raise ValueError("Check the solvent reference before reviewing this spectrum.")
    ppm = np.asarray(data["ppm"], dtype=float) + correction
    peaks, regions, audit = analyze_spectrum(
        ppm, data["real"], {"nucleus": nucleus, "solvent": solvent, "observation_mhz": mhz}
    )
    # Minor signals must remain inspectable. The suite's default normalization is
    # useful for screening, but the largest peak need not represent one proton.
    regions.extend(audit.pop("minor_signals"))
    regions.sort(key=lambda row: -row["center_ppm"])
    audit.pop("integration_scale")
    if not reference:
        audit["warnings"].append("Axis as processed. Check the chemical shift reference manually.")

    by_id = {line["line_id"]: line for line in peaks}
    cdcl3 = solvent.casefold() in ("cdcl3", "chloroform-d")
    impurities = data["impurities"] if nucleus == "1H" and cdcl3 else ()
    for region in regions:
        region.pop("integral_relative")
        members = [by_id[key] for key in region["line_ids"].split("|")]
        positions = [region["center_ppm"], *(line["ppm"] for line in members)]
        # Match both the multiplet centre and individual lines. This is a warning
        # about possible coincidence, never a reason to drop an observation.
        region["possible_impurities"] = sorted({
            name for shift, name in impurities if any(abs(p - shift) <= 0.03 for p in positions)
        })
    return dict(nucleus=nucleus, mhz=mhz, solvent=solvent, processing=data["processing"],
                reference=reference, points=len(ppm), peaks=peaks, regions=regions, audit=audit)
