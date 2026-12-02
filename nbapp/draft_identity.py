"""Resolve draft structures and check material names against local and optional PubChem evidence."""
from . import chem, inventory, reference, structure, structure_search


def species(smiles, worker):
    parsed = structure.parse(smiles, worker=worker, species_only=True)
    if parsed["errors"]:
        raise ValueError(parsed["errors"][0]["reason"])
    if (parsed["kind"] != "smi" or len(parsed["molecules"]) != 1 or parsed["reaction"] or
            parsed["molecules"][0]["label"] or any(c.isspace() for c in smiles)):
        raise ValueError("Enter one complete SMILES.")
    return parsed["molecules"][0]


def apply_structure(row, mol):
    formula = row.get("formula")
    if formula and formula != mol["formula"] and chem.parse_formula(formula) != chem.parse_formula(mol["formula"]):
        raise ValueError("formula %s disagrees with structure %s." % (formula, mol["formula"]))
    if "mw" in row and (mol["mw"] is None or round(abs(row["mw"] - mol["mw"]), 9) > 0.05):
        raise ValueError("mw %s disagrees with structure MW %s." % (row["mw"], mol["mw"]))
    row.update({k: mol[k] for k in ("smiles", "inchikey", "formula", "mw") if mol[k] is not None})


class RowLookup:
    """Give one row at most one text query and one key query, including retries after a miss."""
    def __init__(self, resolver, row, warn):
        self.resolver = resolver
        self.enabled = resolver.provider == "pubchem" and row.get("lookup", True)
        self.warn = warn
        self.queries = {}
        self.last_match = None

    def get(self, query, by_key=False):
        if not self.enabled or not query:
            return None
        if by_key in self.queries:
            previous, result = self.queries[by_key]
            return result if query == previous else None
        resolver = self.resolver
        if not self.queries:
            if resolver.rows_queried >= 20:
                self.warn("PubChem look-up skipped (twenty-row limit).")
                self.enabled = False
                return None
            resolver.rows_queried += 1
        sent = resolver.client.requests_sent
        try:
            result = reference.lookup(resolver.root, "pubchem", query, by_key=by_key, client=resolver.client)
            if result.get("cached"):
                resolver.cached += 1
            self.last_match = result
        except reference.LookupError as exc:
            self.warn(str(exc))
            if isinstance(exc, reference.NoMatch) and by_key and resolver.client.requests_sent == sent:
                resolver.cached += 1  # A dated negative key lookup.
            result = None
        self.queries[by_key] = (query, result)
        return result


def name_check(row, names, proposal, lookup):
    given = row["name"].casefold()
    if any(hit["name"].strip().casefold() == given for hit in names):
        return "agrees (notebook)"
    if proposal.get("name", "").strip().casefold() == given:
        return "agrees (generated)"
    prior = lookup.last_match  # e.g. the CAS query that supplied this row's structure
    if prior and prior["identity"].get("InChIKey") == row["inchikey"] and given in {
            str(prior["identity"].get(k, "")).strip().casefold() for k in ("Title", "IUPACName")}:
        return "agrees (PubChem CID %s)" % prior["cid"]
    remote = lookup.get(row["name"])
    if remote:
        ident, key = remote["identity"], row["inchikey"]
        other = ident.get("InChIKey")
        if other == key:
            return "agrees (PubChem CID %s)" % remote["cid"]
        if other:
            check = "DIFFERS (PubChem gives %s, %s)" % (other, ident.get("Title", ""))
            if other[:14] == key[:14]:
                check += " — stereochemistry, isotopes or charge differ"
            return check
    return "not checked"


def assign_name(row, names, proposal, lookup):
    if names:
        hit = names[0]
        basis = dict(kind="notebook", source=hit["source"])
        if hit.get("generated"):
            basis["generated"] = hit["generated"]
        row.update(name=hit["name"], name_basis=basis)
        return
    remote = lookup.last_match or lookup.get(row["inchikey"], by_key=True)
    ident = remote["identity"] if remote else {}
    title = ident.get("Title") or ident.get("IUPACName")
    if title and ident.get("InChIKey") == row["inchikey"] and chem.same_formula(ident.get("MolecularFormula"), row["formula"]):
        row.update(name=title, pubchem_cid=remote["cid"], name_basis=dict(kind="pubchem", cid=remote["cid"], date=remote["retrieved"]))
        return
    if title:
        lookup.warn("PubChem's identity or formula differs from the structure.")
    row.update(name=proposal.get("name", ""), check_name=True)
    if proposal.get("name_basis"):
        row["name_basis"] = proposal["name_basis"]


class Resolver:
    def __init__(self, case, app, provider, worker, client=None):
        self.root = case.project.root
        self.worker = worker
        self.provider = provider
        self.client = client or reference.PubChem()
        self.start_count = self.client.requests_sent
        self.cached = 0
        self.rows_queried = 0
        self.local = []
        if not structure.REASON:
            def bottles():
                return structure_search.bottles(self.root, inventory.load(app.inventory_dir(case)))
            self.local = list(structure_search.sources(case, structure_search.Index(), bottles))
        self.identities = structure_search.identity_index(self.local)

    def find_structure(self, row, lookup):
        if row.get("smiles"):
            if structure.REASON:
                raise ValueError("use the packaged runtime (runtime/python.exe) to draft a SMILES.")
            return species(row["smiles"], self.worker), "intake"
        if structure.REASON:
            return None, "none"
        for query in dict.fromkeys((row.get("cas"), row.get("name"))):
            if not query:
                continue
            hits = structure_search.resolve_local(query, self.local, aliases=True)
            if len(hits) == 1:
                hit = hits[0]
                return species(hit["smiles"], self.worker), "notebook (" + hit["source"] + ")"
            if hits:
                lookup.warn("Several notebook identities: " + ", ".join(h["smiles"] + " (" + h["source"] + ")" for h in hits))
                break
        remote = lookup.get(row.get("cas") or row["name"])
        if remote:
            ident = remote["identity"]
            smiles = next((ident[k] for k in ("SMILES", "IsomericSMILES", "CanonicalSMILES", "ConnectivitySMILES")
                           if ident.get(k)), None)
            source = "PubChem CID %s" % remote["cid"]
            if smiles:
                try:
                    mol = species(smiles, self.worker)
                    if ident.get("InChIKey") != mol["inchikey"]:
                        raise ValueError("SMILES and InChIKey disagree.")
                except ValueError as exc:
                    lookup.warn(source + ": " + str(exc))
                else:
                    row["pubchem_cid"] = remote["cid"]
                    return mol, source
            else:
                lookup.warn(source + " has no structure.")
        return None, "none"

    def resolve(self, row, notes):
        def warn(msg):
            notes.append(dict(level="warn", msg=row["id"] + ": " + msg))

        lookup = RowLookup(self, row, warn)
        if row.get("name"):
            row["name_basis"] = dict(kind="entered")
        try:
            mol, source = self.find_structure(row, lookup)
            if mol:
                apply_structure(row, mol)
        except (ValueError, RuntimeError) as exc:
            raise ValueError("%s: %s" % (row["id"], exc)) from exc
        generated, check = "No structure", "no structure to check"
        if mol:
            if mol["warning"]:
                warn(mol["warning"])
            proposal = self.worker.propose(mol["smiles"])
            generated = proposal.get("name") or proposal.get("reason") or "No generated name"
            matches, _ = structure_search.notebook_matches(mol, self.identities)
            names = [h for h in matches if h["name"]]
            if row.get("name"):
                check = name_check(row, names, proposal, lookup)
                if not check.startswith("agrees"):
                    row["check_name"] = True
            else:
                assign_name(row, names, proposal, lookup)
                check = "no name entered"
        else:
            row["name"] = row.get("name") or row["cas"]
            if row.get("formula") and "mw" not in row:
                try:
                    row["mw"] = round(chem.mol_weight(row["formula"]), 3)
                except ValueError as exc:
                    warn(str(exc))
        if row["role"] != "S" and not row.get("mw"):
            warn("no MW, so no mass is calculated.")
        candidates = []
        remote = lookup.last_match
        if remote and row["role"] in ("R", "A") and "density" not in row:
            candidates = [dict(source=c["source"], text=c["text"], cid=remote["cid"])
                          for c in remote["candidates"].get("Density", [])[:3]]
        return dict(structure=source, name_check=check, generated=generated, density_candidates=candidates)
