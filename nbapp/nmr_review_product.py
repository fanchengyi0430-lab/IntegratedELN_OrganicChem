"""Read-only product and assignment jobs for the local NMR Structure environment."""
import base64
import math


def _molecule(smiles):
    from rdkit import Chem

    if not isinstance(smiles, str) or not smiles.strip() or len(smiles) > 4096:
        raise ValueError("Choose a notebook product with a valid SMILES.")
    options = Chem.SmilesParserParams()
    options.parseName = False
    options.allowCXSMILES = False
    mol = Chem.MolFromSmiles(smiles, options)
    if mol is None or not 1 <= mol.GetNumAtoms() <= 160:
        raise ValueError("Choose a valid product with 1 to 160 heavy atoms.")
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() <= 1:
            raise ValueError("Use a heavy-atom structure with implicit or bracket-count hydrogens.")
        # Number in notebook SMILES order, independently of any reaction atom maps.
        atom.SetAtomMapNum(atom.GetIdx() + 1)
    return mol


def product(data):
    """The overlay uses the exact transformation of the RDKit bitmap, in unit coordinates."""
    from rdkit.Chem import rdDepictor, rdMolDescriptors
    from rdkit.Chem.Draw import rdMolDraw2D

    mol = _molecule(data.get("smiles"))
    for atom in mol.GetAtoms():
        atom.SetProp("atomNote", str(atom.GetAtomMapNum()))
        atom.SetAtomMapNum(0)
    rdDepictor.Compute2DCoords(mol)
    width, height = 800, 480
    draw = rdMolDraw2D.MolDraw2DCairo(width, height)
    options = draw.drawOptions()
    options.includeMetadata = False
    options.annotationFontScale = 0.72
    options.padding = 0.09
    draw.DrawMolecule(mol)
    draw.FinishDrawing()
    png = "data:image/png;base64," + base64.b64encode(draw.GetDrawingText()).decode("ascii")
    atoms, bonds = [], []
    for atom in mol.GetAtoms():
        n = atom.GetIdx() + 1
        p = draw.GetDrawCoords(atom.GetIdx())
        atoms.append(dict(id=n, label=f"{atom.GetSymbol()}{n}", symbol=atom.GetSymbol(),
                          hydrogens=atom.GetTotalNumHs(), x=round(p.x / width, 6), y=round(p.y / height, 6)))
    for bond in mol.GetBonds():
        bonds.append(dict(id=bond.GetIdx() + 1, a=bond.GetBeginAtomIdx() + 1, b=bond.GetEndAtomIdx() + 1,
                          order=bond.GetBondTypeAsDouble()))
    return dict(smiles=data["smiles"], formula=rdMolDescriptors.CalcMolFormula(mol), png=png,
                width=width, height=height, atoms=atoms, bonds=bonds)


def _check_record(record):
    from record_inventory import multiplicity
    from record_structure import DEFAULT_RANGES
    from record_validate import require_integrity

    if not isinstance(record, dict) or not isinstance(record.get("meta"), dict):
        raise ValueError("Choose an NMR Structure evidence record in JSON format.")
    for key, maximum in (("correlations", 1200), ("peaks", 10000), ("protons", 400),
                         ("carbons", 160), ("heteroatoms", 160)):
        if not isinstance(record.get(key), list) or len(record[key]) > maximum:
            raise ValueError(f"Expected a {key} list with at most {maximum} rows.")
    require_integrity(record)
    if not record["correlations"] or not record["carbons"]:
        raise ValueError("This check needs carbon rows and observed 2D correlations.")
    if sum(map(multiplicity, record["carbons"])) + len(record["heteroatoms"]) > 160:
        raise ValueError("This check supports up to 160 heavy atoms, including equivalent sites.")
    for r in record["correlations"]:
        kind = str(r.get("experiment", "")).lower()
        if kind not in DEFAULT_RANGES:
            raise ValueError(f"{r['id']} needs HSQC, HMBC, COSY or DQF-COSY.")
        bounds = r.get("bond_range", DEFAULT_RANGES[kind])
        if not isinstance(bounds, list) or not bounds or any(type(n) is not int or n < 1 for n in bounds):
            raise ValueError(f"{r['id']} needs a list of positive integer bond distances.")
    for row in record["peaks"] + record["protons"]:
        for key in ("f1_ppm", "f2_ppm", "shift_ppm"):
            value = row.get(key)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError(f"{row['id']} needs a numeric {key}.")


def _interpret(result, warnings):
    """Only a complete, testable search can support a mapping or a conflict claim."""
    if result["count_check"]["blocked"]:
        warnings.extend(result["count_check"]["issues"])
        return "conflict"
    reasons = []
    if not result["complete"] or result["timed_out_phase"]:
        reasons.append("Search unfinished during " + (result["timed_out_phase"] or "mapping") + ".")
    if result["count_capped"]:
        reasons.append(f"The search exceeded the limit of {result['count_cap']} carbon mappings.")
    if not result["all_required_testable"] or result["dropped_options"]:
        reasons.append("Some readings or endpoint options could not be tested.")
    if result["partial_map"] or result["unmapped_rows"] or result["not_observed"]:
        reasons.append("Only a partial map is available.")
    if not result["mapping_correlations"]:
        reasons.append("No testable 2D reading was included.")
    if result["problems"]:
        reasons.extend(map(str, result["problems"]))
    if reasons:
        warnings.extend(reasons)
        return "incomplete"
    if result["mapping_count"] == 0:
        warnings.append("No assignment fits all included readings at their stated bond distances.")
        return "conflict"
    if not result["mapping_count"] or not result["record_to_atom"]:
        warnings.append("The search supplied no complete assignment.")
        return "incomplete"
    return "compatible"


def _assignments(record, result):
    from record_structure import atom_numbers

    carriers = result.get("proton_carriers") or {}
    attached = {}
    for h in record["protons"]:
        for parent in carriers.get(h["id"], []):
            attached.setdefault(parent, []).append(dict(id=h["id"], shift_ppm=h.get("shift_ppm")))
    rows = []
    for atom in record["carbons"] + record["heteroatoms"]:
        key = atom["id"]
        rows.append(dict(id=key, shift_ppm=atom.get("shift_ppm"),
                         atoms=list(atom_numbers(result["record_to_atom"][key])),
                         possible=result["possible_atoms"][key], fixed=key in result["fixed_assignments"],
                         protons=attached.get(key, [])))
    return rows


def _readings(record, mol, checked, included):
    from viewer_model import readings

    # Use only contact geometry. Source bond citations, viewer content and verdict
    # may refer to an entirely different proposal and must never be carried over.
    details = {r["id"]: r["paths"] for r in checked["correlations"]} if checked else {}
    rows = []
    for item in readings(record, mol, checked).values():
        used = item["id"] in included
        peaks = [{k: p.get(k) for k in ("id", "spectrum", "f2_ppm", "f1_ppm", "status")} for p in item["peaks"]]
        paths = [dict({k: path[k] for k in ("from", "to", "atoms", "bonds")}, fits=path["bonds"] in item["fits"])
                 for path in details.get(item["id"], [])] if used else []
        rows.append(dict(id=item["id"], experiment=item["experiment"], status=item["status"], used=used,
                         ends=item["ends"], peaks=peaks, paths=paths, allowed=item["allowed"], fits=item["fits"] if used else [],
                         possible=[b + 1 for b in item["possible"]] if used else [],
                         shared=[b + 1 for b in item["shared"]] if used else [], sites=item["sites"] if used else []))
    return rows


def verify(data):
    """Run a new carbon assignment search against the selected product, without a solver."""
    from rdkit import Chem
    from record_assign import assign
    from record_structure import explain_structure

    mol = _molecule(data.get("smiles"))
    record = data.get("record")
    try:
        _check_record(record)
        smiles = Chem.MolToSmiles(mol, canonical=False)
        result = assign(record, smiles, timeout=10.0, cap=1000, conflict_cap=8, conflict_timeout=1.5)
        warnings = []
        status = _interpret(result, warnings)
        included = set(result["mapping_correlations"] or [])
        checked, assignments = None, []
        if status == "compatible":
            # Keep original bond indices. Re-parsing the solver's canonical SMILES
            # would change their order relative to the notebook drawing.
            checked = explain_structure(record, smiles, result)
            checked["partial"] = bool(checked["unmapped_rows"] or checked["not_observed"])
            fitted = {r["id"] for r in checked["correlations"] if r["matching_lengths"]}
            if checked["partial"] or not included <= fitted:
                warnings.append("The example map could not reproduce every included observation.")
                checked, status = None, "incomplete"
            else:
                assignments = _assignments(record, result)
                if checked["strong_unexplained_peaks"]:
                    warnings.append("Strong unexplained peaks include " + ", ".join(checked["strong_unexplained_peaks"][:10]) + ".")
                if result["map_state_warnings"]:
                    keys = ", ".join(w["row"] for w in result["map_state_warnings"][:10])
                    warnings.append("Check recorded hybridization against the example assignment for " + keys + ".")
        if result["held_out_correlations"]:
            warnings.append("Readings held out of the fit include " + ", ".join(result["held_out_correlations"][:12]) + ".")
        if result["conflict_listing_capped"]:
            warnings.append("Additional conflicting combinations may exist.")
        contacts = _readings(record, mol, checked, included)
        if any(r["used"] and r["status"] == "unassigned" for r in contacts):
            warnings.append("The search included unassigned readings. Check their endpoint choices.")
        if any(r["used"] and any(p["f1_ppm"] is None or p["f2_ppm"] is None for p in r["peaks"]) for r in contacts):
            warnings.append("Some included observations lack one or both coordinates. Compare them against their spectra.")
        formulas = [f["formula"] for f in record["formula"] if f["status"] == "accepted"]
        if len(formulas) != 1:
            warnings.append("No unique accepted formula was available for comparison.")
        return dict(status=status, mapping_count=result["mapping_count"], mappings_found=result["mappings_found"],
                    complete=result["complete"] and status != "incomplete", count_capped=result["count_capped"],
                    warnings=warnings, conflicts=[d["rows"] for d in result["diagnostics"] if d.get("rows")],
                    assignments=assignments, readings=contacts, source_case=str(record["meta"].get("case") or ""),
                    formula=formulas[0] if len(formulas) == 1 else None)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("Malformed NMR Structure record. Check the atom, peak and correlation fields.") from exc
