"""Check reaction atom and charge balance and count NMR environments in a drawn structure."""
from copy import deepcopy
from functools import lru_cache
from itertools import combinations
from threading import Lock

from . import structure


# RDKit log suppression is process-wide, including during SMILES parsing and vendor imports.
_check_lock = Lock()
_ALLOWED_ELEMENTS = frozenset("H B C N O F Si P S Cl Se Br I".split())


def _formula(counts):
    first = [s for s in ("C", "H") if s in counts]
    symbols = first + sorted(counts.keys() - first)
    return "".join(s + (str(counts[s]) if counts[s] != 1 else "") for s in symbols)


def _charge(value):
    return f"{value:+d}" if value else "0"


@lru_cache(maxsize=1)
def _upstream():
    # The vendored import disables rdApp.warning. Restore the caller's log settings on exit.
    with structure.rdBase.BlockLogs():
        from .vendor.codex_organic_chem import reaction
    return reaction


def _choose_agents(reactants, agents, products):
    reaction = _upstream()

    def candidate(positions):
        left = reactants + [agents[i] for i in positions]
        result = reaction.mass_charge_balance(reaction.ReactionParts(left, [], products))
        if result["status"] == "unavailable":
            raise ValueError("Upstream atom count unavailable")
        score = sum(abs(n) for n in result["element_delta_without_reagents"].values())
        return result, (score, abs(result["product_charge"] - result["reactant_charge"]))

    # Lowest element difference, then lowest charge difference.
    best, best_score = candidate(())
    reactant_formula = best["reactant_formula"]
    counted = ()
    sizes = range(1, len(agents) + 1) if len(agents) <= 6 else (len(agents),)
    # In this order the first minimum already wins the last two tie-breaks: fewer agents, written order.
    for size in sizes:
        for positions in combinations(range(len(agents)), size):
            result, score = candidate(positions)
            if score < best_score:
                best, best_score, counted = result, score, positions
    return best, counted, reactant_formula


def _note(left, right, left_excess, right_excess, counted, not_counted, charge_left, charge_right, isotopes):
    clauses = []
    if left_excess:
        clauses.append(f"the left side has {left_excess} more than the right side")
    if right_excess:
        clauses.append(f"the right side has {right_excess} more than the left side")
    if not clauses and charge_left == charge_right:
        return ""
    atoms = ", and ".join(clauses) or "atoms balance"
    # The left formula shows the counted agents, so the stated difference follows from the formulas shown.
    sentences = [f"Atom balance, as drawn: {atoms} (left {' + '.join([left] + counted)}, right {right})."]
    if counted:
        sentences.append(f"Counted with the left side: {', '.join(counted)}.")
    if not_counted:
        sentences.append(f"Drawn agents not counted: {', '.join(not_counted)}.")
    if charge_left != charge_right:
        sentences.append(f"Charge is {_charge(charge_left)} on the left and {_charge(charge_right)} on the right.")
    if isotopes:
        sentences.append("Isotope labels are not compared.")
    return " ".join(sentences)


@lru_cache(maxsize=256)
def _balance(smiles):
    sides = structure.reaction_sides(smiles)
    if sides is None:
        raise ValueError("Unreadable reaction")

    fragments = {}
    agent_formulas = []
    isotopes = False
    for role, entries in sides.items():
        fragments[role] = [value for value, _ in entries]
        for value in fragments[role]:
            mol = structure.molecule(value)
            for atom in mol.GetAtoms():
                if atom.GetAtomicNum() == 0:
                    raise ValueError("Indeterminate element")
                if atom.GetIsotope():
                    isotopes = True
            if role == "agent":
                agent_formulas.append(structure.formula(mol))

    result, positions, left = _choose_agents(fragments["reactant"], fragments["agent"], fragments["product"])
    delta = result["element_delta_without_reagents"]
    positions = set(positions)
    details = dict(left_excess=_formula({s: -n for s, n in delta.items() if n < 0}),
                   right_excess=_formula({s: n for s, n in delta.items() if n > 0}),
                   left=left, right=result["product_formula"],
                   counted=[f for i, f in enumerate(agent_formulas) if i in positions],
                   not_counted=[f for i, f in enumerate(agent_formulas) if i not in positions],
                   charge_left=result["reactant_charge"], charge_right=result["product_charge"],
                   isotopes=isotopes)
    text = _note(**details)
    return dict(status="unbalanced" if text else "balanced", **details, text=text)


def balance(smiles):
    """Return the balance as drawn, or None when the reaction cannot be checked."""
    if not isinstance(smiles, str) or not smiles.strip() or structure.REASON:
        return None
    if "|" in smiles:
        # A CXSMILES block numbers atoms across the whole reaction; the sides are read one fragment at a time.
        return None
    try:
        with _check_lock:
            return deepcopy(_balance(smiles))
    except Exception:
        # Failed optional checks leave validation usable and are retried on the next call.
        return None


@lru_cache(maxsize=256)
def _environments(smiles):
    mol = structure.molecule(smiles)
    if mol is None or mol.GetNumHeavyAtoms() > 60:
        raise ValueError("Unreadable or oversized structure")
    carbon_fragments = 0
    for fragment in structure.Chem.GetMolFrags(mol):
        elements = {mol.GetAtomWithIdx(i).GetSymbol() for i in fragment}
        if len(fragment) > 1 and not elements <= _ALLOWED_ELEMENTS:
            raise ValueError("Unsupported element in a bonded fragment")
        carbon_fragments += "C" in elements
    if carbon_fragments > 1:
        raise ValueError("Multiple carbon-containing fragments")
    # An undrawn stereo element beside another one leaves several diastereomers open.
    stereo = structure.Chem.FindPotentialStereo(mol)
    if len(stereo) > 1 and any(item.specified == structure.Chem.StereoSpecified.Unspecified for item in stereo):
        raise ValueError("Unspecified stereo element beside another stereo element")
    # The vendor merges the diastereotopic end groups of a chiral allene.
    if mol.HasSubstructMatch(structure.Chem.MolFromSmarts("[CX2](=C)=C")):
        raise ValueError("Allene")

    symbols = set()
    exchangeable = False
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() == 0 or atom.GetIsotope():
            raise ValueError("Indeterminate or isotope-labelled atom")
        symbol = atom.GetSymbol()
        symbols.add(symbol)
        if symbol in ("N", "O", "S") and atom.GetTotalNumHs(includeNeighbors=True):
            exchangeable = True

    from .vendor.codex_organic_chem import structure_compare
    result = structure_compare.symmetry_environments(smiles)
    if result["status"] != "ok" or result.get("warnings") or result.get("n_hydrogen_environments") is None:
        raise ValueError("Incomplete environment count")
    # The vendor merges terminal =CH2 and =NH2+ protons even when they are distinct.
    terminal_ch2 = mol.HasSubstructMatch(structure.Chem.MolFromSmarts("[CX3,NX3+;H2]=*"))
    return dict(carbon=result["n_carbon_environments"], hydrogen=None if terminal_ch2 else result["n_hydrogen_environments"],
                exchangeable=exchangeable, diastereotopic=bool(result["atoms_with_diastereotopic_h"]),
                coupling=[symbol for symbol in ("F", "P") if symbol in symbols])


def environments(smiles):
    """Return distinct environments as drawn, or None when the structure cannot be counted."""
    if not isinstance(smiles, str) or not smiles.strip() or structure.REASON:
        return None
    try:
        with _check_lock, structure.rdBase.BlockLogs():
            return deepcopy(_environments(smiles))
    except Exception:
        # Only successful counts reach the cache.
        return None
