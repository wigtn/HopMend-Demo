"""Invented graphs and passages shared by the diagnose tests and the browser-test fixture script. $0, no real data."""
import json
from pathlib import Path

PASSAGES = [
    {"passage_id": "p1", "title": "Port Qelm", "text": "Port Qelm is a harbour town. The Qelm Authority runs the harbour. Port Qelm lies in Zorvia."},
    {"passage_id": "p2", "title": "Qelm", "text": "Qelm was founded by Ivo Marr."},
    {"passage_id": "p3", "title": "Ivo Marr", "text": "Ivo Marr served in Zorvia. He was born in Tarn. Zorvia borders Tarn."},
    {"passage_id": "p4", "title": "Empty", "text": "Nothing was extracted from this passage."},
]
ROWS = [
    {"passage_id": "p1", "entities": ["port qelm", "zorvia"], "triples": [["port qelm", "lies in", "zorvia"]]},
    {"passage_id": "p2", "entities": ["qelm", "ivo marr"], "triples": [["qelm", "founded by", "ivo marr"]]},
    {"passage_id": "p3", "entities": ["ivo marr", "tarn", "zorvia"], "triples": [["ivo marr", "born in", "tarn"], ["zorvia", "borders", "tarn"]]},
    {"passage_id": "p4", "entities": [], "triples": []},
]


def write_jsonl(path: Path, rows) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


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


def node(nid, fp):
    return (f'    <node id="{nid}"><data key="d0">{nid}</data><data key="d1">place</data><data key="d2">{nid} d</data>'
            f'<data key="d4">{fp}</data><data key="d5">100</data></node>\n')


def edge(s, o, fp, kw):
    return (f'    <edge source="{s}" target="{o}"><data key="d7">1.0</data><data key="d8">{s} {o}</data><data key="d9">{kw}</data>'
            f'<data key="d11">{fp}</data><data key="d12">100</data></edge>\n')


def write_lightrag(d: Path) -> None:
    d.mkdir()
    body = (node("Port Qelm", "p1") + node("Zorvia", "p1&lt;SEP&gt;p3") + node("Qelm", "p2") + node("Ivo Marr", "p2&lt;SEP&gt;p3")
            + node("Tarn", "p3") + node("Lonely Rock", "p4")
            + edge("Port Qelm", "Zorvia", "p1", "lies in") + edge("Qelm", "Ivo Marr", "p2", "founded by")
            + edge("Ivo Marr", "Tarn", "p3", "born in") + edge("Zorvia", "Tarn", "p3", "borders"))
    (d / "graph_chunk_entity_relation.graphml").write_text(GRAPHML_HEAD + body + "  </graph>\n</graphml>\n", encoding="utf-8")
