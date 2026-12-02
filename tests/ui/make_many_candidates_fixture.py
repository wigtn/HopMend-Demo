"""Writes a synthetic no-answer-mode graph with many candidates and its report (invented names, $0).  usage: make_many_candidates_fixture.py <out dir> [passages]"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from edgeprobation.hopmend import diagnose  # noqa: E402

out = Path(sys.argv[1])
n = int(sys.argv[2]) if len(sys.argv) > 2 else 120
out.mkdir(parents=True, exist_ok=True)


def word(i: int) -> str:
    """Three letters, a different word for each number below 17576."""
    s = ""
    for _ in range(3):
        s = "abcdefghijklmnopqrstuvwxyz"[i % 26] + s
        i //= 26
    return s


passages, rows = [], []
for i in range(n):
    a, b, c = f"vel{word(i)}", f"tor{word(i)}", f"mir{word(i)}"
    # a and b are named in one sentence and no edge joins them: one missing-relation candidate per passage
    passages.append({"passage_id": f"q{i}", "title": f"Note {i}", "text": f"{a.capitalize()} met {b.capitalize()} at the fair. {b.capitalize()} lives in {c.capitalize()}. {a.capitalize()} trades with {c.capitalize()}."})
    rows.append({"passage_id": f"q{i}", "entities": [a, b, c], "triples": [[b, "lives in", c], [a, "trades with", c]]})
    # a longer node name that holds the name a: one buried-name candidate per passage
    passages.append({"passage_id": f"h{i}", "title": f"Port {a}", "text": f"Port {a.capitalize()} faces {c.capitalize()}."})
    rows.append({"passage_id": f"h{i}", "entities": [f"port {a}", c], "triples": [[f"port {a}", "faces", c]]})
(out / "passages.jsonl").write_text("".join(json.dumps(x) + "\n" for x in passages), encoding="utf-8")
(out / "h2.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
raise SystemExit(diagnose.main(["--graph", str(out / "h2.jsonl"), "--builder", "hippo", "--passages", str(out / "passages.jsonl"), "--out", str(out), "--max-candidates", "1000"]))
