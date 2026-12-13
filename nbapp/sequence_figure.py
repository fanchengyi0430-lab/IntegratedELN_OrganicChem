"""In-memory main-line schemes for the Experiments page."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import re

from . import reaction_check, store, structure, structure_search


_cache = OrderedDict()
_CACHE_SIZE = 32


def digest(sequence, rows):
    """Version the arrangement and its member records, independent of index order."""
    if structure.REASON:
        return None
    stages = sequence["stages"]
    members = {rid for stage in stages for rid in stage}
    hashes = sorted((r["id"], r["hash"]) for r in rows if r["id"] in members)
    if not hashes:
        return None
    # Also invalidate figures cached by clients of the previous rendering rules.
    data = ["sequence-figure-v2", sequence["id"], sequence["title"], stages, hashes]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()[:24]


@dataclass
class _Step:
    record: dict
    entering: dict
    leaving: dict
    linked_from_previous: bool = False


def _read_step(case, row):
    rec, meta = case.read(row["id"])
    if meta["hash"] != row["hash"]:
        raise ValueError("Record changed since the sequence was indexed.")
    return _Step(rec, *structure_search.main_materials(rec))


def _linked_rows(producer, consumer):
    """Use the index's role/key relation, retaining row identity and record order."""
    reactants = {}
    for row in consumer.record.get("materials") or []:
        if structure_search.material_role(row) == "reactant":
            key = structure_search.material_key(consumer.record, row)
            if key and (key not in reactants or row is consumer.entering):
                reactants[key] = row
    first = None
    for row in producer.get("materials") or []:
        if structure_search.material_role(row) == "product":
            reactant = reactants.get(structure_search.material_key(producer, row))
            if reactant is consumer.entering:
                return row, reactant
            if reactant is not None and first is None:
                first = row, reactant
    return first


def _choose_step(case, candidates, following):
    if following is None:
        return _read_step(case, candidates[0]), None
    first_link = None
    for row in candidates:
        if not any(link["id"] == following.record["id"] for link in row["next"]):
            continue
        step = _read_step(case, row)
        link = _linked_rows(step.record, following)
        if link:
            step.leaving, reactant = link
            if reactant is following.entering:
                return step, reactant
            if first_link is None:
                first_link = step, reactant
    return first_link or (_read_step(case, candidates[0]), None)


def _main_line(case, stages):
    selected = []
    following = None
    for candidates in reversed(stages):
        if candidates:
            step, reactant = _choose_step(case, candidates, following)
            if reactant is not None:
                following.entering = reactant
                following.linked_from_previous = True
            selected.append(step)
            following = step
    return reversed(selected)


def _same_structure(left, right):
    if left == right:
        return True
    if any("|" in text or re.search("@[A-Z]", text) for text in (left, right)):
        # Extension blocks and non-tetrahedral tags are compared as written.
        return False
    chem = structure.Chem
    if chem.MolToSmiles(structure.molecule(left)) != chem.MolToSmiles(structure.molecule(right)):
        return False
    if "@" in left or "@" in right:
        # RDKit's standard writer discards allene stereo. The vendored comparison
        # retains its axial descriptor alongside the canonical isomeric SMILES.
        from .vendor.codex_organic_chem import structure_compare
        return (structure_compare.canonical(structure_compare.parse(left, keep_maps=True)) ==
                structure_compare.canonical(structure_compare.parse(right, keep_maps=True)))
    return True


def _clean(text):
    return re.sub(r"[\x00-\x1f\x7f\ud800-\udfff\ufffe\uffff]", "", text)


def _caption(rec, material, code):
    smiles = structure.material_smiles(rec, material)
    if structure.molecule(smiles) is None:
        smiles = None  # never draw the readable part of a SMILES the notebook rejects
    return dict(smiles=smiles, label=_clean(material.get("name") or ""), code=code)


def _shorten(items):
    text = ", ".join(items)
    if len(text) <= 70:
        return text, False
    parts = text.split(", ")
    kept = []
    size = len("…")
    for item in parts:
        size += len(item) + len(", ")
        if size > 70:
            break
        kept.append(item)
    return (", ".join([*kept, "…"]) if kept else parts[0][:69] + "…"), True


def _arrow(rec, entering):
    reaction = rec.get("reaction") or {}
    above, below = structure.arrow_lines(reaction.get("arrow") or {})
    above = [s for line in above if (s := _clean(line).strip())]
    below = [s for line in below if (s := _clean(line).strip())]
    conditions = {line.casefold() for line in above + below}
    names = []
    for material in rec.get("materials") or []:
        if material is not entering and structure_search.material_role(material) == "reactant":
            name = (_clean(str(material.get("name") or "")).strip()
                    or _clean(str(material.get("formula") or "")).strip() or "unnamed reactant")
            if name.casefold() not in conditions:
                names.append(name)
    label, cut_above = _shorten(names + above)
    sublabel, cut_below = _shorten(below)
    return dict(type="arrow", label=label, sublabel=sublabel), cut_above or cut_below


def _exp(rid):
    return "Exp %d" % store.expno(rid)


def _spec(case, sequence, rows):
    by_id = {r["id"]: r for r in rows}
    stages = [sorted((by_id[rid] for rid in stage if not by_id[rid]["computational"]), key=lambda r: r["n"])
              for stage in sequence["stages"]]
    omitted = {rid for stage in sequence["stages"] for rid in stage}
    missing, shortened, figure_rows = [], [], []
    previous_smiles = None
    count = 0
    for step in _main_line(case, stages):
        rec = step.record
        rid = rec["id"]
        omitted.discard(rid)
        entering = _caption(rec, step.entering, "")
        leaving = _caption(rec, step.leaving, _exp(rid))
        if not entering["smiles"] or not leaving["smiles"]:
            missing.append(rid)
            previous_smiles = None
            continue
        count += 1
        if count > 12:
            return None
        if not (step.linked_from_previous and previous_smiles and _same_structure(previous_smiles, entering["smiles"])):
            figure_rows.append({"items": [entering]})
        previous_smiles = leaving["smiles"]
        arrow, cut = _arrow(rec, step.entering)
        if cut:
            shortened.append(rid)
        figure_rows[-1]["items"].extend((arrow, leaving))
    if count < 2:
        return None
    omitted_label = "Not drawn"
    if any(len(stage) > 1 for stage in stages):
        omitted_label = "Where a stage has several experiments, one is chosen by number, not by the batch used. Not drawn"
    notes = [label + ": " + ", ".join(map(_exp, sorted(ids, key=store.expno))) + "."
             for label, ids in ((omitted_label, omitted), ("No structure", missing),
                                ("Arrow text shortened", shortened)) if ids]
    return dict(style_preset="acs", max_width=1100, rows=figure_rows, footnotes=notes)


def figure(case, sequence, rows):
    """Render on demand. Retry exceptions, including records edited during a read."""
    try:
        tag = digest(sequence, rows)
        if tag is None:
            return None
        with reaction_check._check_lock:
            if tag in _cache:
                _cache.move_to_end(tag)
                return _cache[tag]
            svg = None
            with structure.rdBase.BlockLogs():
                spec = _spec(case, sequence, rows)
                if spec:
                    from .vendor.codex_organic_chem import route_figure
                    result = route_figure.render_route_figure(spec)
                    if result["status"] in ("ok", "ok_with_warnings"):
                        svg = result["svg"]
            _cache[tag] = svg
            if len(_cache) > _CACHE_SIZE:
                _cache.popitem(last=False)
            return svg
    except Exception:
        return None
