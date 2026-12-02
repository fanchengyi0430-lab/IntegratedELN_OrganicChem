"""Draft and review a planned experiment without opening a notebook for writing."""
from collections import Counter
from contextlib import closing
import json
import math
import os
from pathlib import Path
import re
import sys

from . import chem, citation, planner, reference, server, store, structure, structure_files, yamlio
from .draft_identity import Resolver


def fields(value, allowed, where, nested=()):
    if not isinstance(value, dict):
        raise ValueError("%s must be a map." % where)
    for key, item in value.items():
        if key not in allowed.split():
            raise ValueError("%s: unknown key %r." % (where, key))
        if key not in nested:
            for part in item if isinstance(item, list) else [item]:
                if isinstance(part, dict) and part:
                    raise ValueError("%s.%s: unknown key %r." % (where, key, next(iter(part))))
    return dict(value)


def items(value, where):
    if not isinstance(value, list):
        raise ValueError("%s must be a list." % where)
    return value


def string(value, where, required=False):
    if not isinstance(value, str) or required and not value.strip():
        detail = " (unexpected key %r)" % next(iter(value)) if isinstance(value, dict) and value else ""
        raise ValueError("%s needs %stext%s." % (where, "non-empty " if required else "", detail))
    return value.strip()


def positive(value, where):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError("%s must be a positive finite number." % where)
    return value


def intake_file(data):
    plan = fields(data, "title type question scale materials legacy_id conditions procedure procedure_basis safety "
                        "refs flags arrow metric_kind metric runs", "intake", ("materials", "flags", "arrow", "runs"))
    for key in ("title", "question"):
        plan[key] = string(plan.get(key), key, True)
    positive(plan.get("scale"), "scale")
    plan.setdefault("type", "synthesis")
    if plan["type"] not in ("synthesis", "screening", "screening (isolation)"):
        raise ValueError("Choose synthesis, screening or screening (isolation) for type.")
    for key in ("legacy_id", "conditions", "safety", "procedure_basis", "metric_kind", "metric"):
        if key in plan:
            plan[key] = string(plan[key], key)
    if plan["type"] == "synthesis" and any(k in plan for k in ("metric_kind", "metric", "runs")):
        raise ValueError("Use metric_kind, metric and runs with a screening type.")
    if "procedure" in plan:
        proc = plan["procedure"]
        plan["procedure"] = [string(s, "procedure") for s in proc] if isinstance(proc, list) else string(proc, "procedure")
    for k, keys in (("flags", "tier text"), ("runs", "run variable")):
        cleaned = []
        for entry in items(plan.get(k, []), k):
            entry = fields(entry, keys, k)
            if k == "runs" and type(entry.get("run")) in (int, float):
                entry["run"] = str(entry["run"])
            cleaned.append({key: string(entry.get(key, ""), k + "." + key, key != "variable") for key in keys.split()})
        plan[k] = cleaned
    plan["refs"] = [string(s, "refs", True) for s in items(plan.get("refs", []), "refs")]
    if "arrow" in plan:
        fields(plan["arrow"], "above below", "arrow")
        structure.arrow_lines(plan["arrow"])
    roles = dict(reactant="R", agent="A", solvent="S", product="P")
    counts = Counter()
    rows = []
    for i, entry in enumerate(items(plan.get("materials"), "materials"), 1):
        row = fields(entry, "role name smiles cas formula mw equiv factor conc density density_basis assay note draw lookup",
                     "materials[%d]" % i)
        role = string(row.get("role"), "material role")
        role = row["role"] = roles.get(role, role)
        if role not in ("R", "A", "S", "P"):
            raise ValueError("materials[%d]: unknown role %r." % (i, role))
        counts[role] += 1
        mid = row["id"] = role + str(counts[role])
        for key in ("name", "smiles", "cas", "formula", "density_basis", "note"):
            if key in row:
                row[key] = string(row[key], mid + "." + key, key not in ("name", "note"))
        if not any(row.get(k) for k in ("name", "smiles", "cas")):
            raise ValueError(mid + ": supply a name, smiles or cas.")
        for key, allowed in (("draw", "A"), ("equiv", "RA"), ("factor", "P"), ("conc", "S")):
            if key in row and role not in allowed:
                raise ValueError(mid + ": " + key + " is only for " + allowed + " rows.")
        for key in ("draw", "lookup"):
            if key in row and type(row[key]) is not bool:
                raise ValueError(mid + "." + key + " must be true or false.")
        for key in ("mw", "equiv", "factor", "conc", "assay", "density"):
            if key in row:
                positive(row[key], mid + "." + key)
        if row.get("assay", 100) > 100:
            raise ValueError(mid + ": assay cannot exceed 100 wt%.")
        if "density" in row and not row.get("density_basis"):
            raise ValueError(mid + ": supply a density_basis for the density.")
        rows.append(row)
    if not any(r["role"] == "R" and r.get("equiv") == 1 for r in rows):
        raise ValueError("Give the limiting reactant (R) equiv: 1.")
    plan["materials"] = rows
    return plan


def references(case, values):
    entries = list(citation.reference_entries(case)) if values else []
    review = {}
    for value in values:
        try:
            doi = citation.normalize_doi(value)
        except reference.LookupError:
            if re.match(r"^(?:doi:|https?://(?:dx\\.)?doi\\.org/|10\\.\\d+/)", value, re.I):
                raise
            doi = None
        cached = None
        if doi:
            cached = citation.cached_citation(case.project.root, doi)
            if not cached:
                raise ValueError('Run cite "%s" first.' % doi)
        text = cached["citation"] if cached else value
        # A typed citation can identify an existing paper even when its wording differs.
        embedded = re.search(r"\\b10\\.\\d{4,9}/[^\\s?#\\\\]+", text, re.I)
        identifier = doi or (embedded.group().rstrip(".,;") if embedded else None)
        if identifier:
            number, known = citation.reference_number(case, identifier, entries=entries)
        else:
            number = next((n for n, t in entries if t == text), None)
            known = number is not None
            if not known:
                number = max((n for n, _ in entries), default=0) + 1
        if number in review:
            continue
        status = "already reference %d" % number if known else "new in this notebook"
        entry = dict(number=number, citation=text, status=status if cached else "typed, not fetched")
        if cached:
            entry["title"] = cached["title"]
        review[number] = entry
        entries.append((number, text))
    return list(review.values())


def reaction(plan, rows, notes):
    def warn(msg):
        notes.append(dict(level="warn", msg=msg))
    missing = [r["id"] for r in rows if r["role"] in ("R", "P") and not r.get("smiles")]
    reasons = []
    if missing:
        reasons.append("Missing structure for " + ", ".join(missing) + ".")
    if not any(r["role"] == "P" for r in rows):
        reasons.append("No product row.")
    if reasons:
        reason = " ".join(reasons)
        warn(reason)
        return None, reason
    sides = {role: [] for role in ("R", "A", "P")}
    above, solvents = [], []
    for r in rows:
        role, name = r["role"], r["name"] or r.get("formula", "")
        if role == "S":
            solvents.append(name)
        elif role == "A" and not r.get("draw"):
            eq = r.get("equiv")
            label = name
            if eq:
                ratio = (planner.number(float(format(eq * 100, ".15g"))) + " mol %" if eq < 0.2
                         else planner.number(eq) + " equiv")
                label += " (" + ratio + ")"
            above.append(label)
        elif r.get("smiles"):
            sides[role].append(r["smiles"])
        else:
            warn(r["id"] + ": draw requested but no structure is available.")
    arrow = plan.get("arrow")
    if arrow is None:
        below = [line for line in [", ".join(solvents), plan.get("conditions")] if line]
        arrow = {}
        for side, lines in (("above", above), ("below", below)):
            kept = []
            for line in lines:
                if len(kept) == 3 or len(line) > 60 or len(line.splitlines()) != 1:
                    warn("Arrow %s omitted %r. Supply arrow in the intake." % (side, line))
                else:
                    kept.append(line)
            arrow[side] = kept
    smiles = ">".join(".".join(mols) for mols in sides.values())
    return dict(smiles=smiles, arrow=arrow), ""


def build(case, data, app, provider, out=None, scheme=None, client=None):
    plan = intake_file(data)
    refs = references(case, plan["refs"])
    rid = case.next_id()
    notes = []
    if structure.REASON and provider == "pubchem":
        notes.append(dict(level="note", msg="Structure look-up needs the packaged runtime."))
    with closing(structure.ParserWorker()) as worker:
        resolver = Resolver(case, app, provider, worker, client)
        rows = plan["materials"]
        details = [resolver.resolve(row, notes) for row in rows]
        rec = planner.record(plan, rows, case.researcher() or app.user, case.layout.sample_hints())
        if refs:
            rec["refs"] = [r["number"] for r in refs]
            rec["sources"] = dict(refs={r["number"]: r["citation"] for r in refs})
        rxn, reason = reaction(plan, rows, notes)
        if rxn:
            rec["reaction"] = rxn
        # Exercise precisely the preparation and validation that new uses, entirely in memory.
        projected = case.creation_record(rid, rec)
        drafts = [dict(text=rxn["smiles"], entered_smiles=True)] if rxn else []
        assets = structure_files.prepare(case, rid, projected, drafts, rec["researcher"], worker=worker, notes=notes) if drafts else {}
        validation = case.validate(projected, rid, pending={case.layout.relative(p) for p in assets})
        notes = sorted(validation + notes, key=lambda n: n["level"] != "error")
        png = assets.get(case.layout.root / projected["scheme_image"]) if rxn else None
    materials = [dict(m, **d) for m, d in zip(rec["materials"], details)]
    text = " ".join([rec.get("conditions", ""), *rec.get("procedure", [])])
    hazards = chem.hazard_prompts(materials, text)
    vessels = list(chem.vessel_warnings(materials, text))
    save = 'new "%s" --file %s --by "<name>"' % (case.name, '"%s"' % out if out else "<record file>")
    errors = [n["msg"] for n in notes if n["level"] == "error"]
    review = dict(case=case.name, id=rid, materials=materials,
                  scheme=dict(arrow=rxn["arrow"] if rxn else None, path=str(scheme) if scheme and png else None, reason=reason),
                  references=refs, hazards=hazards, vessels=vessels, notes=notes,
                  lookup=dict(enabled=provider == "pubchem", sent=resolver.client.requests_sent - resolver.start_count, cached=resolver.cached),
                  next="Correct the intake: " + " ".join(errors) if errors else "Nothing was saved. Review, then run: " + save)
    return rec, review, png


def render(review):
    yield "%s · %s (planned)" % (review["case"], review["id"])
    yield "\nMaterials"
    for row in review["materials"]:
        def value(key):
            return planner.number(row[key]) if row.get(key) is not None else "—"
        yield "%s  %s | %s | MW %s | equiv %s | mmol %s | %s" % (
            row["id"], row["name"] or "(unnamed)", value("formula"), value("mw"), value("equiv"), value("mmol"), value("amount"))
        yield "  Structure: %s | Name: %s | Generated: %s" % (row["structure"], row["name_check"], row["generated"])
        for c in row["density_candidates"]:
            yield "  Density candidate (CID %s, %s): %s" % (c["cid"], c["source"], c["text"])
    yield "\nScheme"
    scheme = review["scheme"]
    if scheme["reason"]:
        yield scheme["reason"]
    else:
        for side in ("above", "below"):
            yield side.capitalize() + ": " + " / ".join(scheme["arrow"].get(side, []))
        yield scheme["path"] or "Preview prepared in memory."
    yield "\nReferences"
    for r in review["references"]:
        yield "[%d] %s (%s)" % (r["number"], r["citation"], r["status"])
        if r.get("title"):
            yield "  Title: " + r["title"]
    if not review["references"]:
        yield "None."
    yield "\nHazard prompts and vessel warnings"
    yield from ([p["text"] for p in review["hazards"]] + review["vessels"] or ["None."])
    yield "\nNotes"
    yield from (["%s: %s" % (n["level"], n["msg"]) for n in review["notes"]] or ["None."])
    lookup = review["lookup"]
    yield ("\nLook-up: {sent} requests sent, {cached} answered from the cache.".format(**lookup) if lookup["enabled"]
           else "\nLook-up is off: nothing was sent.")
    yield review["next"]


def output_paths(project, args):
    forbidden = {Path(project.root, name).resolve() for name in project.case_names()}
    used = {Path(args.file).resolve()}
    targets = []
    for flag in ("out", "scheme"):
        value = getattr(args, flag)
        target = Path(value).resolve() if value else None
        if target:
            parents = {*target.parents, *Path(os.path.abspath(value)).parents, target}
            if any(p in forbidden or (p / "_build/case.yaml").is_file() for p in parents):
                raise ValueError("--%s must point outside case folders." % flag)
            if target in used:
                raise ValueError("Use different files for the intake, --out and --scheme.")
            if not target.parent.is_dir():
                raise FileNotFoundError("Missing output folder: " + str(target.parent))
            if target.exists() and (not target.is_file() or target.stat().st_nlink > 1):
                raise ValueError("--%s must point to an ordinary, unshared file." % flag)
            used.add(target)
        targets.append(target)
    return targets


def write_outputs(outputs):
    # Both destinations have been checked. Roll back earlier writes if the second cannot be opened.
    backups = []
    try:
        for path, data in outputs:
            if path is None or data is None:
                continue
            before = path.read_bytes() if path.exists() else None
            with path.open("wb" if before is not None else "xb") as stream:
                backups.append((path, before))
                stream.write(data)
    except OSError:
        for path, before in reversed(backups):
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)
        raise


def command(project, args, read_file):
    try:
        case = project.case(args.case)
        plan = read_file(args.file, intake=True)
        out, scheme = output_paths(project, args)
        app = server.App(project.root)
        provider = getattr(args, "lookup", app.config["reference_lookup"])
        rec, review, png = build(case, plan, app, provider, out, scheme)
        errors = any(n["level"] == "error" for n in review["notes"])
        if not errors:
            record_text = (json.dumps(rec, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                           if out and out.suffix.lower() == ".json" else yamlio.dump(rec))
            write_outputs([(out, record_text.encode("utf8")), (scheme, png)])
        if args.json:
            print(json.dumps(dict(record=None if errors else rec, review=review), ensure_ascii=False))
        else:
            print("\n".join(render(review)), file=sys.stderr if errors else sys.stdout)
        return int(errors)
    except (store.StoreError, ValueError, OSError, yamlio.YAMLError, OverflowError) as exc:
        msg = str(exc)
        if args.json:
            print(json.dumps(dict(record=None, review=dict(notes=[dict(level="error", msg=msg)], next=msg))))
        else:
            print(msg, file=sys.stderr)
        return 3 if isinstance(exc, (store.NotFound, FileNotFoundError)) else 1
