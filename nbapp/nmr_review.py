"""Local review jobs. Only resolve products and acquisitions from a saved experiment."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import threading

from . import nmr, outputs, store, structure, structure_search

HERE = Path(__file__).resolve().parent
WORKER = HERE / "nmr_review_worker.py"
_SLOTS = threading.BoundedSemaphore(2)
_TIMEOUT = {"1d": 45, "2d": 75, "product": 20, "verify": 45}
_FILES = ("acqus", "acqu2s", "fid", "ser", "nuslist", "pulseprogram", "pdata/1/1r", "pdata/1/procs",
          "pdata/1/proc2s", "pdata/1/title")


def _installation():
    # Never launch an executable named by a request, an experiment or an attachment.
    root = Path(os.environ.get("NB_NMR_SUITE") or HERE.parents[1] / "NMR to compound").resolve()
    default = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = Path(os.environ.get("NB_NMR_PYTHON") or default).absolute()
    return root, python


def capabilities():
    root, python = _installation()
    scripts = root / "skill"
    return {"one": python.is_file() and (scripts / "agentic-nmr/scripts/peak_tables.py").is_file(),
            "two": python.is_file() and (scripts / "nmr-structure/scripts/process_dataset.py").is_file(),
            "product": python.is_file() and (scripts / "nmr-structure/scripts/record_assign.py").is_file()}


def _job(action, payload):
    root, python = _installation()
    if not python.is_file():
        raise ValueError("The local NMR Python environment is missing. Check NB_NMR_SUITE and NB_NMR_PYTHON.")
    if not _SLOTS.acquire(blocking=False):
        raise ValueError("Two local NMR analyses are running. Wait for one to finish and try again.")
    try:
        result = subprocess.run(
            [str(python), "-I", "-B", str(WORKER), str(root), action],
            input=json.dumps(payload, allow_nan=False, separators=(",", ":")).encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_TIMEOUT[action], cwd=HERE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise ValueError("NMR review exceeded its time limit. The check is incomplete.") from exc
    except OSError as exc:
        raise ValueError("Could not start the local NMR environment. Check NB_NMR_PYTHON.") from exc
    finally:
        _SLOTS.release()
    if result.returncode or not result.stdout:
        raise ValueError("The NMR process stopped without a result. Check the suite environment and spectrum size.")
    reply = json.loads(result.stdout)
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply["result"], reply["engine"]


def products(rec):
    choices = []
    for row in rec.get("materials") or []:
        if isinstance(row, dict) and structure_search.material_role(row) == "product":
            smiles = structure.material_smiles(rec, row)
            if isinstance(smiles, str) and smiles.strip():
                choices.append(dict(id=row["id"], name=row.get("name") or row["id"], smiles=smiles,
                                    mismatch=bool(row.get("scheme_mismatch"))))
    # Some older records have a reaction drawing but no product SMILES on the materials.
    if not choices:
        reaction = rec.get("reaction") or {}
        sides = str(reaction.get("smiles", "")).split(">") if isinstance(reaction, dict) else []
        if len(sides) == 3:
            for i, smiles in enumerate(sides[2].split("."), 1):
                if smiles.strip():
                    choices.append(dict(id="scheme-" + str(i), name="Reaction product " + str(i),
                                        smiles=smiles, mismatch=False))
    return choices


def _files(path):
    # The external processor reads Bruker parameters and binaries directly.
    stamps = {}
    for name in _FILES:
        item = path / name
        if item.resolve() != item:
            raise ValueError("Select an acquisition without links to other files.")
        if item.is_file():
            st = item.stat()
            stamps[name] = (st.st_size, st.st_mtime_ns)
    return stamps


def _acquisitions(case, rec):
    choices, warnings = [], []
    for group in case.acquisitions(rec):
        folder, sample = group["folder"], group["sample"]
        try:
            root = case.layout.case_file(folder)
            if not root.is_dir() or root != case.layout.root / folder:
                warnings.append("Unavailable sample folder for " + sample + ".")
                continue
            recorded = {str(s["acq"]): s for s in group["spectra"]}
            # Linked folders can contain 2D acquisitions absent from the 1D display labels.
            numbers = sorted((p.name for p in root.iterdir() if re.fullmatch(r"[0-9]{1,12}", p.name)), key=int)
        except (OSError, store.StoreError):
            warnings.append("Unable to inspect the linked sample " + sample + ".")
            continue
        for number in numbers:
            try:
                path = Path(case.layout.acquisition(folder, number))
                if path != root / number or path.resolve() != path or not path.is_dir():
                    continue
                stamps = _files(path)
                if "acqus" not in stamps or stamps["acqus"][0] > 4 * 1024 * 1024:
                    raise ValueError("Missing or oversized acqus.")
                info = nmr.acquisition_info(path)
                if not info:
                    raise ValueError("Missing nucleus or frequency.")
                two = "acqu2s" in stamps or "ser" in stamps
                if not two and info["nucleus"] not in ("1H", "13C", "19F"):
                    continue
                choices.append({**recorded.get(number, {}), **info, "folder": folder, "sample": sample,
                                "acq": number, "dimension": 2 if two else 1, "fid": "fid" in stamps,
                                "pulse": nmr._clean(nmr._jcamp(path / "acqus").get("PULPROG"))})
            except (ValueError, OSError, store.StoreError) as exc:
                warnings.append("%s, acquisition %s skipped. %s" % (sample, number, exc))
    return choices, warnings


def _version(stamps):
    return hashlib.sha256(json.dumps(stamps, sort_keys=True).encode("ascii")).hexdigest()


def check_version(path, expected):
    try:
        if expected == _version(_files(Path(path))):
            return
    except (OSError, ValueError):
        pass
    raise Changed("This acquisition has changed. Review the signals again before using the draft.")


def _spectrum_data(spec, reference=True):
    if not 16 <= spec.si <= 2 ** 20:
        raise ValueError("Review requires 16 to 1,048,576 full-resolution spectrum points.")
    candidate = spec.solvent_shift() if reference else None
    if candidate:
        tolerance = .15 if spec.nucleus == "1H" else .6
        low = spec.offset - (spec.si - 1) * spec.step
        # The maximum of a sloping background can occur at the search boundary
        # even when no reference signal exists. Require an interior apex.
        i = round((spec.offset - candidate["found"]) / spec.step) if spec.step > 0 else -1
        if not (low <= candidate["target"] <= spec.offset and 1 <= i < spec.si - 1
                and abs(candidate["correction"]) + spec.step < tolerance
                and spec.y[i - 1] < spec.y[i] > spec.y[i + 1]):
            candidate = None
    # Avoid millions of JSON numbers and keep NumPy optional in the notebook process.
    return {"intensities": base64.b64encode(spec.y.tobytes()).decode("ascii"), "typecode": spec.y.typecode,
            "step": spec.step, "offset": spec.offset, "nucleus": spec.nucleus, "solvent": spec.solvent,
            "mhz": spec.sfo1, "reference": candidate, "impurities": outputs.CDCL3_IMPURITIES,
            "processing": spec.processing}


class Changed(ValueError):
    pass


def review(app, case, action, body):
    if not isinstance(body, dict) or not re.fullmatch(r"EXP-[0-9]+", str(body.get("exp", ""))):
        raise ValueError("Select a saved experiment.")
    rid = body["exp"]
    rec, meta = case.read(rid)
    if not body.get("hash") or body["hash"] != meta["hash"]:
        raise Changed("The experiment changed. Reload it before reviewing the spectra.")
    if action == "options":
        choices, warnings = _acquisitions(case, rec)
        return dict(products=products(rec), choices=choices, warnings=warnings, available=capabilities())
    provenance = dict(exp=rid, hash=meta["hash"])
    if action in ("product", "verify"):
        selected = next((p for p in products(rec) if p["id"] == body.get("product")), None)
        if not selected:
            raise ValueError("Select a product with a saved structure in this experiment.")
        payload = {"smiles": selected["smiles"]}
        provenance.update(product=selected)
        if action == "verify":
            record = body.get("record")
            if not isinstance(record, dict) or not isinstance(record.get("correlations"), list):
                raise ValueError("Choose an NMR Structure evidence record with correlations.")
            payload["record"] = record
            canonical = json.dumps(record, sort_keys=True, allow_nan=False, separators=(",", ":"))
            provenance["record_json_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    elif action in ("1d", "2d"):
        choice = next((c for c in _acquisitions(case, rec)[0] if c["folder"] == body.get("folder")
                       and c["acq"] == str(body.get("acq")) and c["dimension"] == int(action[0])), None)
        if not choice:
            raise ValueError("Choose a linked %s acquisition from this experiment." % action.upper())
        path = Path(case.layout.acquisition(choice["folder"], choice["acq"]))
        stamps = _files(path)
        provenance.update({k: choice[k] for k in ("folder", "acq", "sample", "pulse")}, files=stamps)
        if action == "1d":
            settings = body.get("processing", {})
            if not isinstance(settings, dict):
                raise ValueError("Choose a spectrum source.")
            spec = app.spectrum(case, choice["folder"], choice["acq"], dict(settings, review_version=_version(stamps)))
            payload = _spectrum_data(spec, body.get("reference", True) is True)
            provenance["version"] = _version(stamps)
            provenance["trace_sha256"] = hashlib.sha256(spec.y).hexdigest()
        else:
            payload = dict(folder=str(path), acq=choice["acq"], sample=choice["sample"])
    else:
        raise ValueError("Unknown analysis.")
    result, engine = _job(action, payload)
    if case.read(rid)[1]["hash"] != meta["hash"]:
        raise Changed("The experiment changed during analysis. Reload before continuing.")
    if action in ("1d", "2d"):
        if _files(path) != stamps:
            raise Changed("The acquisition changed during analysis. Reload before continuing.")
        provenance["processing"] = payload.get("processing", result.get("processing"))
    result["provenance"] = dict(provenance, engine=engine)
    return result
