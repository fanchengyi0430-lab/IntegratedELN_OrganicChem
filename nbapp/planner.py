"""Build the planned record sent by the browser planner (static/plan.js)."""
import datetime
import math
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext


BENCH = {
    "synthesis": [
        ("Reagent lots", "Supplier, lot and purity of each reagent"),
        ("Actual start and end", "Date and time"),
        ("Additions and temperature", "Order and times; bath temperature; colour changes"),
        ("Reaction monitoring", "TLC eluent and Rf values; time"),
        ("Workup", "Quench and wash volumes; drying agent"),
        ("Purification", "Silica, eluent or gradient, product fractions"),
        ("Deviations from plan", "Anything that differed"),
    ],
    "screening": [
        ("Materials and lots", "Batches and lots of substrate, reagents and standard"),
        ("Addition order and setup", "Order, vial and closure, atmosphere, stirring"),
        ("Heating", "Block or bath temperature; actual start and stop"),
        ("Sampling for NMR", "Aliquot or whole sample, workup, NMR solvent"),
        ("Deviations from plan", "Anything that differed"),
    ],
}


def fixed(value, places):
    """Match Number.toFixed on the same binary floating-point input, including ties."""
    if not math.isfinite(value):
        raise ValueError("Calculated amount is out of range. Check the scale, units and ratios.")
    with localcontext() as ctx:
        ctx.rounding = ROUND_HALF_UP
        return format(Decimal.from_float(float(value)), ".%df" % places)


def number(value):
    return str(value).removesuffix(".0")


def material(row, scale):
    role = row["role"]
    m = {k: row[k] for k in ("id", "name", "formula", "mw", "cas", "smiles", "inchikey",
                             "pubchem_cid", "name_basis", "check_name", "density", "density_basis") if k in row}
    notes = []
    if role == "S":
        if "conc" in row:
            volume = scale / row["conc"]
            m["amount"] = (fixed(volume, 1 if volume >= 10 else 2) + " mL" if volume >= 1
                           else fixed(volume * 1000, 1) + " µL")
            notes.append(fixed(row["conc"], 3) + " M")
    else:
        factor = row.get("factor", 1) if role == "P" else row.get("equiv")
        if role in ("A", "R") and factor:
            m["equiv"] = factor
        if role == "R" and "density" in row:
            notes.append(number(row["density"]) + " g/mL")
        assay = row.get("assay", 100) if role == "R" else 100
        if assay < 100:
            m["assay"] = assay
            if "%" not in m["name"]:
                notes.append(number(assay) + " wt%")
        if factor:
            mmol = scale * factor
            if not math.isfinite(mmol):
                raise ValueError(row["id"] + ": calculated mmol is out of range.")
            with localcontext() as ctx:
                ctx.prec, ctx.rounding = 4, ROUND_HALF_UP
                m["mmol"] = float(+Decimal.from_float(float(mmol)))
            if row.get("mw"):
                mg = mmol * row["mw"] / (assay / 100)
                m["amount"] = fixed(mg / 1000, 3) + " g" if mg >= 1000 else fixed(mg, 1 if mg >= 1 else 2) + " mg"
                if role == "P":
                    m["amount"] += " theoretical"
                elif "density" in row:
                    ul = mg / row["density"]
                    m["amount"] += ", " + (fixed(ul / 1000, 2) + " mL" if ul >= 1000 else fixed(ul, 1) + " µL")
        if role == "P" and factor != 1 and not row.get("note"):
            notes.append(number(factor) + " mol per mol of limiting reagent")
    if row.get("note"):
        notes.append(row["note"])
    if notes:
        m["note"] = "; ".join(notes)
    return m


def record(intake, rows, researcher, hints, today=None):
    mats = [material(row, intake["scale"]) for row in rows]
    rec = {k: intake[k] for k in ("title", "question", "type", "conditions", "safety", "legacy_id") if intake.get(k)}
    rec.update(status="planned", planned=True, researcher=researcher, key_result="planned", materials=mats,
               started=str(today or datetime.date.today()) + " (planned)")
    procedure = intake.get("procedure", [])
    if isinstance(procedure, str):
        procedure = re.split(r"\n\s*\n", procedure)
    if any(procedure):
        rec["procedure"] = [re.sub(r"\s*\n\s*", " ", p).strip() for p in procedure if p.strip()]
        rec["procedure_basis"] = intake.get("procedure_basis") or "Planned."
    screening = rec["type"].startswith("screening")
    if screening:
        for k in ("metric", "metric_kind"):
            rec[k] = intake.get(k, "")
        if intake.get("runs"):
            rec["runs"] = [dict(r, result="") for r in intake["runs"]]
            rec["results_basis"] = "Planned; no results yet. Suggested NMR folders: " + hints["run"] + "."
        results = [("NMR samples", "Folders " + hints["run"] + "; 1H with the internal standard"),
                   ("Outcome", "Best run and what it shows")]
    else:
        product = next((m for m in mats if m["id"].startswith("P")), {})
        theory = "mmol theoretical"
        if product.get("mmol"):
            theory = fixed(product["mmol"], 3) + " " + theory
            if product.get("amount"):
                theory += " (" + product["amount"].removesuffix(" theoretical") + ")"
        results = [("Isolated mass and appearance", "mass, appearance"), ("Yield", "mmol isolated / " + theory),
                   ("NMR sample", "Suggested folder: " + hints["sample"] + "; 1H, 13C")]
    rec["bench"] = [dict(field=f, hint=h) for f, h in BENCH["screening" if screening else "synthesis"]]
    rec["result_fields"] = [dict(field=f, hint=h) for f, h in results]
    rec["flags"] = [dict(flag, id="new.%d" % i) for i, flag in enumerate(intake.get("flags", []), 1)]
    return rec
