"""The shipped MuSiQue development sample (samples/musique-dev/sample): it loads, holds development chains only, and its two proposals
behave as the paper's Section 4 says. $0, no network."""
import json
import tempfile
import unittest
from pathlib import Path

from edgeprobation.hopmend import contracts as C
from edgeprobation.hopmend import serve
from edgeprobation.hopmend.repair_service import RepairService

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "musique-dev" / "sample"
CASE_A, AUTHOR = "2hop__235471_565925", "pr-author-moby-grape"
CASE_B, GENERATED = "2hop__3131_3300", "pr-17f0d98560ae"
EXPECTED = {  # qid -> (connected, causes needed), as judged on the exported sub-graph
    "2hop__3131_3300": (False, ["K4", "K5"]), "2hop__63483_786853": (False, ["K5"]), "2hop__235471_565925": (False, ["K5"]),
    "2hop__107548_124896": (False, ["K4"]), "2hop__771477_149987": (False, ["K4"]), "2hop__304852_758385": (True, []),
    "2hop__502473_634689": (True, [])}


def apply(svc, pid, key):
    pv = svc.preview([pid])
    return pv, svc.commit([pid], pv["preview_hash"], key)


class MusiqueDevSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = C.load_sample(SAMPLE)

    def test_it_is_a_development_sample_with_the_seven_chains(self):
        m = self.sample.manifest
        self.assertEqual((m["source"], m["synthetic"], m["sample"], m["judgment_scope"]), ("dev-sample", False, True, "exported-subgraph"))
        self.assertEqual({r["qid"]: (r["connected"], sorted(r["need"])) for r in self.sample.chains}, EXPECTED)
        self.assertTrue(all(r["split"] == "dev" for r in self.sample.chains))

    def test_the_two_proposals_say_where_they_come_from(self):
        props = {p["proposal_id"]: p for p in self.sample.proposals}
        self.assertEqual(set(props), {AUTHOR, GENERATED})
        a, g = props[AUTHOR], props[GENERATED]
        self.assertEqual((a["generator"]["name"], a["generator"]["method"]), ("author-written", "manual"))
        self.assertEqual((a["gate"]["status"], a["gate"]["p3"]["state"], a["gate"]["p3"]["per_labeler"]), ("HUMAN_ONLY", "not_evaluated", []))
        self.assertEqual(a["fact"], {"s_mention": "Moby Grape", "rel": "released albums on", "o_mention": "Columbia Records"})
        self.assertEqual(a["targets"], [{"qid": CASE_A, "hop_id": "h2"}])
        self.assertEqual((g["gate"]["status"], g["gate"]["p3"]["state"]), ("HUMAN_ONLY", "failed"))
        self.assertEqual([(x["labeler_id"], x["correct"], x["wrong"], x["unsure"], x["n"]) for x in g["gate"]["p3"]["per_labeler"]],
                         [("L1", 109, 34, 7, 150), ("L2", 107, 43, 0, 150)])

    def test_the_evidence_span_is_in_its_passage_and_names_both_ends(self):
        a = next(p for p in self.sample.proposals if p["proposal_id"] == AUTHOR)
        ev = a["evidence"][0]
        passage = next(p for p in self.sample.graph["passages"] if p["passage_id"] == ev["passage_id"])
        self.assertIn(ev["text_span"], passage["text"])
        self.assertIn(a["fact"]["s_mention"], ev["text_span"])
        self.assertIn(a["fact"]["o_mention"], ev["text_span"])
        self.assertEqual(ev["text_span"], "Columbia Records in 1972 that compiles songs from three of Moby Grape's Columbia albums")

    def test_the_candidate_report_beside_the_sample_is_of_the_same_sub_graph_and_the_bare_command_finds_it(self):
        from edgeprobation.hopmend import diagnose
        path = serve._default_report(SAMPLE)
        self.assertEqual(path.resolve(), (SAMPLE.parent / "diagnose-report.json").resolve())
        rep = diagnose.load_report(path)
        g = self.sample.graph
        self.assertEqual((rep["stats"]["nodes"], rep["stats"]["edges"], rep["stats"]["passages_total"]), (len(g["nodes"]), len(g["edges"]), len(g["passages"])))
        ours = {p["passage_id"] for p in g["passages"]}
        cited = set()
        for cause in rep["causes"]:
            self.assertGreater(len(cause["candidates"]), 0)
            for c in cause["candidates"]:
                ev = c.get("evidence") or {}
                cited |= {x for x in (c.get("passage"), ev.get("host_passage"), ev.get("node_passage")) if x}
        self.assertTrue(cited and cited <= ours)
        self.assertIsNone(serve._default_report(SAMPLE / "nowhere" / "sample"))

    def test_case_a_the_author_written_relation_connects_the_chain_and_its_revert_breaks_it_again(self):
        with tempfile.TemporaryDirectory() as t:
            svc = RepairService(self.sample, t)
            self.assertFalse(svc.chain_view(CASE_A)["connected"])
            pv, ev = apply(svc, AUTHOR, "a")
            self.assertTrue(pv["paths_after"][CASE_A]["connected"])
            self.assertTrue(svc.chain_view(CASE_A)["connected"])
            rp = svc.revert_preview(ev["event_id"])
            svc.revert_commit(ev["event_id"], None, rp["preview_hash"], "ra")
            back = svc.chain_view(CASE_A)
            self.assertEqual((back["connected"], back["need"]), (False, ["K5"]))
            self.assertEqual(svc.state_hash(), svc.base_hash)

    def test_case_b_the_generated_relation_joins_hop_1_and_the_chain_stays_broken(self):
        with tempfile.TemporaryDirectory() as t:
            svc = RepairService(self.sample, t)
            pv, _ = apply(svc, GENERATED, "b")
            before, after = pv["paths_before"][CASE_B], pv["paths_after"][CASE_B]     # the preview already says it, before approval
            self.assertEqual((before["connected"], sorted(before["need"])), (False, ["K4", "K5"]))
            self.assertEqual((after["connected"], after["need"]), (False, ["K4"]))
            hops = {h["hop_id"]: h for h in svc.chain_view(CASE_B)["hops"]}
            self.assertTrue(hops["h1"]["fact"])
            self.assertEqual((hops["h2"]["fact"], hops["h2"]["tags"]), (False, ["K4"]))

    def test_the_sample_names_no_other_question_than_its_seven(self):
        text = "".join((SAMPLE / n).read_text(encoding="utf-8") for n in ("chains.jsonl", "proposals.jsonl", "research-summary.json"))
        import re
        self.assertEqual(set(re.findall(r"\b[234]hop\d?__[0-9_]+", text)), set(EXPECTED))

    def test_the_bare_command_finds_this_sample(self):
        self.assertEqual(serve._default_sample().resolve(), SAMPLE.resolve())

    def test_the_attribution_file_is_beside_the_sample_not_in_it(self):
        self.assertTrue((SAMPLE.parent / "ATTRIBUTION.md").is_file())
        self.assertEqual({p.name for p in SAMPLE.iterdir()},
                         {"manifest.json", "README.md", "chains.jsonl", "graph-view.json", "mapping.json", "proposals.jsonl", "research-summary.json"})
        json.loads((SAMPLE / "manifest.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
