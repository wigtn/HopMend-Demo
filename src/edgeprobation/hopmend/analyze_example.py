"""Invented example input for `hopmend analyze`, written from code: `hopmend example <new dir>`. $0, no real data.

The same invented places as the synthetic sample (Alma Vale, River Teth, Lake Orren, Norland, ...). The directory gets
  passages.jsonl   five passages
  rows.jsonl       the graph as one row per passage (use with --builder hippo or kggen)
  lightrag/        the same graph as a LightRAG working directory (use with --builder lightrag)
  chains.json      four chains: one broken by a missing relation, one connected, one split over two nodes of one entity,
                   one with two broken hops
  proposals.json   three repairs to try: a relation that connects the first chain, a merge that connects the third, and a
                   relation that repairs one hop of the fourth without connecting it
Node names differ between the two graph forms only in letter case (the row form is lower-cased, as that builder writes it).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

PASSAGES = [
    ("p1", "Alma Vale", "Alma Vale is a village in Norland. The village lies on the River Teth. The River Teth empties into the Whale Sea. It was founded in 1850."),
    ("p2", "River Teth", "The River Teth flows into Lake Orren. Lake Orren is the largest lake in Norland. Norland borders the Whale Sea."),
    ("p3", "Norland", "Norland is a country in the north. Its capital is Brightmoor."),
    ("p4", "Brightmoor", "Brightmoor city hosts the Royal Library. The capital is also home to the Royal Library."),
    ("p5", "Royal Library", "The Royal Library houses the Teth Archive."),
]
FACTS = [  # passage, subject, relation, object
    ("p1", "Alma Vale", "village in", "Norland"), ("p1", "River Teth", "empties into", "Whale Sea"),
    ("p2", "River Teth", "flows into", "Lake Orren"), ("p2", "Norland", "borders", "Whale Sea"),
    ("p3", "Norland", "capital", "Brightmoor"), ("p4", "Brightmoor city", "hosts", "Royal Library"),
    ("p5", "Royal Library", "houses", "Teth Archive"),
]
CHAINS = {"chains": [
    {"id": "syn-001", "question": "Which lake does the river near Alma Vale flow into?",
     "hops": [{"start": "Alma Vale", "answer": "River Teth", "passages": ["p1"]},
              {"start": "River Teth", "answer": "Lake Orren", "passages": ["p2"]}]},
    {"id": "syn-002", "question": "What is the capital of the country where Alma Vale is?",
     "hops": [{"start": "Alma Vale", "answer": "Norland", "passages": ["p1"]},
              {"start": "Norland", "answer": "Brightmoor", "passages": ["p3"]}]},
    {"id": "syn-003", "question": "Which archive does the library in the capital of Norland house?",
     "hops": [{"start": "Norland", "answer": "Brightmoor", "passages": ["p3"]},
              {"start": "Brightmoor city", "answer": "Royal Library", "passages": ["p4"], "same_entity_as_previous_answer": True},
              {"start": "Royal Library", "answer": "Teth Archive", "passages": ["p5"]}]},
    {"id": "syn-004", "question": "Which lake in Norland is linked to the Royal Library?",
     "hops": [{"start": "Alma Vale", "answer": "Norland", "passages": ["p1"]},
              {"start": "Norland", "answer": "Lake Orren", "passages": ["p2"]},
              {"start": "Lake Orren", "answer": "Royal Library", "passages": ["p2", "p5"]}]},
]}
PROPOSALS = {"proposals": [
    {"id": "add-teth", "kind": "add_relation", "subject": "Alma Vale", "relation": "lies on", "object": "River Teth",
     "evidence": {"passage": "p1", "text": "The village lies on the River Teth."}, "targets": [{"chain": "syn-001", "hop": 1}]},
    {"id": "add-orren", "kind": "add_relation", "subject": "Lake Orren", "relation": "lies in", "object": "Norland",
     "evidence": {"passage": "p2", "text": "Lake Orren is the largest lake in Norland."}, "targets": [{"chain": "syn-004", "hop": 2}]},
    {"id": "merge-brightmoor", "kind": "merge_nodes", "keep": "Brightmoor", "drop": "Brightmoor city",
     "evidence": {"passage": "p4", "text": "The capital is also home to the Royal Library."}, "targets": [{"chain": "syn-003", "hop": 2}]},
]}
# what `hopmend analyze` reports for the example chains with either graph form: (connected, causes needed)
EXPECTED = {"syn-001": (False, ["K5"]), "syn-002": (True, []), "syn-003": (False, ["K2"]), "syn-004": (False, ["K5"])}

GRAPHML_HEAD = """<?xml version='1.0' encoding='utf-8'?>
<graphml xmlns="http://graphml.graphdrawing.org/xmlns">
  <key id="d9" for="edge" attr.name="keywords" attr.type="string" />
  <key id="d8" for="edge" attr.name="description" attr.type="string" />
  <key id="d7" for="edge" attr.name="weight" attr.type="double" />
  <key id="d11" for="edge" attr.name="file_path" attr.type="string" />
  <key id="d12" for="edge" attr.name="created_at" attr.type="long" />
  <key id="d5" for="node" attr.name="created_at" attr.type="long" />
  <key id="d4" for="node" attr.name="file_path" attr.type="string" />
  <key id="d2" for="node" attr.name="description" attr.type="string" />
  <key id="d1" for="node" attr.name="entity_type" attr.type="string" />
  <key id="d0" for="node" attr.name="entity_id" attr.type="string" />
  <graph edgedefault="undirected">
"""


def rows() -> list[dict]:
    """One row per passage, names lower-cased as the row builders write them."""
    out = []
    for pid, _, _ in PASSAGES:
        triples = [[s.lower(), r, o.lower()] for p, s, r, o in FACTS if p == pid]
        out.append({"passage_id": pid, "entities": sorted({x for t in triples for x in (t[0], t[2])}), "triples": triples})
    return out


def graphml() -> str:
    node_p: dict[str, list[str]] = {}
    for p, s, _, o in FACTS:
        for n in (s, o):
            if p not in node_p.setdefault(n, []):
                node_p[n].append(p)
    body = "".join(f'    <node id="{escape(n)}"><data key="d0">{escape(n)}</data><data key="d1">place</data><data key="d2">{escape(n)}</data>'
                   f'<data key="d4">{escape("<SEP>".join(ps))}</data><data key="d5">100</data></node>\n' for n, ps in node_p.items())
    body += "".join(f'    <edge source="{escape(s)}" target="{escape(o)}"><data key="d7">1.0</data><data key="d8">{escape(s)} {escape(r)} {escape(o)}</data>'
                    f'<data key="d9">{escape(r)}</data><data key="d11">{p}</data><data key="d12">100</data></edge>\n' for p, s, r, o in FACTS)
    return GRAPHML_HEAD + body + "  </graph>\n</graphml>\n"


def write(out: str | Path) -> Path:
    """Write the example input files into the new directory `out`."""
    out = Path(out)
    out.mkdir(parents=True)                               # an existing directory is refused, nothing is overwritten
    def jl(items): return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in items)
    (out / "passages.jsonl").write_text(jl({"passage_id": p, "title": t, "text": x} for p, t, x in PASSAGES), encoding="utf-8")
    (out / "rows.jsonl").write_text(jl(rows()), encoding="utf-8")
    (out / "lightrag").mkdir()
    (out / "lightrag" / "graph_chunk_entity_relation.graphml").write_text(graphml(), encoding="utf-8")
    (out / "chains.json").write_text(json.dumps(CHAINS, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "proposals.json").write_text(json.dumps(PROPOSALS, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 1 or args[0].startswith("-"):
        print(__doc__.strip() + "\n\nusage: hopmend example <new directory>", file=sys.stderr if args != ["--help"] and args != ["-h"] else sys.stdout)
        return 0 if args in (["--help"], ["-h"]) else 2
    try:
        d = write(args[0])
    except FileExistsError:
        print(f"hopmend example: error: {args[0]!r} already exists; give a new path", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"hopmend example: error: the directory could not be written ({type(e).__name__})", file=sys.stderr)
        return 2
    print(f"wrote the invented example input to {d}\n"
          f"  hopmend analyze --graph {d}/rows.jsonl --builder hippo --passages {d}/passages.jsonl --chains {d}/chains.json "
          f"--proposals {d}/proposals.json --out <new sample dir>\n"
          f"  hopmend analyze --graph {d}/lightrag --builder lightrag --passages {d}/passages.jsonl --chains {d}/chains.json "
          f"--proposals {d}/proposals.json --out <new sample dir>")
    return 0
