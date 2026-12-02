"""Writes the synthetic no-answer-mode graph and its report for the browser test. $0.  usage: make_diagnose_fixture.py <out dir>"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import diagnose_fixture as T  # noqa: E402
from edgeprobation.hopmend import diagnose  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
T.write_jsonl(out / "passages.jsonl", T.PASSAGES)
T.write_jsonl(out / "h2.jsonl", T.ROWS)
raise SystemExit(diagnose.main(["--graph", str(out / "h2.jsonl"), "--builder", "hippo", "--passages", str(out / "passages.jsonl"), "--out", str(out)]))
