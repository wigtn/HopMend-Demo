# HopMend demo: install and run

Supported: macOS (Apple Silicon) and Ubuntu 22.04, Python 3.12 or 3.13. Other platforms are not supported.

```bash
pip install --no-index --find-links wheelhouse 'edgeprobation[demo]' && hopmend --synthetic
```

Then open http://127.0.0.1:8830/hopmend. The server binds to 127.0.0.1 only and serves a synthetic sample built in a temporary folder.
The screens are prebuilt; Node is not needed to run the demo (it is only needed to build the package).
Running the package checker (`tools/check_package.py`) on this archive alone fails on the screens (`FAIL FIELD`): the checker can vouch for the screens only against the UI build they came from (`--ui-dist <demo/dist>`, built from source in the same run). Running the demo does not depend on that check.

## Diagnose a graph without answers

```bash
hopmend diagnose --graph <path> --builder lightrag|hippo|kggen [--passages passages.jsonl] [--out report-dir] [--top-k 3] [--all-candidates]
hopmend --synthetic --diagnose-report report-dir/diagnose-report.json    # then open /hopmend/diagnose
```

The report lists, per cause, candidates only: no question and no answer is read. Candidates are not verified errors, and the precision of the
buried-name rule (D1-BURIED) has not been measured. By default the list is a priority review list: each passage keeps its `--top-k` (default 3) best candidates by a score fixed by rule (exploratory, not a probability); the counts stay complete and `--all-candidates` lists every candidate. The priority order has not been validated (no better than a random order on the dev measure) and the report, summary and screen say so. `--out` also writes a self-contained `diagnose-report.html` (no script, no external asset). Without `--passages` the missing-relation detector (DET-REL) is reported as not run.
