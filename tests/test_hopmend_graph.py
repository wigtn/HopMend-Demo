"""FR-01 graph loaders (PRD r5 §3): HippoRAG h2 jsonl, LightRAG graphml, loop state -> one representation.

Synthetic fixtures only; nothing here reads data/."""

import json
import tempfile
import unittest
from pathlib import Path

from edgeprobation.hopmend import acceptance
from edgeprobation.hopmend.graph import GraphLoadError, hippo_normalize, load_hippo, load_lightrag, load_loop
from edgeprobation.loop.state import MAIN, State, extracted_edge_id, mention_id


def write_jsonl(path: Path, rows: list) -> Path:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return path


H2_ROWS = [
    {"passage_id": "p1", "entities": ["alice", "bob"], "triples": [["alice", "knows", "bob"]]},
    {"passage_id": "p2", "entities": ["alice", "bob", "carol", "x"],
     "triples": [["bob", "met", "carol"], ["alice", "knows", "bob"]]},
    {"passage_id": "p3", "entities": [], "triples": []},
]
OFFICIAL_ROWS = [
    {"passage_id": "p1", "entities": ["Alice", "Bob", "Feb 2002"],
     "triples": [["Alice", "knows", "Bob"], ["Alice", "knows", "ALICE!"]]},
    {"passage_id": "p2", "entities": ["Carol"],
     "triples": [["Bob", " met ", "Carol"], ["Alice", "knows", "Bob"], ["Alice", "knows", "Bob"]]},
    {"passage_id": "p3", "entities": ["Zed"], "triples": []},
]


class HippoNormalizeTest(unittest.TestCase):
    def test_team_rule(self):
        self.assertEqual(hippo_normalize("Cesc Fàbregas"), "cesc f bregas")
        self.assertEqual(hippo_normalize("Ferdinand Daučík"), "ferdinand dau k")  # two removed chars, one space
        self.assertEqual(hippo_normalize("St.  Louis"), "st louis")
        self.assertEqual(hippo_normalize("2006–07 season"), "2006 07 season")
        self.assertEqual(hippo_normalize("Eto'o"), "eto o")
        self.assertEqual(hippo_normalize("—"), "[]")
        self.assertEqual(hippo_normalize("[]"), "[]")  # fixed point, so h2 files can be checked


class HippoLoaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.h2 = write_jsonl(d / "h2-base.jsonl", H2_ROWS)
        self.official = write_jsonl(d / "openie.jsonl", OFFICIAL_ROWS)
        self.passages = write_jsonl(d / "passages.jsonl", [{"passage_id": p} for p in ("p1", "p2", "p3")])

    def tearDown(self):
        self.tmp.cleanup()

    def test_counts(self):
        g = load_hippo(self.h2)
        c = g.counts()
        self.assertEqual((c["nodes"], c["edges"], c["passages"], c["passages_with_nodes"]), (3, 2, 3, 2))
        self.assertEqual(c["edge_passage_rows"], 3)  # the alice-knows-bob fact is in two passages
        self.assertEqual(c["node_passage_pairs"], 5)
        self.assertEqual(g.meta["counts"]["triple_rows"], 3)
        self.assertEqual(g.meta["counts"]["unique_facts"], 2)
        e = g.edges_between("h:alice", "h:bob")
        self.assertEqual([x.passages for x in e], [("p1", "p2")])
        self.assertEqual(g.passage_nodes["p2"], {"h:alice", "h:bob", "h:carol"})
        self.assertNotIn("p3", g.passage_nodes)
        self.assertIn("p3", g.passages)
        self.assertEqual(g.passage_extra_mentions, {"p2": {"x"}})
        self.assertEqual(g.passage_forms["p1"]["h:alice"], {"alice"})
        self.assertEqual(g.validate(), [])

    def test_edges_between_and_neighbors_ignore_direction(self):
        g = load_hippo(self.h2)
        self.assertEqual(g.edges_between({"h:carol"}, {"h:bob"}), g.edges_between({"h:bob"}, {"h:carol"}))
        self.assertEqual(len(g.edges_between({"h:carol"}, {"h:bob"})), 1)
        self.assertEqual(g.neighbors("h:carol"), {"h:bob"})
        self.assertEqual(g.neighbors("h:bob"), {"h:alice", "h:carol"})
        self.assertEqual(g.out_neighbors("h:bob"), {"h:carol"})
        self.assertEqual(g.out_neighbors("h:carol"), frozenset())
        self.assertEqual(g.edges_between({"h:alice"}, {"h:carol"}), [])
        both = g.edges_between({"h:alice", "h:carol"}, {"h:bob"})
        self.assertEqual(len(both), 2)  # each edge once

    def test_official_surfaces_attached(self):
        g = load_hippo(self.h2, self.official, self.passages)
        off = g.meta["official_openie"]
        self.assertEqual(off["triples"], 5)
        self.assertEqual(off["triples_self_loop_after_normalization"], 1)
        self.assertEqual(off["triples_matching_a_fact_of_the_passage"], 4)  # relation " met " strips to "met"
        self.assertEqual(off["triple_match_rate"], 1.0)
        self.assertEqual(off["node_passage_pairs_with_original_surface"], 5)
        self.assertEqual(g.passage_forms["p1"]["h:alice"], {"Alice", "ALICE!"})
        self.assertEqual(g.passage_forms["p2"]["h:carol"], {"Carol"})
        self.assertEqual(g.nodes["h:alice"].forms, ["ALICE!", "Alice"])
        self.assertEqual(g.passage_extra_mentions["p1"], {"Feb 2002"})
        self.assertEqual(g.passage_extra_mentions["p3"], {"Zed"})
        self.assertEqual(g.meta["passages_check"]["h2_passages_not_in_passages_jsonl"], 0)
        self.assertEqual(g.validate(), [])

    def test_unmatched_surface_keeps_normalized_form_and_is_counted(self):
        rows = [dict(r) for r in OFFICIAL_ROWS]
        rows[1] = {"passage_id": "p2", "entities": [], "triples": [["Bob", "met", "Caroline"], ["Alice", "knows", "Bob"]]}
        official = write_jsonl(Path(self.tmp.name) / "openie2.jsonl", rows)
        g = load_hippo(self.h2, official)
        off = g.meta["official_openie"]
        self.assertEqual(off["node_passage_pairs_with_original_surface"], 4)
        self.assertEqual(off["surface_match_rate"], 0.8)
        self.assertEqual(off["triples_without_matching_fact"], 1)
        self.assertEqual(g.passage_forms["p2"]["h:carol"], {"carol"})
        self.assertEqual(g.validate(), [])

    def test_malformed_input_raises(self):
        bad = write_jsonl(Path(self.tmp.name) / "bad.jsonl", [{"passage_id": "p1", "triples": [["a", "b"]]}])
        with self.assertRaises(GraphLoadError):
            load_hippo(bad)
        dup = write_jsonl(Path(self.tmp.name) / "dup.jsonl", [H2_ROWS[0], H2_ROWS[0]])
        with self.assertRaises(GraphLoadError):
            load_hippo(dup)

    def test_not_normalized_endpoint_is_a_warning(self):
        rows = [{"passage_id": "p1", "entities": [], "triples": [["Alice", "knows", "bob"]]}]
        g = load_hippo(write_jsonl(Path(self.tmp.name) / "raw.jsonl", rows))
        self.assertEqual(g.meta["counts"]["endpoints_not_normalized"], 1)
        self.assertTrue(g.meta["warnings"])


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


def node_xml(nid: str, file_path: str, created: int = 100, etype: str = "location") -> str:
    return (f'    <node id="{nid}"><data key="d0">{nid}</data><data key="d1">{etype}</data>'
            f'<data key="d2">{nid} description</data><data key="d4">{file_path}</data>'
            f'<data key="d5">{created}</data></node>\n')


def edge_xml(s: str, o: str, file_path: str, keywords: str = "located in") -> str:
    return (f'    <edge source="{s}" target="{o}"><data key="d7">1.0</data><data key="d8">{s} and {o}</data>'
            f'<data key="d9">{keywords}</data><data key="d11">{file_path}</data><data key="d12">100</data></edge>\n')


TRUNC = "&lt;SEP&gt;...truncated...(KEEP Old)"


class LightragLoaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name) / "lightrag"
        self.d.mkdir()
        self.passages = write_jsonl(Path(self.tmp.name) / "passages.jsonl",
                                    [{"passage_id": p} for p in ("pa", "pb", "pc", "pd", "pe", "pf")])

    def tearDown(self):
        self.tmp.cleanup()

    def write_graph(self, extra_edge: str = "") -> None:
        body = (node_xml("Paris", "pa&lt;SEP&gt;pb" + TRUNC, created=150)
                + node_xml("Louvre", "pc", etype="artifact")
                + node_xml("France", "pa&lt;SEP&gt;pd&lt;SEP&gt;pe")
                + edge_xml("Louvre", "Paris", "pc")
                + edge_xml("Paris", "France", "pa&lt;SEP&gt;pe", keywords="capital of")
                + extra_edge)
        (self.d / "graph_chunk_entity_relation.graphml").write_text(GRAPHML_HEAD + body + "  </graph>\n</graphml>\n",
                                                                     encoding="utf-8")

    def write_store(self, paris_update: int = 140) -> None:
        store = {
            "Paris": {"chunk_ids": ["pa-chunk-000", "pb-chunk-000", "pc-chunk-000", "pe-chunk-001"], "count": 4,
                      "update_time": paris_update},
            "Louvre": {"chunk_ids": ["pc-chunk-000"], "count": 1, "update_time": 100},
            "France": {"chunk_ids": ["pa-chunk-000", "pd-chunk-000"], "count": 2, "update_time": 100},
            "Ghost": {"chunk_ids": ["pf-chunk-000"], "count": 1, "update_time": 999},
        }
        (self.d / "kv_store_entity_chunks.json").write_text(json.dumps(store), encoding="utf-8")

    def test_counts_and_truncated_recovery(self):
        self.write_graph()
        self.write_store()
        g = load_lightrag(self.d, self.passages)
        c = g.counts()
        self.assertEqual((c["nodes"], c["edges"], c["passages"], c["passages_with_nodes"]), (3, 2, 6, 5))
        self.assertEqual(g.nodes["Paris"].passages, {"pa", "pb", "pc", "pe"})
        self.assertEqual(g.nodes["Louvre"].type, "artifact")
        rec = g.meta["file_path_recovery"]
        self.assertEqual(rec["truncated_nodes"], ["Paris"])
        self.assertEqual(rec["unrecovered"], [])
        self.assertEqual(rec["per_node"]["Paris"]["recovered_passages"], 4)
        self.assertEqual(rec["recovered_after_graphml_snapshot"], [])
        self.assertEqual(g.meta["counts"]["unknown_passage_ids_nodes"], 0)
        self.assertEqual(g.meta["counts"]["edge_passage_endpoint_pairs_not_in_node_passages"], 0)
        self.assertEqual(g.meta["counts"]["edge_passage_endpoint_pairs_not_in_node_passages_before_recovery"], 2)
        self.assertEqual(g.passage_forms["pc"], {"Louvre": {"Louvre"}, "Paris": {"Paris"}})
        self.assertEqual(g.validate(), [])

    def test_extra_store_entities_ignored(self):
        self.write_graph()
        self.write_store()
        g = load_lightrag(self.d, self.passages)
        self.assertNotIn("Ghost", g.nodes)
        self.assertNotIn("pf", g.passage_nodes)
        self.assertEqual(g.meta["file_path_recovery"]["store_entities_not_in_graphml"], ["Ghost"])
        self.assertTrue(any("not in the graphml" in w for w in g.meta["warnings"]))

    def test_edges_between_undirected(self):
        self.write_graph()
        self.write_store()
        g = load_lightrag(self.d, self.passages)
        fwd = g.edges_between("Louvre", "Paris")
        self.assertEqual(fwd, g.edges_between("Paris", "Louvre"))
        self.assertEqual(len(fwd), 1)
        self.assertEqual((fwd[0].s, fwd[0].o, fwd[0].rel, fwd[0].passages, fwd[0].weight),
                         ("Louvre", "Paris", "located in", ("pc",), 1.0))
        self.assertEqual(g.out_neighbors("Paris"), {"France"})
        self.assertEqual(g.neighbors("Paris"), {"France", "Louvre"})

    def test_missing_store_leaves_node_unrecovered(self):
        self.write_graph()
        g = load_lightrag(self.d, self.passages)
        self.assertEqual(g.meta["file_path_recovery"]["unrecovered"], ["Paris"])
        self.assertEqual(g.nodes["Paris"].passages, {"pa", "pb"})
        self.assertTrue(g.meta["warnings"])

    def test_store_entry_newer_than_graphml_is_flagged(self):
        self.write_graph()
        self.write_store(paris_update=500)
        g = load_lightrag(self.d, self.passages)
        self.assertEqual(g.meta["file_path_recovery"]["recovered_after_graphml_snapshot"], ["Paris"])

    def test_unknown_passage_id_is_counted(self):
        self.write_graph(extra_edge=edge_xml("Louvre", "France", "pz"))
        self.write_store()
        g = load_lightrag(self.d, self.passages)
        self.assertEqual(g.meta["counts"]["unknown_passage_ids_edges"], 1)
        self.assertTrue(any("outside the passage universe" in p for p in g.validate()))


class LoopLoaderTest(unittest.TestCase):
    def test_loop_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            st = State()

            def add(p, s, rel, o=None, literal=None, assign=True):
                eid = extracted_edge_id(s, rel, o if o is not None else str(literal), p)
                st.edges[eid] = {"edge_id": eid, "kind": "EXTRACTED", "s_mention": s, "o_mention": o,
                                 "o_literal": literal, "passage_id": p, "p_label": rel, "pid": "P1", "status": MAIN}
                for m in ([s] + ([o] if (o is not None and assign) else [])):
                    node = "n:" + m.lower()
                    st.assignment_log.append({"mention_id": mention_id(p, m), "node_id": node, "cause": "LINK"})
                    st.nodes.setdefault(node, {"label": m, "source_passage_ids": []})
                return eid

            add("p1", "Alice", "knows", "Bob")
            add("p2", "Bob", "met", "Carol")
            add("p2", "Bob", "born", literal="1990")
            add("p3", "Carol", "likes", "Dave", assign=False)
            st.write(d)
            write_jsonl(d / "extractions.jsonl", [{"passage_id": p, "error": None} for p in ("p1", "p2", "p3", "p4")])
            g = load_loop(d)
            c = g.meta["counts"]
            self.assertEqual((c["edge_rows"], c["literal_object_rows"], c["object_unassigned_rows"], c["edges"]),
                             (4, 1, 1, 2))
            self.assertEqual(g.counts()["passages"], 4)
            self.assertEqual(set(g.nodes), {"n:alice", "n:bob", "n:carol"})
            self.assertEqual(g.passage_nodes["p3"], {"n:carol"})
            self.assertEqual(len(g.edges_between("n:carol", "n:bob")), 1)
            self.assertEqual(g.validate(), [])


class AcceptanceTest(unittest.TestCase):
    def test_missing_expected_value_cannot_pass(self):
        ch = acceptance.Checks()
        self.assertFalse(ch.add("x", 0, None, "nowhere"))
        self.assertTrue(ch.add("y", 1, 1, "here"))
        self.assertEqual([f["id"] for f in ch.failures()], ["x"])

    def test_run_without_data_is_not_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            man = Path(tmp) / "manifest.json"
            man.write_text("{}", encoding="utf-8")
            report = acceptance.run(Path(tmp) / "root", man)
            self.assertFalse(report["valid"])
            self.assertTrue(report["failures"])

    def test_row_graph_folder_comes_from_the_manifest(self):
        root = Path("some") / "root"
        man = {"data_root": "frozen/inputs",
               "judgment_a": {"graphs": [{"graph": "frozen/inputs/setA/rows/h2-c1.jsonl"},
                                         {"graph": "frozen/inputs/setA/rows/h2-base.jsonl"}]}}
        self.assertEqual(acceptance._row_graph_dir(root, man), root / "setA" / "rows")
        self.assertEqual(acceptance._data_base(root, {}), "some/root")
        with self.assertRaises(ValueError):
            acceptance._row_graph_dir(root, {"data_root": "elsewhere", "judgment_a": man["judgment_a"]})


if __name__ == "__main__":
    unittest.main()
