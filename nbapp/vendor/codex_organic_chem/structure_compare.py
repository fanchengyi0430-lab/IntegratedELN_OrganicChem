"""Structure identity, stereochemistry and enumeration checks.

These functions exist to give *discriminating* feedback: an answer that is
wrong in a way a chemist would care about (wrong diastereomer, miscounted
isomers, a stereocentre left undefined) must produce a different result from a
right one. Parsing and canonicalising a structure the model already wrote
correctly carries no such information.

Everything here is graph-based RDKit. Stereo comparisons are done under an
explicit atom mapping and compare spatial arrangement, not CIP letters: a CIP
label can change when a substituent changes although nothing moved in space.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from .rdkit_tools import RDKIT_AVAILABLE

if RDKIT_AVAILABLE:  # pragma: no cover - exercised through tests
    from rdkit import Chem
    from rdkit.Chem import AllChem, rdCIPLabeler, rdMolDescriptors
    from rdkit.Chem.EnumerateStereoisomers import EnumerateStereoisomers, StereoEnumerationOptions
else:  # pragma: no cover
    Chem = None
    AllChem = None
    rdCIPLabeler = None
    rdMolDescriptors = None
    EnumerateStereoisomers = None
    StereoEnumerationOptions = None


class StructureError(ValueError):
    """Raised when an input structure cannot be parsed."""


MAX_MAPPINGS = 512
MAX_STEREOISOMERS = 1024
# Past this many symmetries of the bare graph (four tert-butyl groups on one
# carbon have 31104), stereo marks are judged by RDKit's own perception and
# canonical SMILES come from RDKit alone.
MAX_AUTOMORPHISMS = 1024


# --------------------------------------------------------------------------
# parsing helpers


_SMILES_ATOM_RE = re.compile(r"(\[[^\]]+\]|Br|Cl|[BCNOPSFIbcnops*])")


def _extract_raw_allene_tags(smiles: str) -> dict[int, str]:
    """Return ``{raw_atom_idx: 'CCW'|'CW'}`` for bracketed ``@...`` tokens in SMILES order."""
    core = smiles.strip().split()[0]
    tags: dict[int, str] = {}
    for idx, match in enumerate(_SMILES_ATOM_RE.finditer(core)):
        token = match.group(1)
        if not token.startswith("["):
            continue
        if "@@" in token:
            tags[idx] = "CW"
        elif "@" in token:
            tags[idx] = "CCW"
    return tags


def _end_cip_order(base_mol: Any, end_idx: int, allene_center_idx: int) -> tuple[list[tuple[str, int]], bool]:
    """Order the two non-allene substituents on ``end_idx`` by IUPAC 2013 CIP priority.

    Each substituent is represented as ``('atom', neighbor_idx)`` or ``('H', end_idx)``
    in SMILES appearance order. Returns ``([first_in_smiles, second_in_smiles], high_is_first)``
    when the two substituents are CIP-distinct, or ``([], False)`` when identical.
    """
    end_atom = base_mol.GetAtomWithIdx(end_idx)
    real_nbs = [n.GetIdx() for n in end_atom.GetNeighbors() if n.GetIdx() != allene_center_idx]
    n_h = end_atom.GetTotalNumHs()
    if len(real_nbs) + n_h != 2 or n_h == 2:
        return [], False
    if len(real_nbs) == 2:
        slots = [("atom", min(real_nbs)), ("atom", max(real_nbs))]
    else:
        nb = real_nbs[0]
        # In OpenSMILES, an implicit/bracket H stands at end_idx's own position in SMILES order.
        slots = [("atom", nb), ("H", end_idx)] if nb < end_idx else [("H", end_idx), ("atom", nb)]

    # Build a topological tetrahedral probe at end_idx to compare slots[0] vs slots[1].
    rw = Chem.RWMol(base_mol)
    rw.RemoveAllConformers()
    if rw.GetBondBetweenAtoms(end_idx, allene_center_idx) is not None:
        rw.RemoveBond(end_idx, allene_center_idx)
    rw.GetAtomWithIdx(allene_center_idx).SetNoImplicit(True)
    e_atom = rw.GetAtomWithIdx(end_idx)
    e_atom.SetAtomicNum(6)
    e_atom.SetFormalCharge(0)
    e_atom.SetNoImplicit(True)
    e_atom.SetNumExplicitHs(0)

    slot_indices: list[int] = []
    for kind, ref_idx in slots:
        if kind == "atom":
            slot_indices.append(ref_idx)
        else:
            h_atom = Chem.Atom(1)
            h_idx = rw.AddAtom(h_atom)
            rw.AddBond(end_idx, h_idx, Chem.BondType.SINGLE)
            slot_indices.append(h_idx)

    hi = Chem.Atom(118)
    hi.SetNoImplicit(True)
    lo = Chem.Atom(0)
    lo.SetNoImplicit(True)
    hi_idx = rw.AddAtom(hi)
    lo_idx = rw.AddAtom(lo)
    rw.AddBond(end_idx, hi_idx, Chem.BondType.SINGLE)
    rw.AddBond(end_idx, lo_idx, Chem.BondType.SINGLE)
    rw.GetAtomWithIdx(end_idx).SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CW)
    probe = rw.GetMol()
    try:
        Chem.SanitizeMol(probe)
        rdCIPLabeler.AssignCIPLabels(probe)
    except Exception:
        return [], False
    p_end = probe.GetAtomWithIdx(end_idx)
    if not p_end.HasProp("_CIPCode"):
        return [], False
    cip = p_end.GetProp("_CIPCode")
    bond_nbs = [b.GetOtherAtomIdx(end_idx) for b in p_end.GetBonds()]
    parity = _permutation_parity(bond_nbs, [lo_idx, hi_idx, slot_indices[0], slot_indices[1]])
    first_wins = cip in {"S", "s"}
    if parity == 1:
        first_wins = not first_wins
    return slots, first_wins


def _stereogenic_allenes(mol: Any) -> list[tuple[int, int, int, bool, bool]]:
    """Return ``(center_idx, left_idx, right_idx, left_first_wins, right_first_wins)`` for chiral allenes."""
    ring_info = mol.GetRingInfo()
    small_ring_atoms = {idx for ring in ring_info.AtomRings() if len(ring) < 8 for idx in ring}
    found: list[tuple[int, int, int, bool, bool]] = []
    for atom in mol.GetAtoms():
        c_idx = atom.GetIdx()
        if atom.GetAtomicNum() != 6 or atom.GetDegree() != 2 or c_idx in small_ring_atoms:
            continue
        bonds = list(atom.GetBonds())
        if not all(b.GetBondType() == Chem.BondType.DOUBLE for b in bonds):
            continue
        ends = sorted(b.GetOtherAtomIdx(c_idx) for b in bonds)
        left_idx, right_idx = ends[0], ends[1]
        if mol.GetAtomWithIdx(left_idx).GetAtomicNum() != 6 or mol.GetAtomWithIdx(right_idx).GetAtomicNum() != 6:
            continue
        left_slots, left_first = _end_cip_order(mol, left_idx, c_idx)
        if not left_slots:
            continue
        right_slots, right_first = _end_cip_order(mol, right_idx, c_idx)
        if not right_slots:
            continue
        found.append((c_idx, left_idx, right_idx, left_first, right_first))
    return found


# --------------------------------------------------------------------------
# stereo marks: which are real, and SMILES that keep them
#
# RDKit's default ("legacy") stereo perception judges centres by atom ranks
# computed for the whole molecule. Where constitutionally equivalent atoms are
# told apart only by their configuration it gets two things wrong: a centre of
# perhydrotriphenylene set on its own is dropped as "not a stereocentre" (so
# the review page could not set R/S there), and the writer emits all-trans
# RRRRRR as the SMILES of SSSSSS, which gave the two enantiomers one canonical
# SMILES. Here a mark is dropped only when a symmetry of the molecule maps the
# structure with that mark inverted back onto itself, and every SMILES written
# is read back before it is used.


def _tetrahedral(atom: Any) -> bool:
    return atom.GetChiralTag() in _tetrahedral_tags()


def _clockwise(atom: Any) -> bool:
    return atom.GetChiralTag() == Chem.ChiralType.CHI_TETRAHEDRAL_CW


def _bond_neighbours(atom: Any) -> list[int]:
    """Neighbours in the order a chiral tag refers to."""
    idx = atom.GetIdx()
    return [bond.GetOtherAtomIdx(idx) for bond in atom.GetBonds()]


def _defined_double_bond(bond: Any) -> bool:
    return (
        bond.GetBondType() == Chem.BondType.DOUBLE
        and _stereo_bond_cis(bond) is not None
        and len(list(bond.GetStereoAtoms())) == 2
    )


def _cis_between(bond: Any, near_begin: int, near_end: int) -> bool | None:
    """Are two substituents, one on each end, cis across a defined double bond?"""
    cis = _stereo_bond_cis(bond)
    ref = list(bond.GetStereoAtoms())
    if cis is None or len(ref) != 2:
        return None
    return cis ^ (near_begin != ref[0]) ^ (near_end != ref[1])


def _handedness(atom: Any, index: list[int] | None = None) -> bool:
    """A centre's tag read against the indices of its neighbours.

    ``index`` renames the neighbours, e.g. atoms of a copy onto the original,
    so the same centre in two numberings gives the same value.
    """
    neighbours = _bond_neighbours(atom)
    if index is not None:
        neighbours = [index[n] for n in neighbours]
    swaps = sum(1 for i, a in enumerate(neighbours) for b in neighbours[i + 1:] if a > b)
    return _clockwise(atom) != bool(swaps % 2)


_AUTOMORPHISMS: dict[tuple, tuple[tuple[int, ...], ...] | None] = {}


def _automorphisms(mol: Any) -> tuple[tuple[int, ...], ...] | None:
    """Symmetries of the bare graph (stereo ignored), or None if there are too many."""
    key = (
        tuple(
            (a.GetAtomicNum(), a.GetFormalCharge(), a.GetIsotope(), a.GetNumRadicalElectrons())
            for a in mol.GetAtoms()
        ),
        tuple((b.GetBeginAtomIdx(), b.GetEndAtomIdx(), str(b.GetBondType())) for b in mol.GetBonds()),
    )
    if key not in _AUTOMORPHISMS:
        matches = mol.GetSubstructMatches(
            mol, uniquify=False, useChirality=False, maxMatches=MAX_AUTOMORPHISMS + 1
        )
        if len(_AUTOMORPHISMS) > 512:
            _AUTOMORPHISMS.clear()
        _AUTOMORPHISMS[key] = None if len(matches) > MAX_AUTOMORPHISMS else tuple(matches)
    return _AUTOMORPHISMS[key]


class _StereoView:
    """The configuration of a molecule in plain lists, for testing symmetries."""

    def __init__(self, mol: Any) -> None:
        self.mol = mol
        atoms = list(mol.GetAtoms())
        self.neighbours = [_bond_neighbours(a) for a in atoms]
        self.clockwise = [_clockwise(a) for a in atoms]
        self.centres = {a.GetIdx() for a in atoms if _tetrahedral(a)}
        self.bonds = [
            b
            for b in mol.GetBonds()
            if _defined_double_bond(b) and b.GetBeginAtom().GetDegree() > 1 and b.GetEndAtom().GetDegree() > 1
        ]
        # labels a symmetry must keep besides the configuration
        self.marks = [
            (a.GetAtomMapNum(), a.GetProp("_CodexAlleneCIP") if a.HasProp("_CodexAlleneCIP") else "")
            for a in atoms
        ]
        self.marked = [(i, mark) for i, mark in enumerate(self.marks) if mark != (0, "")]

    def _carried(self, sigma: tuple[int, ...], t: int) -> bool:
        """Does ``sigma`` carry the configuration at ``t`` onto the one at ``sigma[t]``?"""
        u = sigma[t]
        parity = _permutation_parity(self.neighbours[u], [sigma[n] for n in self.neighbours[t]])
        return (self.clockwise[t] != bool(parity)) == self.clockwise[u]

    def _bond_carried(self, sigma: tuple[int, ...], bond: Any) -> tuple[int, bool | None]:
        b, e = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        image = self.mol.GetBondBetweenAtoms(sigma[b], sigma[e])
        ref = list(bond.GetStereoAtoms())
        if image.GetBeginAtomIdx() == sigma[b]:
            cis = _cis_between(image, sigma[ref[0]], sigma[ref[1]])
        else:
            cis = _cis_between(image, sigma[ref[1]], sigma[ref[0]])
        return image.GetIdx(), None if cis is None else cis == _stereo_bond_cis(bond)

    def maps_onto(self, sigma: tuple[int, ...], *, flipped_atom: int = -1, flipped_bond: int = -1) -> bool:
        """Does ``sigma`` map the molecule onto itself with exactly the given
        element inverted (or onto itself unchanged, when none is given)?"""
        for t in self.centres:
            u = sigma[t]
            if u not in self.centres or self._carried(sigma, t) == (u == flipped_atom):
                return False
        for bond in self.bonds:
            image, same = self._bond_carried(sigma, bond)
            if same is None or same == (image == flipped_bond):
                return False
        return all(self.marks[sigma[i]] == mark for i, mark in self.marked)

    def key(self, order: list[int]) -> tuple:
        """The configuration read in the atom order ``order`` (new index -> atom)."""
        position = [0] * len(order)
        for k, atom in enumerate(order):
            position[atom] = k
        centres = []
        for atom in order:
            if atom in self.centres:
                ranked = [position[n] for n in self.neighbours[atom]]
                swaps = sum(1 for i, a in enumerate(ranked) for b in ranked[i + 1:] if a > b)
                centres.append(2 if self.clockwise[atom] != bool(swaps % 2) else 1)
            else:
                centres.append(0)
        bonds = []
        for bond in self.bonds:
            b, e = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
            near_b = min((n for n in self.neighbours[b] if n != e), key=position.__getitem__)
            near_e = min((n for n in self.neighbours[e] if n != b), key=position.__getitem__)
            ends = sorted((position[b], position[e]))
            bonds.append((ends[0], ends[1], bool(_cis_between(bond, near_b, near_e))))
        marks = tuple(self.marks[atom] for atom in order) if self.marked else ()
        return tuple(centres), tuple(sorted(bonds)), marks


def _chemically_possible(mol: Any) -> tuple[set[int], set[int]]:
    """Atoms and double bonds that could carry stereo if no two groups were alike.

    RDKit's rules decide (sp2 atoms, amine nitrogen, small rings); its symmetry
    test is taken out of play by giving every heavy atom its own label, because
    symmetry is judged exactly in :func:`clean_stereo`.
    """
    probe = Chem.Mol(mol)
    for atom in probe.GetAtoms():
        if atom.GetAtomicNum() > 1:
            atom.SetIsotope(1000 + atom.GetIdx())
    atoms: set[int] = set()
    bonds: set[int] = set()
    for info in Chem.FindPotentialStereo(probe, cleanIt=False):
        if info.type == Chem.StereoType.Atom_Tetrahedral:
            atoms.add(info.centeredOn)
        elif info.type == Chem.StereoType.Bond_Double:
            bonds.add(info.centeredOn)
    return atoms, bonds


def _drop_centre(atom: Any) -> None:
    atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    if atom.HasProp("_CIPCode"):
        atom.ClearProp("_CIPCode")


def _drop_double_bond(bond: Any) -> None:
    bond.SetStereo(Chem.BondStereo.STEREONONE)
    if bond.HasProp("_CIPCode"):
        bond.ClearProp("_CIPCode")
    # directions on the single bonds around it would bring the geometry back
    # the next time RDKit perceives stereo; keep those another double bond uses
    for end in (bond.GetBeginAtom(), bond.GetEndAtom()):
        for single in end.GetBonds():
            if single.GetBondDir() in (Chem.BondDir.ENDUPRIGHT, Chem.BondDir.ENDDOWNRIGHT):
                far = single.GetOtherAtom(end)
                if not any(_defined_double_bond(b) for b in far.GetBonds()):
                    single.SetBondDir(Chem.BondDir.NONE)


def _keep_rdkit_verdict(mol: Any) -> None:
    """Fallback for very symmetric graphs: keep what RDKit's newer perception
    calls a defined stereo element."""
    kept = {
        (info.type == Chem.StereoType.Atom_Tetrahedral, info.centeredOn)
        for info in Chem.FindPotentialStereo(Chem.Mol(mol), cleanIt=False)
        if info.specified == Chem.StereoSpecified.Specified
    }
    for atom in mol.GetAtoms():
        if _tetrahedral(atom) and (True, atom.GetIdx()) not in kept:
            _drop_centre(atom)
    for bond in mol.GetBonds():
        if _defined_double_bond(bond) and (False, bond.GetIdx()) not in kept:
            _drop_double_bond(bond)


def clean_stereo(mol: Any) -> Any:
    """Drop the stereo marks of ``mol`` that define nothing; in place, returns ``mol``.

    A tetrahedral centre or double bond keeps its mark when it can carry stereo
    at all and no symmetry of the molecule that keeps every other mark maps the
    structure with this one inverted back onto itself. The methyls of
    ``C[C@H](C)O`` make its mark meaningless; C3 of (2R,4R)-pentane-2,3,4-triol
    is no centre while C2 and C4 match; one centre of perhydrotriphenylene set
    on its own is a centre, which RDKit's default perception gets wrong.
    """
    if not any(_tetrahedral(a) for a in mol.GetAtoms()) and not any(
        _defined_double_bond(b) for b in mol.GetBonds()
    ):
        return mol
    try:
        possible_atoms, possible_bonds = _chemically_possible(mol)
    except Exception:  # pragma: no cover - RDKit cannot analyse this structure
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        return mol
    for atom in mol.GetAtoms():
        if _tetrahedral(atom) and atom.GetIdx() not in possible_atoms:
            _drop_centre(atom)
    for bond in mol.GetBonds():
        if _defined_double_bond(bond) and bond.GetIdx() not in possible_bonds:
            _drop_double_bond(bond)
    automorphisms = _automorphisms(mol)
    if automorphisms is None:
        _keep_rdkit_verdict(mol)
        return mol
    identity = tuple(range(mol.GetNumAtoms()))
    moves = [sigma for sigma in automorphisms if sigma != identity]
    while moves:
        view = _StereoView(mol)
        idle_atoms = [idx for idx in view.centres if any(view.maps_onto(s, flipped_atom=idx) for s in moves)]
        idle_bonds = [b for b in view.bonds if any(view.maps_onto(s, flipped_bond=b.GetIdx()) for s in moves)]
        if not idle_atoms and not idle_bonds:
            break
        # Marks that each define nothing while the others stand need not do so
        # together, so they go one at a time. The first in canonical order goes
        # first, so every numbering of the molecule ends with the same marks.
        order = _canonical_order(mol) or list(identity)
        position = {atom: k for k, atom in enumerate(order)}
        first = min(
            [(position[idx], 0, idx) for idx in idle_atoms]
            + [
                (min(position[b.GetBeginAtomIdx()], position[b.GetEndAtomIdx()]), 1, b.GetIdx())
                for b in idle_bonds
            ]
        )
        if first[1] == 0:
            _drop_centre(mol.GetAtomWithIdx(first[2]))
        else:
            _drop_double_bond(mol.GetBondWithIdx(first[2]))
    return mol


def _settle(mol: Any) -> Any:
    """Perceive E/Z and CIP codes as RDKit does, without its clean-up; then clean."""
    Chem.AssignStereochemistry(mol, cleanIt=False, force=True)
    return clean_stereo(mol)


def _from_smiles(text: str) -> Any | None:
    """Sanitized mol without RDKit's stereo clean-up; explicit H atoms stay atoms."""
    params = Chem.SmilesParserParams()
    params.sanitize = False
    params.removeHs = False
    mol = Chem.MolFromSmiles(text, params)
    if mol is None:
        return None
    try:
        Chem.SanitizeMol(mol)
    except Exception:
        return None
    return mol


# atom tokens of a SMILES that RDKit writes: bracket atoms and the organic subset
_SMILES_ATOM_TOKEN = re.compile(r"\[[^\]]*\]|Br|Cl|[BCNOPSFI]|[bcnops]|\*")


def _write(mol: Any, canonical: bool) -> str:
    params = Chem.SmilesWriteParams()
    params.canonical = canonical
    params.cleanStereo = False
    return Chem.MolToSmiles(mol, params)


def _read_back(mol: Any, text: str, order: list[int]) -> list[int]:
    """Positions in ``text`` of centres that read back inverted.

    Raises if anything else reads back wrong: a centre lost or added, or a
    double bond with the other geometry.
    """
    back = _from_smiles(text)
    if back is None or back.GetNumAtoms() != len(order):
        raise StructureError("RDKit wrote a SMILES for this structure that it cannot read back.")
    Chem.SetBondStereoFromDirections(back)
    position = {idx: pos for pos, idx in enumerate(order)}
    wrong = []
    for pos, idx in enumerate(order):
        atom, copy_ = mol.GetAtomWithIdx(idx), back.GetAtomWithIdx(pos)
        if _tetrahedral(atom) != _tetrahedral(copy_):
            raise StructureError("RDKit wrote a SMILES for this structure that loses or adds a stereocentre.")
        if _tetrahedral(atom) and _handedness(atom) != _handedness(copy_, order):
            wrong.append(pos)
    for bond in mol.GetBonds():
        if not _defined_double_bond(bond):
            continue
        b, e = position[bond.GetBeginAtomIdx()], position[bond.GetEndAtomIdx()]
        image = back.GetBondBetweenAtoms(b, e)
        ref = list(bond.GetStereoAtoms())
        if image.GetBeginAtomIdx() == b:
            cis = _cis_between(image, position[ref[0]], position[ref[1]])
        else:
            cis = _cis_between(image, position[ref[1]], position[ref[0]])
        if cis != _stereo_bond_cis(bond):
            raise StructureError("RDKit wrote a SMILES for this structure that loses or flips a double bond's geometry.")
    return wrong


def write_smiles(mol: Any, *, canonical: bool = False) -> str:
    """Isomeric SMILES that keeps every stereo mark of ``mol``, in its atom
    order unless ``canonical``.

    RDKit's writer, under its default stereo perception, writes some molecules
    as their mirror image or with R/S moved to other atoms, also with
    ``canonical=False``: all-trans perhydrotriphenylene comes out as its
    enantiomer, inositols with labels on the wrong carbons. RDKit's and Open
    Babel's parsers agree on what the text means; the writer is wrong. The text
    is read back, centres written inverted are flipped in it, and it is read
    back once more.
    """
    text = _write(mol, canonical)
    if not any(_tetrahedral(a) for a in mol.GetAtoms()) and not any(
        _defined_double_bond(b) for b in mol.GetBonds()
    ):
        return text
    order = [int(n) for n in re.findall(r"\d+", mol.GetProp("_smilesAtomOutputOrder"))]
    wrong = _read_back(mol, text, order)
    if not wrong:
        return text
    tokens = list(_SMILES_ATOM_TOKEN.finditer(text))
    if len(tokens) != len(order):
        raise StructureError("RDKit wrote this structure with inverted centres, and the SMILES could not be repaired.")
    pieces, last = [], 0
    for pos in wrong:
        token = tokens[pos]
        flipped = token.group(0).replace("@@", "\0").replace("@", "@@").replace("\0", "@")
        pieces += [text[last:token.start()], flipped]
        last = token.end()
    fixed = "".join(pieces) + text[last:]
    if _read_back(mol, fixed, order):
        raise StructureError("RDKit wrote this structure with inverted centres, and the SMILES could not be repaired.")
    return fixed


def _canonical_order(mol: Any) -> list[int] | None:
    """An atom order (new index -> atom) shared by every numbering of the same
    stereoisomer.

    The candidates are RDKit's canonical order of the bare graph combined with
    each symmetry of the graph; the one whose configuration reads smallest
    wins. None for stereo this does not read (atropisomers, non-tetrahedral
    centres) and for graphs with too many symmetries.
    """
    plain_atoms = set(_tetrahedral_tags()) | {Chem.ChiralType.CHI_UNSPECIFIED}
    if any(atom.GetChiralTag() not in plain_atoms for atom in mol.GetAtoms()):
        return None
    plain_bonds = {
        Chem.BondStereo.STEREONONE,
        Chem.BondStereo.STEREOANY,
        Chem.BondStereo.STEREOE,
        Chem.BondStereo.STEREOZ,
        Chem.BondStereo.STEREOCIS,
        Chem.BondStereo.STEREOTRANS,
    }
    if any(bond.GetStereo() not in plain_bonds for bond in mol.GetBonds()):
        return None
    automorphisms = _automorphisms(mol)
    if automorphisms is None:
        return None
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=True, includeChirality=False))
    view = _StereoView(mol) if len(automorphisms) > 1 else None
    best_key, best_order = None, None
    for sigma in automorphisms:
        order = [0] * len(ranks)
        for i, rank in enumerate(ranks):
            order[rank] = sigma[i]
        if view is None:
            return order
        key = view.key(order)
        if best_key is None or key < best_key:
            best_key, best_order = key, order
    return best_order


def canonical_smiles(mol: Any) -> str:
    """Canonical isomeric SMILES, equal for two molecules exactly when they
    are the same stereoisomer (marks that define nothing are ignored)."""
    work = clean_stereo(Chem.Mol(mol))
    try:
        order = _canonical_order(work)
        if order is not None:
            # RenumberAtoms keeps the bond order, and RDKit's canonical writer
            # can depend on it (1-chloronorbornane came out two ways). Written
            # in the new atom order and read back, two copies of one
            # stereoisomer become one molecule, bonds included.
            normal = _from_smiles(write_smiles(Chem.RenumberAtoms(work, order)))
            if normal is None or normal.GetNumAtoms() != work.GetNumAtoms():
                raise StructureError("The canonical atom order could not be written and read back.")
            Chem.SetBondStereoFromDirections(normal)
            work = normal
        return write_smiles(work, canonical=True)
    except StructureError:  # pragma: no cover - never seen; RDKit's text is the best left
        return Chem.MolToSmiles(work, canonical=True, isomericSmiles=True)


def parse_molblock(block: str, *, remove_hs: bool = True, keep_maps: bool = False) -> Any:
    """Parse a Molfile like :func:`parse`: wedges (or 3D coordinates) give the
    configuration, and only marks that define nothing are dropped."""
    if not RDKIT_AVAILABLE:
        raise StructureError("RDKit is not available.")
    mol = Chem.MolFromMolBlock(block or "", sanitize=False, removeHs=False)
    if mol is None:
        raise StructureError("RDKit cannot parse the Molfile.")
    try:
        Chem.SanitizeMol(mol)
    except Exception as exc:
        raise StructureError(f"RDKit cannot sanitize the Molfile: {exc}") from exc
    if mol.GetNumConformers() and mol.GetConformer().Is3D():
        Chem.AssignAtomChiralTagsFromStructure(mol, replaceExistingTags=True)
        Chem.DetectBondStereochemistry(mol)
    else:
        Chem.AssignChiralTypesFromBondDirs(mol)
    if remove_hs:
        mol = Chem.RemoveHs(mol, updateExplicitCount=True)
    if not keep_maps:
        for atom in mol.GetAtoms():
            atom.SetAtomMapNum(0)
    return _settle(mol)


def parse(smiles: str, *, keep_maps: bool = False) -> Any:
    """Parse SMILES into a sanitized mol with explicit non-isotopic H removed.

    Atom-map numbers are stripped unless ``keep_maps`` is set, because they
    change canonical SMILES and therefore identity comparisons. OpenSMILES
    axial allene tags (``=[C@]=`` / ``=[C@@]=``) are preserved as ``Ra``/``Sa``
    on stereogenic cumulated centres that RDKit's SMILES parser otherwise drops.
    Stereo marks are kept unless they define nothing (:func:`clean_stereo`).
    """
    if not RDKIT_AVAILABLE:
        raise StructureError("RDKit is not available.")
    if not isinstance(smiles, str) or not smiles.strip():
        raise StructureError("Empty SMILES.")
    clean_smiles = smiles.strip()
    raw_allene = _extract_raw_allene_tags(clean_smiles) if "@" in clean_smiles else {}
    mol = _from_smiles(clean_smiles)
    if mol is None:
        raise StructureError(f"RDKit cannot parse SMILES: {smiles!r}")
    for raw_idx, tag in raw_allene.items():
        if raw_idx < mol.GetNumAtoms():
            atom = mol.GetAtomWithIdx(raw_idx)
            if _cumulated(atom):
                # the parser keeps the tag on the sp centre as if tetrahedral
                atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
                atom.SetProp("_RawAlleneTag", tag)
    mol = Chem.RemoveHs(mol, updateExplicitCount=True)
    if not keep_maps:
        for atom in mol.GetAtoms():
            atom.SetAtomMapNum(0)
    _settle(mol)
    if any(a.HasProp("_RawAlleneTag") for a in mol.GetAtoms()):
        for c_idx, _l, _r, left_first, right_first in _stereogenic_allenes(mol):
            c_atom = mol.GetAtomWithIdx(c_idx)
            if not c_atom.HasProp("_RawAlleneTag"):
                continue
            tag = c_atom.GetProp("_RawAlleneTag")
            swaps = (0 if left_first else 1) + (0 if right_first else 1)
            # In OpenSMILES extended tetrahedral order [q0, q1, q2, q3], '@' with 1 swap (e.g. CC=[C@]=CC) is Ra.
            is_ra = (tag == "CCW" and swaps % 2 == 1) or (tag == "CW" and swaps % 2 == 0)
            c_atom.SetProp("_CodexAlleneCIP", "Ra" if is_ra else "Sa")
        for atom in mol.GetAtoms():
            if atom.HasProp("_RawAlleneTag"):
                atom.ClearProp("_RawAlleneTag")
    return mol


def formula_counter(mol: Any) -> Counter:
    counter: Counter = Counter()
    for atom in mol.GetAtoms():
        counter[atom.GetSymbol()] += 1
        counter["H"] += atom.GetTotalNumHs()
    return +counter


def hill_formula(counter: Counter) -> str:
    """Hill-order formula; negative counts are kept so deltas stay readable."""
    pieces = []
    keys = [k for k in ("C", "H") if counter.get(k)] + sorted(
        k for k in counter if k not in {"C", "H"} and counter[k]
    )
    for key in keys:
        n = counter[key]
        pieces.append(f"{key}{n if n != 1 else ''}")
    return "".join(pieces)


def delta_text(delta: Counter | dict[str, int]) -> str:
    items = [(k, v) for k, v in delta.items() if v]
    if not items:
        return "0"
    order = {"C": 0, "H": 1}
    items.sort(key=lambda kv: (order.get(kv[0], 2), kv[0]))
    return " ".join(f"{v:+d}{k}" for k, v in items)


def isotope_counter(mol: Any) -> Counter[str]:
    counter: Counter[str] = Counter()
    for atom in mol.GetAtoms():
        iso = atom.GetIsotope()
        if iso > 0:
            counter[f"[{iso}{atom.GetSymbol()}]"] += 1
    return +counter


def _constitution_smiles(mol: Any, *, keep_isotopes: bool = False) -> str:
    copy_mol = Chem.Mol(mol)
    for atom in copy_mol.GetAtoms():
        atom.SetAtomMapNum(0)
        if not keep_isotopes:
            atom.SetIsotope(0)
    Chem.RemoveStereochemistry(copy_mol)
    if not keep_isotopes:
        copy_mol = Chem.RemoveHs(copy_mol)
        return Chem.MolToSmiles(copy_mol, canonical=True, isomericSmiles=False)
    return Chem.MolToSmiles(copy_mol, canonical=True, isomericSmiles=True)


def canonical(mol: Any, *, stereo: bool = True) -> str:
    if not stereo:
        return Chem.MolToSmiles(mol, canonical=True, isomericSmiles=False)
    base = canonical_smiles(mol)
    allene_tags = [
        (atom.GetIdx(), atom.GetProp("_CodexAlleneCIP"))
        for atom in mol.GetAtoms()
        if atom.HasProp("_CodexAlleneCIP")
    ]
    if not allene_tags:
        return base
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=True))
    suffix = ",".join(f"{ranks[idx]}:{cip}" for idx, cip in sorted(allene_tags, key=lambda item: ranks[item[0]]))
    return f"{base}|axial:{suffix}|"


def mirror(mol: Any) -> Any:
    """Mirror image: invert every tetrahedral and axial stereocentre; acyclic E/Z is unchanged."""
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        if atom.GetChiralTag() in (
            Chem.ChiralType.CHI_TETRAHEDRAL_CW,
            Chem.ChiralType.CHI_TETRAHEDRAL_CCW,
        ):
            atom.InvertChirality()
        if atom.HasProp("_CodexAlleneCIP"):
            cur = atom.GetProp("_CodexAlleneCIP")
            atom.SetProp("_CodexAlleneCIP", "Sa" if cur == "Ra" else "Ra")
    return _settle(copy)


def _neighbor_text(atom: Any) -> str:
    symbols = sorted(n.GetSymbol() for n in atom.GetNeighbors())
    symbols += ["H"] * atom.GetTotalNumHs()
    return ",".join(symbols)


def _cip_labels(mol: Any) -> None:
    try:
        rdCIPLabeler.AssignCIPLabels(mol)
    except Exception:  # pragma: no cover - very large or unusual structures
        pass


# --------------------------------------------------------------------------
# stereo inventory


def _cumulated(atom: Any) -> bool:
    """sp centre: two double bonds or a triple bond (azide, allene, ketene)."""
    orders = [bond.GetBondTypeAsDouble() for bond in atom.GetBonds()]
    return orders.count(2.0) >= 2 or 3.0 in orders


def potential_stereo(mol: Any) -> list[Any]:
    """RDKit's potential stereo elements, minus double bonds that cannot have
    E/Z because one end is linear. RDKit reports the N=N of some alkyl azides
    as an open double bond, which would make every azide look undefined."""
    kept = []
    for info in Chem.FindPotentialStereo(mol, cleanIt=False):
        if info.type == Chem.StereoType.Bond_Double:
            bond = mol.GetBondWithIdx(info.centeredOn)
            if _cumulated(bond.GetBeginAtom()) or _cumulated(bond.GetEndAtom()):
                continue
        kept.append(info)
    return kept


def stereo_elements(mol: Any) -> list[dict[str, Any]]:
    """Every potential stereo element, specified or not."""
    _cip_labels(mol)
    elements: list[dict[str, Any]] = []
    for info in potential_stereo(mol):
        specified = info.specified == Chem.StereoSpecified.Specified
        if info.type == Chem.StereoType.Atom_Tetrahedral:
            atom = mol.GetAtomWithIdx(info.centeredOn)
            elements.append(
                {
                    "kind": "tetrahedral",
                    "atom_index": atom.GetIdx(),
                    "element": atom.GetSymbol(),
                    "substituents": _neighbor_text(atom),
                    "specified": specified,
                    "cip": atom.GetProp("_CIPCode") if specified and atom.HasProp("_CIPCode") else None,
                    "in_ring": atom.IsInRing(),
                }
            )
        elif info.type == Chem.StereoType.Bond_Double:
            bond = mol.GetBondWithIdx(info.centeredOn)
            label = None
            if specified:
                if bond.HasProp("_CIPCode"):
                    label = bond.GetProp("_CIPCode")
                elif bond.GetStereo() in (Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOTRANS):
                    label = "E"
                elif bond.GetStereo() in (Chem.BondStereo.STEREOZ, Chem.BondStereo.STEREOCIS):
                    label = "Z"
            elements.append(
                {
                    "kind": "double_bond",
                    "atom_indices": [bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()],
                    "specified": specified,
                    "cip": label,
                    "in_ring": bond.IsInRing(),
                }
            )
        elif hasattr(Chem.StereoType, "Bond_Atropisomer") and info.type == Chem.StereoType.Bond_Atropisomer:
            bond = mol.GetBondWithIdx(info.centeredOn)
            elements.append(
                {
                    "kind": "atropisomer",
                    "atom_indices": [bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()],
                    "specified": specified,
                    "cip": bond.GetProp("_CIPCode") if specified and bond.HasProp("_CIPCode") else None,
                    "in_ring": bond.IsInRing(),
                }
            )
    for c_idx, left_idx, right_idx, _lf, _rf in _stereogenic_allenes(mol):
        c_atom = mol.GetAtomWithIdx(c_idx)
        spec_allene = c_atom.HasProp("_CodexAlleneCIP")
        elements.append(
            {
                "kind": "axial_allene",
                "atom_index": c_idx,
                "atom_indices": [left_idx, c_idx, right_idx],
                "element": c_atom.GetSymbol(),
                "specified": spec_allene,
                "cip": c_atom.GetProp("_CodexAlleneCIP") if spec_allene else None,
                "in_ring": c_atom.IsInRing(),
            }
        )
    return elements


def _expand_allene_isomers(mols: list[Any], allene_indices: list[int]) -> list[Any]:
    if not allene_indices:
        return mols
    current = list(mols)
    for c_idx in allene_indices:
        nxt: list[Any] = []
        for m in current:
            for cip in ("Ra", "Sa"):
                copy_m = Chem.Mol(m)
                copy_m.GetAtomWithIdx(c_idx).SetProp("_CodexAlleneCIP", cip)
                nxt.append(copy_m)
        current = nxt
    return current


def consistent_stereoisomers(mol: Any, *, max_elements: int = 8) -> list[Any] | None:
    """Distinct stereoisomers compatible with what the drawing defines.

    A bridgehead of norbornane is a *potential* stereocentre that the ring
    system fixes; leaving it unmarked does not make the structure ambiguous.
    Enumerating only the undefined elements (and discarding isomers that cannot
    be embedded in 3D) separates that case from a genuinely open centre.
    Returns ``None`` when there are too many open elements to enumerate.
    """
    open_elements = [
        info
        for info in potential_stereo(mol)
        if info.specified != Chem.StereoSpecified.Specified
    ]
    open_allenes = [
        c_idx
        for c_idx, _l, _r, _lf, _rf in _stereogenic_allenes(mol)
        if not mol.GetAtomWithIdx(c_idx).HasProp("_CodexAlleneCIP")
    ]
    total_open = len(open_elements) + len(open_allenes)
    if total_open == 0:
        return [mol]
    if total_open > max_elements:
        return None
    if not open_elements:
        base_isomers = [Chem.Mol(mol)]
    else:
        in_ring = any(
            mol.GetAtomWithIdx(info.centeredOn).IsInRing()
            for info in open_elements
            if info.type == Chem.StereoType.Atom_Tetrahedral
        )
        base_isomers = _distinct_isomers(
            mol, only_unassigned=True, try_embedding=in_ring and len(open_elements) <= 6
        ) or [Chem.Mol(mol)]
    expanded = _expand_allene_isomers(base_isomers, open_allenes)
    unique: dict[str, Any] = {}
    for iso in expanded:
        unique.setdefault(canonical(_settle(iso)), iso)
    return list(unique.values()) or [mol]


def _embeds(mol: Any, seed: int) -> bool:
    try:
        return AllChem.EmbedMolecule(Chem.AddHs(mol), randomSeed=seed & 0x7FFFFFFF) >= 0
    except Exception:  # pragma: no cover - embedding errors count as "cannot exist"
        return False


def _distinct_isomers(mol: Any, *, only_unassigned: bool, try_embedding: bool) -> list[Any]:
    """Stereoisomers from RDKit's enumerator, told apart by :func:`canonical`.

    RDKit's own ``unique`` option compares its SMILES, which merge for example
    the two enantiomers of all-trans perhydrotriphenylene. With
    ``try_embedding`` an isomer counts only if it embeds in 3D, tried once per
    distinct isomer with the seed RDKit would use (its bit pattern).
    """
    options = StereoEnumerationOptions(
        unique=False, onlyUnassigned=only_unassigned, maxIsomers=MAX_STEREOISOMERS, tryEmbedding=False
    )
    seen: dict[str, Any] = {}
    for bits, iso in enumerate(EnumerateStereoisomers(mol, options=options)):
        key = canonical(_settle(iso))
        if key not in seen:
            seen[key] = iso if not try_embedding or _embeds(iso, bits) else None
    return [iso for iso in seen.values() if iso is not None]


def resolve_constrained_stereo(mol: Any) -> tuple[Any, int | None]:
    """Complete ring-fixed centres; return (mol, number of consistent isomers)."""
    isomers = consistent_stereoisomers(mol)
    if isomers is None:
        return mol, None
    if len(isomers) == 1:
        return isomers[0], 1
    return mol, len(isomers)


def undefined_stereo_count(mol: Any) -> tuple[int, int | None]:
    """(number of genuinely open stereo elements, isomers consistent with the drawing)."""
    resolved, n_consistent = resolve_constrained_stereo(mol)
    if n_consistent == 1:
        return 0, 1
    open_elements = sum(1 for e in stereo_elements(resolved) if not e["specified"])
    return open_elements, n_consistent


def _is_chiral(mol: Any) -> bool:
    return canonical(mol) != canonical(mirror(mol))


def stereo_audit(smiles: str, *, enumerate_isomers: bool = True) -> dict[str, Any]:
    """Inventory of stereo elements plus what the drawn structure commits to.

    Use this after reading a structure from an image: every wedge/hash you saw
    must appear here as a specified centre with the configuration you intended,
    and ``unspecified`` must be empty unless the source really leaves it open.
    """
    drawn = parse(smiles)
    mol, n_consistent = resolve_constrained_stereo(drawn)
    elements = stereo_elements(mol)
    drawn_open = sum(1 for e in stereo_elements(drawn) if not e["specified"])
    if n_consistent == 1:
        # Whatever is still unmarked cannot be varied (cubane, adamantane):
        # it is a symmetry artefact of perception, not an open stereocentre.
        elements = [e for e in elements if e["specified"]]
    unspecified = [e for e in elements if not e["specified"]]
    centres = [e for e in elements if e["kind"] in {"tetrahedral", "axial_allene", "atropisomer"}]
    bonds = [e for e in elements if e["kind"] == "double_bond"]
    result: dict[str, Any] = {
        "status": "ok",
        "input_smiles": smiles,
        "canonical_smiles": canonical(mol),
        "formula": hill_formula(formula_counter(mol)),
        "n_stereocenters": len(centres),
        "n_stereo_double_bonds": len(bonds),
        "n_undefined": len(unspecified),
        "n_isomers_consistent_with_drawing": n_consistent,
        "fully_defined": not unspecified,
        "elements": elements,
        "warnings": [],
    }
    if drawn_open and not unspecified and elements:
        result["note"] = (
            f"{drawn_open} unmarked centre(s) are fixed by the ring system; the drawing denotes one "
            "stereoisomer and they were completed in canonical_smiles."
        )
    if unspecified:
        count = f"{n_consistent} stereoisomers" if n_consistent else "many stereoisomers"
        result["warnings"].append(
            f"{len(unspecified)} stereo element(s) are undefined: the structure is consistent with "
            f"{count}, not a single compound."
        )
    else:
        chiral = _is_chiral(mol)
        result["chiral"] = chiral
        result["meso"] = bool(centres) and not chiral
    if enumerate_isomers and elements:
        result["stereoisomers"] = _stereoisomer_summary(mol)
    return result


def _stereoisomer_summary(mol: Any, *, limit: int = 32) -> dict[str, Any]:
    base = Chem.Mol(mol)
    for atom in base.GetAtoms():
        if atom.HasProp("_CodexAlleneCIP"):
            atom.ClearProp("_CodexAlleneCIP")
    Chem.RemoveStereochemistry(base)
    allene_indices = [c_idx for c_idx, _l, _r, _lf, _rf in _stereogenic_allenes(base)]
    n_elements = len(list(potential_stereo(base))) + len(allene_indices)
    if n_elements > 10:
        return {
            "status": "skipped",
            "reason": f"{n_elements} stereo elements (up to {2 ** n_elements} isomers); not enumerated.",
        }
    has_ring_stereo = any(
        mol.GetAtomWithIdx(i.centeredOn).IsInRing()
        for i in potential_stereo(base)
        if i.type == Chem.StereoType.Atom_Tetrahedral
    )
    # Ring-fused/bridged systems admit graph stereoisomers that cannot exist in
    # 3D (e.g. trans-bridgeheads of norbornane); embedding filters those out.
    try_embedding = has_ring_stereo and n_elements <= 6
    isomers = _distinct_isomers(base, only_unassigned=False, try_embedding=try_embedding) or [base]
    isomers = _expand_allene_isomers(isomers, allene_indices)
    smiles_set = {}
    for iso in isomers:
        smiles_set[canonical(_settle(iso))] = iso
    achiral, pairs, seen = [], [], set()
    for smi, iso in smiles_set.items():
        if smi in seen:
            continue
        partner = canonical(mirror(iso))
        if partner == smi:
            achiral.append(smi)
            seen.add(smi)
        else:
            pairs.append([smi, partner])
            seen.update({smi, partner})
    summary: dict[str, Any] = {
        "status": "ok",
        "n_stereoisomers": len(smiles_set),
        "n_enantiomer_pairs": len(pairs),
        "n_achiral_isomers": len(achiral),
        "geometric_filter": "3D-embeddable isomers only" if try_embedding else "graph enumeration",
    }
    if len(smiles_set) <= limit:
        summary["enantiomer_pairs"] = pairs
        summary["achiral_isomers"] = achiral
    return summary


def enumerate_stereoisomers(smiles: str, *, only_unassigned: bool = False) -> dict[str, Any]:
    """Count and list distinct stereoisomers, pairing enantiomers and meso forms."""
    mol = parse(smiles)
    if only_unassigned:
        isomers = sorted({canonical(m) for m in _distinct_isomers(mol, only_unassigned=True, try_embedding=False)})
        return {
            "status": "ok",
            "input_smiles": smiles,
            "mode": "assigned centres kept, unassigned enumerated",
            "n_stereoisomers": len(isomers),
            "stereoisomers": isomers[:64],
        }
    return {
        "status": "ok",
        "input_smiles": smiles,
        "mode": "all stereo elements enumerated (drawn configuration ignored)",
        **_stereoisomer_summary(mol, limit=64),
    }


# --------------------------------------------------------------------------
# mapping-based configuration comparison


def _permutation_parity(reference: list[int], other: list[int]) -> int:
    """0 if ``other`` is an even permutation of ``reference``, else 1."""
    position = {value: idx for idx, value in enumerate(reference)}
    perm = [position[value] for value in other]
    seen = [False] * len(perm)
    parity = 0
    for start in range(len(perm)):
        if seen[start]:
            continue
        length = 0
        node = start
        while not seen[node]:
            seen[node] = True
            node = perm[node]
            length += 1
        parity ^= (length - 1) & 1
    return parity


_TETRAHEDRAL = None


def _tetrahedral_tags() -> tuple[Any, Any]:
    return (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW)


def tetrahedral_relation(
    atom_a: Any,
    atom_b: Any,
    mapping: dict[int, int],
    *,
    pair_unmapped: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Compare the spatial configuration of two mapped tetrahedral atoms.

    ``mapping`` sends atom indices of molecule A to molecule B. Returns one of
    ``same``, ``inverted``, ``unspecified_a``, ``unspecified_b``,
    ``unspecified_both`` or ``ambiguous``. With ``pair_unmapped`` a single
    replaced substituent on each side is paired (leaving group <-> incoming
    group), so ``same`` then means retention and ``inverted`` inversion.
    """
    tags = _tetrahedral_tags()
    tag_a, tag_b = atom_a.GetChiralTag(), atom_b.GetChiralTag()
    detail: dict[str, Any] = {}
    if tag_a not in tags and tag_b not in tags:
        return "unspecified_both", detail
    if tag_a not in tags:
        return "unspecified_a", detail
    if tag_b not in tags:
        return "unspecified_b", detail
    nbrs_a = [n.GetIdx() for n in atom_a.GetNeighbors()]
    nbrs_b = [n.GetIdx() for n in atom_b.GetNeighbors()]
    if len(nbrs_a) != len(nbrs_b):
        return "ambiguous", {"reason": "different coordination number"}
    image: list[int | None] = []
    for idx in nbrs_a:
        target = mapping.get(idx)
        image.append(target if target in nbrs_b else None)
    missing_a = [nbrs_a[i] for i, value in enumerate(image) if value is None]
    used = {value for value in image if value is not None}
    missing_b = [idx for idx in nbrs_b if idx not in used]
    if len(used) != len(nbrs_a) - len(missing_a):
        return "ambiguous", {"reason": "mapping is not one-to-one around the centre"}
    if missing_a:
        if not pair_unmapped or len(missing_a) != len(missing_b):
            return "ambiguous", {"reason": "neighbours changed and could not be paired"}
        mol_a, mol_b = atom_a.GetOwningMol(), atom_b.GetOwningMol()
        hs_a = [i for i in missing_a if mol_a.GetAtomWithIdx(i).GetAtomicNum() == 1]
        hs_b = [i for i in missing_b if mol_b.GetAtomWithIdx(i).GetAtomicNum() == 1]
        rest_a = [i for i in missing_a if i not in hs_a]
        rest_b = [i for i in missing_b if i not in hs_b]
        pairs: list[tuple[int, int]] = []
        if len(hs_a) == len(hs_b) == 1:
            pairs.append((hs_a[0], hs_b[0]))
        else:
            rest_a, rest_b = missing_a, missing_b
        if len(rest_a) != len(rest_b) or len(rest_a) > 1:
            return "ambiguous", {"reason": "more than one substituent replaced at this centre"}
        if rest_a:
            pairs.append((rest_a[0], rest_b[0]))
            detail["replaced"] = (
                f"{mol_a.GetAtomWithIdx(rest_a[0]).GetSymbol()}"
                f"->{mol_b.GetAtomWithIdx(rest_b[0]).GetSymbol()}"
            )
        lookup = dict(pairs)
        image = [value if value is not None else lookup[nbrs_a[i]] for i, value in enumerate(image)]
    parity = _permutation_parity(nbrs_b, [int(v) for v in image])
    same_tag = tag_a == tag_b
    return ("same" if same_tag == (parity == 0) else "inverted"), detail


def _stereo_bond_cis(bond: Any) -> bool | None:
    stereo = bond.GetStereo()
    if stereo in (Chem.BondStereo.STEREOZ, Chem.BondStereo.STEREOCIS):
        return True
    if stereo in (Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOTRANS):
        return False
    return None


def double_bond_relation(bond_a: Any, mol_b: Any, mapping: dict[int, int]) -> str:
    """``same``, ``inverted``, ``unspecified_*``, ``absent`` or ``ambiguous``."""
    a1, a2 = bond_a.GetBeginAtomIdx(), bond_a.GetEndAtomIdx()
    b1, b2 = mapping.get(a1), mapping.get(a2)
    if b1 is None or b2 is None:
        return "ambiguous"
    bond_b = mol_b.GetBondBetweenAtoms(b1, b2)
    if bond_b is None or bond_b.GetBondType() != Chem.BondType.DOUBLE:
        return "absent"
    cis_a, cis_b = _stereo_bond_cis(bond_a), _stereo_bond_cis(bond_b)
    if cis_a is None and cis_b is None:
        return "unspecified_both"
    if cis_a is None:
        return "unspecified_a"
    if cis_b is None:
        return "unspecified_b"
    sa = list(bond_a.GetStereoAtoms())
    sb = list(bond_b.GetStereoAtoms())
    if len(sa) != 2 or len(sb) != 2:
        return "ambiguous"
    # stereo atoms are (neighbour of begin, neighbour of end)
    ref_b1, ref_b2 = (sb[0], sb[1]) if bond_b.GetBeginAtomIdx() == b1 else (sb[1], sb[0])
    m1, m2 = mapping.get(sa[0]), mapping.get(sa[1])
    if m1 is None or m2 is None:
        return "ambiguous"
    cis_b_mapped = cis_b ^ (m1 != ref_b1) ^ (m2 != ref_b2)
    return "same" if cis_a == cis_b_mapped else "inverted"


def _full_mappings(mol_a: Any, mol_b: Any) -> list[dict[int, int]]:
    query = Chem.Mol(mol_a)
    Chem.RemoveStereochemistry(query)
    matches = mol_b.GetSubstructMatches(query, uniquify=False, useChirality=False, maxMatches=MAX_MAPPINGS)
    n = mol_a.GetNumAtoms()
    return [dict(enumerate(match)) for match in matches if len(match) == n and len(set(match)) == n]


def configuration_differences(mol_a: Any, mol_b: Any) -> dict[str, Any] | None:
    """Fewest stereo differences over all constitution-preserving mappings."""
    mappings = _full_mappings(mol_a, mol_b)
    if not mappings:
        return None
    _cip_labels(mol_a)
    _cip_labels(mol_b)
    centres = [
        e["atom_index"] for e in stereo_elements(mol_a) if e["kind"] == "tetrahedral"
    ]
    allenes = [e["atom_index"] for e in stereo_elements(mol_a) if e["kind"] == "axial_allene"]
    bonds = [
        mol_a.GetBondBetweenAtoms(*e["atom_indices"]).GetIdx()
        for e in stereo_elements(mol_a)
        if e["kind"] == "double_bond"
    ]
    best: dict[str, Any] | None = None
    for mapping in mappings:
        differing, open_items = [], []
        for idx in centres:
            atom_a = mol_a.GetAtomWithIdx(idx)
            atom_b = mol_b.GetAtomWithIdx(mapping[idx])
            relation, _ = tetrahedral_relation(atom_a, atom_b, mapping)
            entry = {
                "kind": "tetrahedral",
                "atom_index_a": idx,
                "atom_index_b": mapping[idx],
                "element": atom_a.GetSymbol(),
                "substituents": _neighbor_text(atom_a),
                "cip_a": atom_a.GetProp("_CIPCode") if atom_a.HasProp("_CIPCode") else None,
                "cip_b": atom_b.GetProp("_CIPCode") if atom_b.HasProp("_CIPCode") else None,
            }
            if relation == "inverted":
                differing.append(entry)
            elif relation.startswith("unspecified") and relation != "unspecified_both":
                open_items.append({**entry, "state": relation})
            elif relation == "ambiguous":
                open_items.append({**entry, "state": relation})
        for idx in allenes:
            atom_a = mol_a.GetAtomWithIdx(idx)
            atom_b = mol_b.GetAtomWithIdx(mapping[idx])
            cip_a = atom_a.GetProp("_CodexAlleneCIP") if atom_a.HasProp("_CodexAlleneCIP") else None
            cip_b = atom_b.GetProp("_CodexAlleneCIP") if atom_b.HasProp("_CodexAlleneCIP") else None
            entry = {
                "kind": "axial_allene",
                "atom_index_a": idx,
                "atom_index_b": mapping[idx],
                "element": atom_a.GetSymbol(),
                "cip_a": cip_a,
                "cip_b": cip_b,
            }
            if cip_a and cip_b and cip_a != cip_b:
                differing.append(entry)
            elif bool(cip_a) != bool(cip_b):
                open_items.append({**entry, "state": "unspecified_a" if not cip_a else "unspecified_b"})
        for bond_idx in bonds:
            bond_a = mol_a.GetBondWithIdx(bond_idx)
            relation = double_bond_relation(bond_a, mol_b, mapping)
            entry = {
                "kind": "double_bond",
                "atom_indices_a": [bond_a.GetBeginAtomIdx(), bond_a.GetEndAtomIdx()],
                "atom_indices_b": [mapping[bond_a.GetBeginAtomIdx()], mapping[bond_a.GetEndAtomIdx()]],
            }
            if relation == "inverted":
                differing.append(entry)
            elif relation not in {"same", "unspecified_both"}:
                open_items.append({**entry, "state": relation})
        score = (len(differing), len(open_items))
        if best is None or score < best["score"]:
            best = {"score": score, "differing": differing, "open": open_items, "mapping": mapping}
            if score == (0, 0):
                break
    return best


def compare_structures(smiles_a: str, smiles_b: str) -> dict[str, Any]:
    """Classify the relationship between two structures.

    ``relation`` is one of ``identical``, ``enantiomers``, ``diastereomers``,
    ``same_constitution_stereo_undefined``, ``tautomers``,
    ``constitutional_isomers`` or ``different_formula``. For diastereomers the
    differing centres are located on both molecules (atom indices of the input
    SMILES order), so the error can be traced to a specific wedge.
    """
    mol_a, _ = resolve_constrained_stereo(parse(smiles_a))
    mol_b, _ = resolve_constrained_stereo(parse(smiles_b))
    fa, fb = formula_counter(mol_a), formula_counter(mol_b)
    result: dict[str, Any] = {
        "status": "ok",
        "a": {"smiles": canonical(mol_a), "formula": hill_formula(fa)},
        "b": {"smiles": canonical(mol_b), "formula": hill_formula(fb)},
        "warnings": [],
    }
    charge_a = sum(a.GetFormalCharge() for a in mol_a.GetAtoms())
    charge_b = sum(a.GetFormalCharge() for a in mol_b.GetAtoms())
    if fa != fb or charge_a != charge_b:
        delta = Counter(fb)
        delta.subtract(fa)
        result["relation"] = "different_formula"
        result["formula_delta_b_minus_a"] = delta_text({k: v for k, v in delta.items() if v})
        if charge_a != charge_b:
            result["charge_delta_b_minus_a"] = charge_b - charge_a
        return result
    iso_a, iso_b = isotope_counter(mol_a), isotope_counter(mol_b)
    const_a = _constitution_smiles(mol_a, keep_isotopes=False)
    const_b = _constitution_smiles(mol_b, keep_isotopes=False)
    if iso_a != iso_b:
        iso_delta = Counter(iso_b)
        iso_delta.subtract(iso_a)
        result["isotope_delta_b_minus_a"] = delta_text({k: v for k, v in iso_delta.items() if v})
        if const_a == const_b:
            result["relation"] = "isotopologues"
            result["note"] = "Same connectivity and element counts, but different isotopic composition."
        else:
            result["relation"] = "different_formula"
        return result
    if const_a != const_b:
        relation = "constitutional_isomers"
        try:
            from rdkit.Chem.MolStandardize import rdMolStandardize

            enumerator = rdMolStandardize.TautomerEnumerator()
            ta = enumerator.Canonicalize(mol_a)
            tb = enumerator.Canonicalize(mol_b)
            if _constitution_smiles(ta, keep_isotopes=False) == _constitution_smiles(tb, keep_isotopes=False):
                _settle(ta)
                _settle(tb)
                open_ta = [e for e in stereo_elements(ta) if e["kind"] == "tetrahedral" and not e["specified"]]
                open_tb = [e for e in stereo_elements(tb) if e["kind"] == "tetrahedral" and not e["specified"]]
                if canonical(ta) != canonical(tb) and not open_ta and not open_tb:
                    relation = "tautomers_different_stereo"
                    result["tautomer_stereo_mismatch"] = True
                    result["warnings"].append(
                        "Structures share a canonical tautomer skeleton, but at least one non-tautomerizing "
                        "stereocentre has opposite configuration."
                    )
                else:
                    relation = "tautomers"
        except Exception:  # pragma: no cover - standardizer unavailable
            pass
        result["relation"] = relation
        return result
    if iso_a and _constitution_smiles(mol_a, keep_isotopes=True) != _constitution_smiles(mol_b, keep_isotopes=True):
        result["relation"] = "isotopomers"
        result["note"] = "Same connectivity and isotopic formula, but isotopic labels sit on different positions."
        return result
    if canonical(mol_a) == canonical(mol_b):
        result["relation"] = "identical"
        open_a = [e for e in stereo_elements(mol_a) if not e["specified"]]
        if open_a:
            result["warnings"].append(
                f"Both structures leave {len(open_a)} stereo element(s) undefined; identity holds "
                "only at that level of definition."
            )
        return result
    open_a = [e for e in stereo_elements(mol_a) if not e["specified"]]
    open_b = [e for e in stereo_elements(mol_b) if not e["specified"]]
    diff = configuration_differences(mol_a, mol_b)
    if open_a or open_b:
        result["relation"] = "same_constitution_stereo_undefined"
        result["n_undefined_a"] = len(open_a)
        result["n_undefined_b"] = len(open_b)
        if diff is not None:
            result["conflicting_defined_elements"] = diff["differing"]
            result["defined_in_only_one"] = diff["open"]
            result["compatible"] = not diff["differing"]
        return result
    if canonical(mirror(mol_a)) == canonical(mol_b):
        result["relation"] = "enantiomers"
        result["note"] = "Every stereocentre is inverted; double-bond geometry is unchanged."
        return result
    result["relation"] = "diastereomers"
    if diff is not None:
        result["differing_elements"] = diff["differing"]
        result["n_differing"] = len(diff["differing"])
        mirrored = configuration_differences(mirror(mol_a), mol_b)
        if mirrored is not None and len(mirrored["differing"]) < len(diff["differing"]):
            result["note"] = (
                f"Closer to the enantiomer of A: {len(mirrored['differing'])} element(s) differ from "
                "mirror(A). Check whether the whole drawing was mirrored before one centre was changed."
            )
    return result


# --------------------------------------------------------------------------
# symmetry, environments, substitution counting


def _embedded_with_hs(mol: Any, seed: int = 61453) -> Any | None:
    with_h = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    if AllChem.EmbedMolecule(with_h, params) < 0:
        params.useRandomCoords = True
        if AllChem.EmbedMolecule(with_h, params) < 0:
            return None
    return with_h


def _substituted_smiles(with_h: Any, h_idx: int, atomic_num: int, isotope: int = 0) -> str:
    """Replace one explicit H and read the product's stereo from 3D."""
    rw = Chem.RWMol(with_h)
    atom = rw.GetAtomWithIdx(h_idx)
    atom.SetAtomicNum(atomic_num)
    atom.SetIsotope(isotope)
    product = rw.GetMol()
    Chem.SanitizeMol(product)
    if product.GetNumConformers():
        Chem.AssignStereochemistryFrom3D(product)
    product = Chem.RemoveHs(product)
    return canonical(product)


def _heavy_isotopic_key(with_h: Any, heavy_idx: int) -> str:
    rw = Chem.RWMol(with_h)
    rw.GetAtomWithIdx(heavy_idx).SetIsotope(999)
    product = rw.GetMol()
    Chem.SanitizeMol(product)
    if product.GetNumConformers():
        Chem.AssignStereochemistryFrom3D(product)
    product = Chem.RemoveHs(product)
    return canonical(product)


def symmetry_environments(smiles: str) -> dict[str, Any]:
    """Symmetry-distinct atoms: expected 13C and 1H signal counts.

    Both heavy atoms and hydrogens are classified by the 3D isotopic/label
    substitution test: replace each atom with a marker, perceive 3D
    stereochemistry (capturing diastereotopic methyls/methylenes near chiral
    centres that 2D topological ranks merge), and group mirror-image products
    together so enantiotopic atoms count once in an achiral medium.
    """
    mol = parse(smiles)
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=True))
    heavy_classes: dict[str, dict[Any, list[int]]] = {}
    for atom in mol.GetAtoms():
        heavy_classes.setdefault(atom.GetSymbol(), {}).setdefault(ranks[atom.GetIdx()], []).append(atom.GetIdx())
    with_h = _embedded_with_hs(mol)
    if with_h is not None:
        heavy_3d: dict[str, dict[str, list[int]]] = {}
        for atom in mol.GetAtoms():
            idx = atom.GetIdx()
            symbol = atom.GetSymbol()
            try:
                key = _heavy_isotopic_key(with_h, idx)
                partner_mol = Chem.MolFromSmiles(key.split("|")[0])
                partner = canonical(mirror(partner_mol)) if partner_mol is not None else key
                group_key = min(key, partner)
            except Exception:
                group_key = f"rank-{ranks[idx]}"
            heavy_3d.setdefault(symbol, {}).setdefault(group_key, []).append(idx)
        heavy_classes = heavy_3d

    result: dict[str, Any] = {
        "status": "ok",
        "input_smiles": smiles,
        "canonical_smiles": canonical(mol),
        "heavy_atom_environments": {
            symbol: {"count": len(groups), "classes": sorted(groups.values())}
            for symbol, groups in sorted(heavy_classes.items())
        },
        "n_carbon_environments": len(heavy_classes.get("C", {})),
        "warnings": [],
    }
    if with_h is None:
        result["warnings"].append("3D embedding failed; hydrogen environments were not classified.")
        return result
    exact: dict[str, list[int]] = {}
    for atom in with_h.GetAtoms():
        if atom.GetAtomicNum() != 1:
            continue
        parent = atom.GetNeighbors()[0].GetIdx()
        try:
            key = _substituted_smiles(with_h, atom.GetIdx(), 1, isotope=3)
        except Exception:
            key = f"unresolved-{atom.GetIdx()}"
        exact.setdefault(key, []).append(parent)
    merged: dict[str, dict[str, Any]] = {}
    for key, parents in exact.items():
        try:
            partner = canonical(mirror(Chem.MolFromSmiles(key)))
        except Exception:
            partner = key
        group = min(key, partner)
        entry = merged.setdefault(group, {"n_h": 0, "on_atoms": set(), "enantiotopic": False})
        entry["n_h"] += len(parents)
        entry["on_atoms"].update(parents)
        if partner != key and partner in exact:
            entry["enantiotopic"] = True
    environments = [
        {
            "n_h": entry["n_h"],
            "on_heavy_atoms": sorted(entry["on_atoms"]),
            "contains_enantiotopic_h": entry["enantiotopic"],
        }
        for entry in merged.values()
    ]
    environments.sort(key=lambda e: (e["on_heavy_atoms"], e["n_h"]))
    appearances: Counter = Counter(a for e in environments for a in e["on_heavy_atoms"])
    diastereotopic_atoms = sorted(atom for atom, count in appearances.items() if count > 1)
    result["hydrogen_environments"] = environments
    result["n_hydrogen_environments"] = len(environments)
    result["n_hydrogen_environments_chiral_medium"] = len(exact)
    result["atoms_with_diastereotopic_h"] = diastereotopic_atoms
    result["note"] = (
        "n_hydrogen_environments counts enantiotopic H as equivalent (achiral solvent); "
        "diastereotopic H on one carbon count separately and may or may not resolve."
    )
    return result


_SUBSTITUENT_ATOMS = {"F": 9, "Cl": 17, "Br": 35, "I": 53, "D": 1, "OH": 8, "NH2": 7, "CH3": 6, "Me": 6}


def substitution_products(
    smiles: str,
    substituent: str = "Cl",
    *,
    n_substitutions: int = 1,
    on_elements: Iterable[str] = ("C",),
) -> dict[str, Any]:
    """Count distinct products of replacing H by a substituent.

    Answers "how many monochloro (or dichloro) derivatives" both ways:
    constitutional isomers only, and counting stereoisomers separately.
    """
    if substituent not in _SUBSTITUENT_ATOMS:
        raise StructureError(f"Unsupported substituent {substituent!r}; use one of {sorted(_SUBSTITUENT_ATOMS)}.")
    if n_substitutions not in (1, 2):
        raise StructureError("n_substitutions must be 1 or 2.")
    mol, _ = resolve_constrained_stereo(parse(smiles))
    atomic_num = _SUBSTITUENT_ATOMS[substituent]
    isotope = 2 if substituent == "D" else 0
    allowed = set(on_elements)
    undefined = [None] * undefined_stereo_count(mol)[0]
    with_h = _embedded_with_hs(mol)
    method = "3D substitution (configuration read from an embedded model)"
    if with_h is None:
        with_h = Chem.AddHs(mol)
        method = "graph substitution (3D embedding failed; new stereocentres left undefined)"
    sites = [
        atom.GetIdx()
        for atom in with_h.GetAtoms()
        if atom.GetAtomicNum() == 1 and not atom.GetIsotope() and atom.GetNeighbors()[0].GetSymbol() in allowed
    ]
    if n_substitutions == 1:
        combos: list[tuple[int, ...]] = [(i,) for i in sites]
    else:
        combos = [(i, j) for pos, i in enumerate(sites) for j in sites[pos + 1 :]]
    stereo_all: set[str] = set()
    for combo in combos:
        rw = Chem.RWMol(with_h)
        for idx in combo:
            target = rw.GetAtomWithIdx(idx)
            target.SetAtomicNum(atomic_num)
            target.SetIsotope(isotope)
        product = rw.GetMol()
        try:
            Chem.SanitizeMol(product)
            if product.GetNumConformers():
                Chem.AssignStereochemistryFrom3D(product)
            stereo_all.add(canonical(Chem.RemoveHs(product)))
        except Exception:
            continue
    constitutional = sorted({canonical(Chem.MolFromSmiles(s), stereo=False) for s in stereo_all})
    warnings = []
    if undefined:
        warnings.append(
            f"The parent has {len(undefined)} undefined stereo element(s); one arbitrary configuration "
            "was embedded, so the stereoisomer count applies to a single parent stereoisomer."
        )
    return {
        "status": "ok",
        "input_smiles": smiles,
        "substituent": substituent,
        "n_substitutions": n_substitutions,
        "n_constitutional_isomers": len(constitutional),
        "n_including_stereoisomers": len(stereo_all),
        "constitutional_isomers": constitutional[:64],
        "stereoisomers": sorted(stereo_all)[:64],
        "method": method,
        "warnings": warnings,
        "note": (
            "Each product keeps the parent skeleton's configuration; a pair of enantiomeric products "
            "counts as two in n_including_stereoisomers."
        ),
    }
