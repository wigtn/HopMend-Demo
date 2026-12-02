"""One-line cache-mode server: python3 -m edgeprobation.hopmend.serve --sample <dir> --operator-out <dir>. $0, no network.

Binds to 127.0.0.1 only. Without --operator-out the server is read-only (commits return 403 READ_ONLY).
The built UI is served from --static-dir; without it, from the `static/` directory installed with the package, else demo/dist when it exists.
`hopmend` alone serves the MuSiQue development sample of the source tree (samples/musique-dev/sample: seven development questions, real
data) with a fresh operator directory in a temporary folder. `hopmend --synthetic` builds the synthetic sample and a fresh operator
directory in temporary folders and serves them. Neither reads the research folders. No request URL is logged (access_log=False).

Other commands of the same program (each has its own --help):
  hopmend diagnose ...        a per-cause report of one graph, with no questions
  hopmend example <new dir>   write invented example input for `hopmend analyze`
  hopmend analyze ...         make a sample from your own graph, passages and chains (the cause scorer is unverified on your data)
  hopmend export-repairs ...  the applied repairs of an operator directory as one JSON file; the workbench never writes to your graph files
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import contracts as C
from .api import create_app
from .repair_service import RepairService


PACKAGED_STATIC = Path(__file__).resolve().parent / "static"
DEV_SAMPLE = Path("samples") / "musique-dev" / "sample"


def _default_sample():
    """The MuSiQue development sample: in the working directory, else in the source tree this module was installed from (pip install -e)."""
    for base in (Path.cwd(), Path(__file__).resolve().parents[3]):
        if (base / DEV_SAMPLE / "manifest.json").is_file():
            return base / DEV_SAMPLE
    return None


def _default_report(sample):
    """The diagnose report shipped beside the development sample (same sub-graph), or None."""
    report = Path(sample).parent / "diagnose-report.json"
    return report if report.is_file() else None


def _default_static(given):
    if given:
        return Path(given)
    for cand in (PACKAGED_STATIC, Path("demo/dist")):
        if (cand / "index.html").is_file():
            return cand
    return None


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args and args[0] == "diagnose":
        from . import diagnose
        return diagnose.main(args[1:])
    if args and args[0] == "analyze":
        from . import analyze
        return analyze.main(args[1:])
    if args and args[0] == "example":
        from . import analyze_example
        return analyze_example.main(args[1:])
    if args and args[0] == "export-repairs":
        from . import repair_export
        return repair_export.main(args[1:])
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", help="sample directory (manifest.json and contract files); default: the MuSiQue development sample of the source tree")
    ap.add_argument("--synthetic", action="store_true", help="serve the synthetic sample from a temporary folder (no --sample, no --operator-out)")
    ap.add_argument("--operator-out", help="directory for applied events; omit for a read-only server")
    ap.add_argument("--static-dir", help="built UI directory (default: demo/dist if present)")
    ap.add_argument("--diagnose-report", help="a diagnose-report.json (from `hopmend diagnose --out`) to show on /hopmend/diagnose")
    ap.add_argument("--port", type=int, default=8830)
    a = ap.parse_args(argv)
    if (a.synthetic and a.sample) or (a.synthetic and a.operator_out):
        print("refusing to start: give --sample, or --synthetic alone", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="hopmend-") as tmp:
        if not a.synthetic and not a.sample:
            found = _default_sample()
            if found is None:
                print(f"refusing to start: the MuSiQue development sample was not found at {DEV_SAMPLE.as_posix()}; give --sample, or --synthetic alone",
                      file=sys.stderr)
                return 2
            a.sample = str(found)
            if not a.diagnose_report and _default_report(found):
                a.diagnose_report = str(_default_report(found))   # Candidates shows the candidates of this sample's sub-graph
            if not a.operator_out:
                a.operator_out = str(Path(tmp) / "operator-out")   # approvals work; they are gone when the server stops
            print(f"MuSiQue development sample (real data, development questions only): http://127.0.0.1:{a.port}/hopmend", flush=True)
        if a.synthetic:
            from . import sample_fixture
            sample_dir = Path(tmp) / "sample"
            sample_fixture.build(sample_dir)
            a.sample, a.operator_out = str(sample_dir), str(Path(tmp) / "operator-out")
        return _serve(a)


def _serve(a) -> int:
    try:
        sample = C.load_sample(a.sample)
    except C.ContractError as e:
        print(f"refusing to start: {e}", file=sys.stderr)
        return 2
    static = _default_static(a.static_dir)
    from .repair_service import ServiceError
    try:
        svc = RepairService(sample, a.operator_out)
    except ServiceError as e:
        print(f"refusing to start: {e.code}", file=sys.stderr)   # the code only; details are not printed
        return 2
    report = None
    if a.diagnose_report:
        from . import diagnose
        try:
            report = diagnose.load_report(a.diagnose_report)
        except diagnose.DiagnoseError as e:
            print(f"refusing to start: {e}", file=sys.stderr)
            return 2
    app = create_app(svc, static_dir=static, diagnose_report=report)
    import uvicorn
    # one worker process: reads come from this process's last validated snapshot and are not re-synchronized with writes made by
    # another process (writes are, under the directory lock). Do not run several workers on one operator directory for reads.
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning", access_log=False, workers=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
