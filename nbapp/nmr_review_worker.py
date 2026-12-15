"""Isolated entry point for one local analysis in the NMR suite environment."""
import array
import base64
import contextlib
import hashlib
import json
from pathlib import Path
import sys


def run(root, action, data):
    here = Path(__file__).resolve().parent
    skill = "agentic-nmr" if action == "1d" else "nmr-structure"
    scripts = root / "skill" / skill / "scripts"
    sys.path[:0] = [str(here), str(scripts)]
    if action == "1d":
        from nmr_review_1d import analyze
        real = array.array(data.pop("typecode"))
        real.frombytes(base64.b64decode(data.pop("intensities"), validate=True))
        step, offset = data.pop("step"), data.pop("offset")
        data.update(real=real.tolist(), ppm=[offset - i * step for i in range(len(real))])
        output = analyze(data)
        source = "peak_tables.py"
    elif action == "2d":
        from nmr_review_2d import analyze
        output = analyze(data)
        source = "process_dataset.py"
    else:
        from nmr_review_product import product, verify
        output = {"product": product, "verify": verify}[action](data)
        source = "record_assign.py"
    engine = dict(skill=skill, module=source, sha256=hashlib.sha256((scripts / source).read_bytes()).hexdigest(),
                  python=sys.version.split()[0])
    return {"result": output, "engine": engine}


if __name__ == "__main__":
    try:
        with contextlib.redirect_stdout(sys.stderr):
            reply = run(Path(sys.argv[1]), sys.argv[2], json.load(sys.stdin.buffer))
        text = json.dumps(reply, allow_nan=False, separators=(",", ":"))
        if len(text) > 16 * 1024 * 1024:
            raise ValueError("This review exceeds 16 MB. Try a smaller dataset.")
    except ImportError as exc:
        text = json.dumps({"error": "NMR dependency unavailable (%s). Check the suite environment." % exc})
    except Exception as exc:
        text = json.dumps({"error": "Could not complete this analysis. %s" % (str(exc)[:400] or type(exc).__name__)})
    sys.stdout.buffer.write(text.encode("utf-8"))
