"""Tests for HopMend gold chains (addendum 8 hop rules) and reader (iv) BM25."""
import json
import tempfile
import unittest
from pathlib import Path

from edgeprobation.hopmend import bm25 as B
from edgeprobation.hopmend import chains as C


def _w(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class TestMusiqueChains(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        root = Path(self.d.name)
        _w(root / "musique" / "questions.jsonl", [
            {"qid": "q1", "question": "Q1", "answer": "Venice", "type": "3hop1", "split": "dev", "support": ["p1", "p2", "p3"],
             "chain": [{"q": "La Silvia >> composer", "answer": "Vivaldi", "support": "p1"},
                       {"q": "#1 >> place of birth", "answer": "Venice", "support": "p2"},
                       {"q": "Where is #1 and #2 ?", "answer": "X", "support": "p3"}]},
            {"qid": "q2", "question": "Q2", "answer": "Y", "type": "2hop", "split": "dev", "support": ["p4", "p5"],
             "chain": [{"q": "Who wrote Green Book?", "answer": "Ann", "support": "p4"},
                       {"q": "Where was #1 born?", "answer": "Y", "support": "p5"}]},
            {"qid": "q3", "question": "Q3", "answer": "Z", "type": "2hop", "split": "final", "support": ["p6", "p7"],
             "chain": [{"q": "when do they give out the award", "answer": "May", "support": "p6"},
                       {"q": "What happens in #1 ?", "answer": "Z", "support": "p7"}]}])
        _w(root / "musique" / "run-hippo" / "qner.jsonl", [
            {"qid": "q1", "entities": []}, {"qid": "q2", "entities": ["Green", "Green Book"]}, {"qid": "q3", "entities": ["Oscar"]}])
        self.root = root

    def tearDown(self):
        self.d.cleanup()

    def test_rules(self):
        ch = {c["qid"]: c for c in C.musique_chains(self.root)}
        q1 = ch["q1"]
        self.assertEqual([h["id"] for h in q1["hops"]], ["h1", "h2", "h3a", "h3b"])
        self.assertEqual(q1["hops"][0]["a"], "La Silvia")                     # ">>" rule
        self.assertEqual(q1["hops"][2]["a"], "Vivaldi")                       # #1
        self.assertEqual(q1["hops"][3]["a"], "Venice")                        # #2
        self.assertEqual({(b["left"], b["right"]) for b in q1["bridges"]}, {("h1", "h2"), ("h1", "h3a"), ("h2", "h3b")})
        self.assertEqual(ch["q2"]["hops"][0]["a"], "Green Book")              # longest NER entity in the sub-question
        self.assertEqual(ch["q3"]["status"], "excluded")                      # no start entity
        self.assertEqual(ch["q3"]["excluded_reason"], "start_entity_undefined")
        self.assertEqual(q1["answer_passages"], ["p3"])

    def test_split_filter(self):
        self.assertEqual({c["qid"] for c in C.musique_chains(self.root, "dev")}, {"q1", "q2"})


class TestTwoWikiChains(unittest.TestCase):
    def test_hops_bridges_exclusions(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _w(root / "2wiki" / "passages.jsonl", [
                {"passage_id": "a", "title": "Polish-Russian War (film)", "text": "..."},
                {"passage_id": "b", "title": "Xawery Zulawski", "text": "..."},
                {"passage_id": "c", "title": "Mary of Burgundy, Duchess of Cleves", "text": "..."},
                {"passage_id": "d", "title": "Aas Ka Panchhi", "text": "..."}])
            _w(root / "2wiki" / "questions.jsonl", [
                {"qid": "c1", "question": "?", "answer": "Braunek", "type": "compositional", "split": "dev", "support": ["a", "b"]},
                {"qid": "c2", "question": "?", "answer": "Kalkar", "type": "compositional", "split": "dev", "support": ["b", "c"]},
                {"qid": "c3", "question": "?", "answer": "x", "type": "comparison", "split": "dev", "support": ["d"]},
                {"qid": "c4", "question": "?", "answer": "y", "type": "compositional", "split": "dev", "support": ["a"]}])
            ev = root / "ev.jsonl"
            _w(ev, [{"qid": "c1", "evidences": [["Polish-Russian War", "director", "Xawery Zulawski"],
                                                ["Xawery Zulawski", "mother", "Braunek"]]},
                    {"qid": "c2", "evidences": [["Xawery Zulawski", "mother", "Marie of Burgundy"],
                                                ["Mary of Burgundy, Duchess of Cleves", "place of death", "Kalkar"]]},
                    {"qid": "c3", "evidences": [["Aas Ka Panchhi", "publication date", "1961"]]},
                    {"qid": "c4", "evidences": [["Polish-Russian War", "director", "Q"]]}])
            man = root / "m.json"
            man.write_text(json.dumps({"judgment_b": {"support_coverage": {"questions_with_unprocessed_support_qids": ["c4"]}}}))
            ch = {c["qid"]: c for c in C.twowiki_chains(root, ev, man)}
        self.assertEqual(ch["c1"]["hops"][0]["passages"], ["a"])             # title without "(film)"
        self.assertEqual(ch["c1"]["bridges"], [{"left": "h1", "right": "h2", "entity": "Xawery Zulawski"}])
        self.assertEqual(ch["c1"]["answer_passages"], ["b"])
        self.assertEqual(ch["c2"]["hops"][1]["a_aliases"], ["Marie of Burgundy"])   # linear bridge across name variants
        self.assertEqual(ch["c3"]["excluded_reason"], "comparison")
        self.assertEqual(ch["c4"]["excluded_reason"], "support_not_processed")


class TestBM25(unittest.TestCase):
    def test_ranking_and_determinism(self):
        idx = B.BM25({"p1": "venice canal bridge", "p2": "rome forum", "p3": "venice venice carnival", "p0": "unrelated"})
        self.assertEqual(idx.top("venice", 2), ["p3", "p1"])
        self.assertEqual(idx.top("nothing here"), [])
        self.assertEqual(B.tokens("Ponte di Rialto, 1591!"), ["ponte", "di", "rialto", "1591"])

    def test_evaluate_metrics(self):
        ch = [{"qid": "q", "question": "venice bridge", "support": ["p1", "p2"], "answer_passages": ["p1"]}]
        rows, s = B.evaluate(ch, {"p1": "venice bridge", "p2": "rome", "p3": "x"})
        self.assertEqual(rows[0]["r5"], 0.5)
        self.assertTrue(rows[0]["answer_in_top5"])
        self.assertEqual(s["recall@5"], 50.0)


if __name__ == "__main__":
    unittest.main()
