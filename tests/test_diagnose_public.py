"""`hopmend diagnose` on invented graphs: the three builders, the output files and the two refusals a user is most likely to meet. $0."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagnose_fixture import PASSAGES, ROWS, write_jsonl, write_lightrag  # noqa: E402
from edgeprobation.hopmend import serve  # noqa: E402

OUTPUTS = ("diagnose-report.json", "diagnose-summary.txt", "diagnose-report.html")


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = serve.main(["diagnose", *args])
    return code, out.getvalue(), err.getvalue()


class DiagnoseOnInventedGraphs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        self.passages = write_jsonl(self.d / "passages.jsonl", PASSAGES)
        self.rows = write_jsonl(self.d / "rows.jsonl", ROWS)

    def report(self, out):
        for name in OUTPUTS:
            self.assertTrue((out / name).is_file(), name)
        return json.loads((out / "diagnose-report.json").read_text(encoding="utf-8"))

    def causes(self, rep):
        return {c["cause_id"]: c for c in rep["causes"]}

    def test_row_file_with_both_row_builders(self):
        for builder in ("hippo", "kggen"):
            out = self.d / f"out-{builder}"
            code, text, err = run_cli("--graph", str(self.rows), "--builder", builder, "--passages", str(self.passages), "--out", str(out))
            self.assertEqual(code, 0, err)
            rep = self.report(out)
            self.assertEqual(rep["builder"], builder)
            self.assertEqual(set(self.causes(rep)), {"DET-REL", "D1-BURIED"})
            self.assertGreaterEqual(self.causes(rep)["D1-BURIED"]["count"], 1)  # "qelm" inside "port qelm"
            self.assertIn("This order has not been validated", text)

    def test_lightrag_directory(self):
        write_lightrag(self.d / "lr")
        out = self.d / "out-lr"
        code, _, err = run_cli("--graph", str(self.d / "lr"), "--builder", "lightrag", "--passages", str(self.passages), "--out", str(out))
        self.assertEqual(code, 0, err)
        rep = self.report(out)
        self.assertEqual(rep["stats"]["nodes"], 6)
        self.assertEqual(rep["stats"]["edges"], 4)

    def test_without_passages_the_relation_detector_is_not_run_not_zero(self):
        out = self.d / "out-np"
        code, _, err = run_cli("--graph", str(self.rows), "--builder", "hippo", "--out", str(out))
        self.assertEqual(code, 0, err)
        det = self.causes(self.report(out))["DET-REL"]
        self.assertEqual(det["status"], "not_run")
        self.assertIsNone(det["count"])

    def test_strict_builder_refuses_a_row_without_entities(self):
        bad = write_jsonl(self.d / "bad.jsonl", [{"passage_id": "p1", "triples": [["a", "r", "b"]]}])
        code, _, err = run_cli("--graph", str(bad), "--builder", "kggen", "--out", str(self.d / "out-bad"))
        self.assertNotEqual(code, 0)
        self.assertFalse((self.d / "out-bad" / "diagnose-report.json").exists())

    def test_duplicate_passage_id_is_refused(self):
        dup = write_jsonl(self.d / "dup.jsonl", [ROWS[0], ROWS[0]])
        code, _, _ = run_cli("--graph", str(dup), "--builder", "hippo", "--out", str(self.d / "out-dup"))
        self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
