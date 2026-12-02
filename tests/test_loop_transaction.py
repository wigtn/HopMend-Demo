import unittest
from pathlib import Path

from edgeprobation.loop import impact
from edgeprobation.loop import transaction as tx
from edgeprobation.loop.state import (DEPRECATED, MAIN, PROBATION, State, StateError, extracted_edge_id,
                                      inferred_edge_id, mention_id)

P = "p1"


def ex(s, p_label, o, status, pid):
    return {"edge_id": extracted_edge_id(s, p_label, o, P), "kind": "EXTRACTED", "pid": pid, "p_label": p_label,
            "status": status, "s_mention": s, "o_mention": o, "passage_id": P, "round_added": 1}


def fixture():
    st = State()
    for n, label in (("n_ann", "Ann"), ("n_paris", "Paris"), ("n_lyon", "Lyon"), ("n_bob", "Bob"), ("n_fr", "France")):
        st.nodes[n] = {"label": label, "source_passage_ids": [P]}
    for m, n in (("Ann", "n_ann"), ("Ann Smith", "n_ann"), ("Paris", "n_paris"), ("Lyon", "n_lyon"), ("Bob", "n_bob"),
                 ("France", "n_fr")):
        st.assignment_log.append({"mention_id": mention_id(P, m), "node_id": n, "cause": "LINK", "round": 1})
    edges = [ex("Ann", "place of birth", "Paris", MAIN, "P19"), ex("Ann Smith", "place of birth", "Lyon", PROBATION, "P19"),
             ex("Bob", "spouse", "Ann", MAIN, "P26"), ex("Paris", "country", "France", MAIN, "P17"),
             ex("Bob", "employer", "France", DEPRECATED, "P108")]
    for e in edges:
        st.check_edge(e)
        st.edges[e["edge_id"]] = e
    ev = [edges[0]["edge_id"], edges[3]["edge_id"]]
    inf = {"edge_id": inferred_edge_id("n_ann", "P27", "n_fr", "r1", ev), "kind": "INFERRED", "pid": "P27",
           "p_label": "country of citizenship", "status": PROBATION, "s_node": "n_ann", "o_node": "n_fr",
           "rule_id": "r1", "evidence_edge_ids": ev, "round_added": 1}
    st.check_edge(inf)
    st.edges[inf["edge_id"]] = inf
    return st, [e["edge_id"] for e in edges], inf["edge_id"]


def impact_fn(before, after, changed):
    return impact.snapshot(before, after, changed)


class Ops(unittest.TestCase):
    def setUp(self):
        self.st, self.e, self.inf = fixture()
        new = ex("Ann", "place of birth", "Lyon", MAIN, "P19")
        new.pop("status")
        self.cases = {
            "ADD": [{"op": "ADD", "edge": {k: v for k, v in self.st.edges[self.e[1]].items() if k != "status"}}],
            "REPLACE": [{"op": "REPLACE", "target": self.e[0], "edge": new}],
            "DEPRECATE": [{"op": "DEPRECATE", "target": self.e[0]}],
            "RESTORE": [{"op": "RESTORE", "target": self.e[4]}],
            "RELINK": [{"op": "RELINK", "mention_id": mention_id(P, "Ann Smith"), "node_id": "n_bob"}],
            "SPLIT_ENTITY": [{"op": "SPLIT_ENTITY", "node_id": "n_ann", "new_node": {"node_id": "n_ann2", "label": "Ann Smith"},
                              "mention_ids": [mention_id(P, "Ann Smith")]}],
        }

    def commit(self, st, edits, at="t1"):
        sealed = tx.preview(st, edits, impact=impact_fn)
        return tx.commit(st, sealed, edits, actor="test", at=at, impact=impact_fn), sealed

    def test_each_op_commit_equals_preview_and_non_targets_unchanged(self):
        self.assertEqual(set(self.cases), set(tx.OPS))
        for op, edits in self.cases.items():
            with self.subTest(op=op):
                before = self.st.edge_hashes()
                (after, audit), sealed = self.commit(self.st, edits)
                self.assertEqual(after.state_hash(), sealed["state_hash_after"])
                self.assertEqual(audit["preview_hash"], sealed["preview_hash"])
                self.assertEqual(audit["schema_version"], "loop-audit/v1")
                self.assertNotIn("query_id", audit)
                ah = after.edge_hashes()
                changed = {i for i in set(before) | set(ah) if before.get(i) != ah.get(i)}
                self.assertEqual(changed, set(sealed["changed_edge_ids"]))
                self.assertTrue(changed)
                for i in set(before) - changed:
                    self.assertEqual(before[i], ah[i])

    def test_each_op_stale_and_tampered_are_refused(self):
        for op, edits in self.cases.items():
            with self.subTest(op=op):
                sealed = tx.preview(self.st, edits, impact=impact_fn)
                moved = self.st.copy()  # someone else changed the KG
                other = [{"op": "DEPRECATE", "target": self.e[2]}]
                moved, _ = tx.commit(moved, tx.preview(moved, other), other, actor="x", at="t0")
                with self.assertRaises(StateError) as cm:
                    tx.commit(moved, sealed, edits, actor="test", at="t1", impact=impact_fn)
                self.assertEqual(cm.exception.code, "STALE_PREVIEW")
                self.assertIn("the KG changed after the preview", str(cm.exception))
                self.assertIn(sealed["state_hash_before"][:12], str(cm.exception))
                bad = dict(sealed, state_hash_after="0" * 64)
                with self.assertRaises(StateError) as cm:
                    tx.commit(self.st, bad, edits, actor="test", at="t1", impact=impact_fn)
                self.assertEqual(cm.exception.code, "TAMPERED_PREVIEW")
                with self.assertRaises(StateError) as cm:  # edits swapped after the preview
                    tx.commit(self.st, sealed, [{"op": "DEPRECATE", "target": self.e[3]}], actor="test", at="t1",
                              impact=impact_fn)
                self.assertEqual(cm.exception.code, "TAMPERED_PREVIEW")

    def test_each_op_single_revert_restores_the_state(self):
        for op, edits in self.cases.items():
            with self.subTest(op=op):
                (after, audit), _ = self.commit(self.st, edits)
                ids = audit["edit_ids"]
                sealed = tx.preview_revert(after, [audit], ids, impact=impact_fn)
                back, raudit = tx.commit_revert(after, sealed, [audit], ids, actor="test", at="t2", impact=impact_fn)
                self.assertEqual(back.state_hash(), self.st.state_hash())
                self.assertEqual(raudit["op"], "REVERT")
                with self.assertRaises(StateError) as cm:
                    tx.preview_revert(back, [audit, raudit], ids)
                self.assertEqual(cm.exception.code, "ALREADY_REVERTED")

    def test_batch_revert_and_selective_revert_keep_other_edits(self):
        log = []
        st = self.st
        for name in ("DEPRECATE", "SPLIT_ENTITY", "RESTORE"):
            (st, audit), _ = self.commit(st, self.cases[name], at=name)
            log.append(audit)
        only_split = log[1]["edit_ids"]
        back, _ = tx.commit_revert(st, tx.preview_revert(st, log, only_split), log, only_split, actor="t", at="r1")
        self.assertEqual(back.edges[self.e[0]]["status"], DEPRECATED)  # other edits kept
        self.assertEqual(back.edges[self.e[4]]["status"], MAIN)
        self.assertNotIn("n_ann2", back.nodes)
        batch = log[0]["edit_ids"] + log[2]["edit_ids"]
        back2, _ = tx.commit_revert(back, tx.preview_revert(back, log, batch), log, batch, actor="t", at="r2")
        self.assertEqual(back2.state_hash(), self.st.state_hash())

    def test_batch_revert_of_events_touching_one_edge(self):
        (st, a1), _ = self.commit(self.st, self.cases["DEPRECATE"], at="a")
        restore = [{"op": "RESTORE", "target": self.e[0]}]
        (st, a2), _ = self.commit(st, restore, at="b")
        ids = a1["edit_ids"] + a2["edit_ids"]
        back, _ = tx.commit_revert(st, tx.preview_revert(st, [a1, a2], ids), [a1, a2], ids, actor="t", at="c")
        self.assertEqual(back.state_hash(), self.st.state_hash())

    def test_tampered_impact_snapshot_is_refused(self):
        edits = self.cases["DEPRECATE"]
        sealed = tx.preview(self.st, edits, impact=impact_fn)
        bad = dict(sealed, impact_snapshot={**sealed["impact_snapshot"], "paths": 0})
        with self.assertRaises(StateError) as cm:
            tx.commit(self.st, bad, edits, actor="t", at="x", impact=impact_fn)
        self.assertEqual(cm.exception.code, "TAMPERED_PREVIEW")

    def test_revert_conflict_and_bad_transitions(self):
        (st, a1), _ = self.commit(self.st, self.cases["DEPRECATE"], at="a")
        restore = [{"op": "RESTORE", "target": self.e[0]}]
        (st, a2), _ = self.commit(st, restore, at="b")
        with self.assertRaises(StateError) as cm:
            tx.preview_revert(st, [a1, a2], a1["edit_ids"])
        self.assertEqual(cm.exception.code, "REVERT_CONFLICT")
        for edits, code in (([{"op": "RESTORE", "target": self.e[0]}], "BAD_TRANSITION"),
                            ([{"op": "ADD", "edge": {k: v for k, v in self.st.edges[self.e[4]].items() if k != "status"}}], "BAD_TRANSITION"),
                            ([{"op": "SPLIT_ENTITY", "node_id": "n_paris", "new_node": {"node_id": "x", "label": "x"},
                               "mention_ids": [mention_id(P, "Paris")]}], "BAD_SPLIT"),
                            ([{"op": "DELETE", "target": self.e[0]}], "BAD_OP")):
            with self.assertRaises(StateError) as cm:
                tx.preview(self.st, edits)
            self.assertEqual(cm.exception.code, code)
        self.assertEqual(tx.PROPOSAL_TO_OP["DELETE"], "DEPRECATE")

    def test_split_moves_only_edges_of_moved_mentions(self):
        (after, _), sealed = self.commit(self.st, self.cases["SPLIT_ENTITY"])
        self.assertEqual(set(sealed["changed_edge_ids"]), {self.e[1]})  # the "Ann Smith" edge only
        self.assertEqual(after.endpoints(after.edges[self.e[1]])[0], "n_ann2")
        self.assertEqual(after.endpoints(after.edges[self.e[0]])[0], "n_ann")

    def test_fact_status_follows_latest_edit(self):
        e_dup = ex("Ann Smith", "place of birth", "Paris", PROBATION, "P19")  # same fact key as e[0]
        self.st.edges[e_dup["edge_id"]] = e_dup
        self.assertEqual(self.st.fact_status()[("n_ann", "P19", "n_paris")], MAIN)  # e[0] MAIN, no edits yet
        (st, _), _ = self.commit(self.st, [{"op": "DEPRECATE", "target": e_dup["edge_id"]}])
        self.assertEqual(st.fact_status()[("n_ann", "P19", "n_paris")], DEPRECATED)

    def test_files_round_trip(self):
        import tempfile
        (after, _), _ = self.commit(self.st, self.cases["SPLIT_ENTITY"])
        with tempfile.TemporaryDirectory() as d:
            after.write(Path(d) / "r1")
            self.assertEqual(State.read(Path(d) / "r1").state_hash(), after.state_hash())


class Impact(unittest.TestCase):
    def test_paths_through_a_step(self):
        g = impact.FactGraph([("A", "P", "B"), ("B", "P", "C"), ("C", "P", "D"), ("D", "P", "E")])
        self.assertEqual(g.paths_through("B", "C", k=4), (6, False))
        self.assertEqual(g.paths_through("B", "C", k=2), (3, False))
        self.assertEqual(g.paths_through("B", "C", k=4, cap=3), (3, True))  # capped is reported

    def test_cycles_do_not_repeat_nodes(self):
        g = impact.FactGraph([("A", "P", "B"), ("B", "P", "A")])
        self.assertEqual(g.paths_through("A", "B", k=4), (1, False))

    def test_inferred_dependents_in_snapshot(self):
        st, e, inf = fixture()
        snap = impact.snapshot(st, st, [e[0]])
        self.assertEqual(snap["inferred_edges"], [inf])
        # Ann->Paris, Bob->Ann->Paris, Ann->Paris->France, Bob->Ann->Paris->France
        self.assertEqual(snap["edges"][0]["paths"], 4)


class GoldFree(unittest.TestCase):
    def test_loop_code_has_no_gold_keys(self):
        root = Path(__file__).resolve().parents[1] / "src" / "edgeprobation" / "loop"
        for path in root.rglob("*.py"):
            text = path.read_text()
            for key in ("chain_qids", "chain_pids", "entity_identity", "wikidata-snapshot", "mention-identity"):
                self.assertNotIn(key, text, f"{path.name} mentions {key}")


if __name__ == "__main__":
    unittest.main()
