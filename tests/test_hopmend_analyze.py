"""`hopmend analyze`, `hopmend example` and the export of applied repairs, on the invented example only. $0, no network."""
import ast
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from edgeprobation.hopmend import analyze as A, analyze_example as X, contracts as C, repair_export as RX, sample_fixture as F, serve
from edgeprobation.hopmend.api import create_app
from edgeprobation.hopmend.repair_service import RepairService

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "edgeprobation" / "hopmend"
FORMS = (("hippo", "rows.jsonl"), ("kggen", "rows.jsonl"), ("lightrag", "lightrag"))


def quiet(fn, *a):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(*a)
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ex = X.write(self.root / "example")

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, builder="hippo", graph="rows.jsonl", out="sample", chains=None, proposals="proposals.json", passages=None, scope="full"):
        return A.build(self.ex / graph, builder, passages or self.ex / "passages.jsonl", chains or self.ex / "chains.json", self.root / out,
                       (self.ex / proposals) if isinstance(proposals, str) else proposals, scope)

    def write_json(self, name, doc):
        p = self.root / name
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def chains_with(self, change):
        doc = json.loads(json.dumps(X.CHAINS))
        change(doc["chains"])
        return self.write_json("chains-changed.json", doc)

    def proposals_with(self, change):
        doc = json.loads(json.dumps(X.PROPOSALS))
        change(doc["proposals"])
        return self.write_json("proposals-changed.json", doc)

    def assert_nothing_written(self):
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.name.startswith("sample") or p.name.startswith(".")), [])


class ExampleToSample(Base):
    def test_each_graph_form_gives_a_sample_the_loader_accepts_with_the_expected_chains(self):
        verdicts = {}
        for builder, graph in FORMS:
            s = self.build(builder, graph, out=f"sample-{builder}")
            sample = C.load_sample(self.root / f"sample-{builder}")
            m = sample.manifest
            self.assertEqual((m["source"], m["synthetic"], m["sample"], m["judgment_scope"], m["provenance"]["dev_qids_sha256"]),
                             ("user-sample", False, True, "full-graph", None))
            self.assertEqual({r["split"] for r in sample.chains}, {"user"})
            self.assertEqual(sample.summary["metrics"], [])
            got = {r["qid"]: (r["connected"], r["need"]) for r in sample.chains}
            self.assertEqual(got, X.EXPECTED)
            verdicts[builder] = {r["qid"]: (r["connected"], r["need"], r["primary"], r["reach"], [b["state"] for b in r["bridges"]]) for r in sample.chains}
            self.assertEqual((s["chains"], s["connected"], s["broken"], s["proposals"], s["causes"]), (4, 1, 3, 3, {"K2": 1, "K5": 2}))
            self.assertEqual({k: v for k, v in s["notes"].items() if v}, {})
            self.assertEqual({p["kind"] for p in sample.proposals}, {"R2_ADD", "R1_MERGE"})
            self.assertEqual({p["generator"]["method"] for p in sample.proposals}, {"user-supplied"})
        self.assertEqual(verdicts["hippo"], verdicts["lightrag"])
        self.assertEqual(verdicts["hippo"], verdicts["kggen"])

    def test_the_chains_are_judged_as_the_synthetic_sample_judges_the_same_places(self):
        self.build()
        F.build(self.root / "fixture")
        key = lambda rows: {r["qid"]: (r["connected"], r["need"], r["primary"], r["reach"], [h["tags"] for h in r["hops"]]) for r in rows}
        self.assertEqual(key(C.load_sample(self.root / "sample").chains), key(C.load_sample(self.root / "fixture").chains))

    def test_the_sample_names_no_path_of_the_input_files(self):
        self.build()
        text = "".join(p.read_text(encoding="utf-8") for p in (self.root / "sample").iterdir())
        self.assertNotIn(str(self.root), text)
        self.assertNotIn("example", text.replace("for example", ""))
        self.assertIn("not a research", (self.root / "sample" / "README.md").read_text(encoding="utf-8"))

    def test_without_proposals_the_sample_has_none_and_no_generator(self):
        self.build(proposals=None)
        s = C.load_sample(self.root / "sample")
        self.assertEqual((s.proposals, s.manifest["generators"]), ([], []))

    def test_chain_passages_scope_is_reported_as_a_smaller_graph(self):
        only = self.chains_with(lambda cs: cs.__delitem__(slice(1, None)))            # syn-001 only: passages p1, p2
        s = self.build(chains=only, proposals=None, scope="chain-passages")
        sample = C.load_sample(self.root / "sample")
        self.assertEqual(sample.manifest["judgment_scope"], "exported-subgraph")
        self.assertEqual(sorted(p["passage_id"] for p in sample.graph["passages"]), ["p1", "p2"])
        self.assertEqual(s["notes"]["relations_left_out_no_kept_passage"], 3)

    def test_a_hop_passage_the_graph_holds_nothing_from_is_a_warning_and_the_hop_is_judged(self):
        rows = [json.loads(x) for x in (self.ex / "passages.jsonl").read_text(encoding="utf-8").splitlines()]
        rows.append({"passage_id": "p9", "title": "Empty", "text": "Mount Varn overlooks Lake Orren."})
        psg = self.root / "passages-more.jsonl"
        psg.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        ch = self.write_json("c.json", [{"id": "q", "question": "Which lake does Mount Varn overlook?",
                                         "hops": [{"start": "Mount Varn", "answer": "Lake Orren", "passages": ["p9"]}]}])
        # the row form checks its passage ids against the passages file, so the graph gets a row for p9 with nothing in it
        g = self.root / "rows-more.jsonl"
        g.write_text((self.ex / "rows.jsonl").read_text(encoding="utf-8") + json.dumps({"passage_id": "p9", "entities": [], "triples": []}) + "\n", encoding="utf-8")
        s = A.build(g, "hippo", psg, ch, self.root / "sample")
        self.assertEqual(len(s["warnings"]), 1)
        self.assertIn("'p9'", s["warnings"][0])
        row = C.load_sample(self.root / "sample").chains[0]
        self.assertEqual((row["connected"], row["hops"][0]["a_status"]), (False, "ABSENT"))

    def test_command_line_and_the_dispatch_of_the_main_program(self):
        code, out, _ = quiet(serve.main, ["example", str(self.root / "ex2")])
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "ex2" / "lightrag" / "graph_chunk_entity_relation.graphml").is_file())
        code, _, err = quiet(serve.main, ["example", str(self.root / "ex2")])
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        args = ["analyze", "--graph", str(self.ex / "rows.jsonl"), "--builder", "hippo", "--passages", str(self.ex / "passages.jsonl"),
                "--chains", str(self.ex / "chains.json"), "--proposals", str(self.ex / "proposals.json"), "--out", str(self.root / "sample")]
        code, out, _ = quiet(serve.main, args)
        self.assertEqual(code, 0)
        self.assertIn("4 chains (1 connected, 3 broken)", out)
        self.assertIn("unverified", out)
        code, _, err = quiet(serve.main, args)                                         # the output directory now exists
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)

    def test_help_says_what_the_scorer_was_checked_on_and_that_nothing_is_proposed(self):
        with self.assertRaises(SystemExit):
            quiet(A.main, ["--help"])
        doc = " ".join(A.__doc__.split())
        for words in ("three of five graph builds", "unverified", "makes no repair proposal of its own", "never writes to your graph files", "calls no model"):
            self.assertIn(words, doc)


class Refusals(Base):
    def refused(self, *needles, **kw):
        with self.assertRaises(A.AnalyzeError) as cm:
            self.build(**kw)
        for n in needles:
            self.assertIn(n, str(cm.exception))
        self.assert_nothing_written()

    def test_chain_errors_name_the_file_the_chain_the_hop_and_the_field(self):
        f = "chains-changed.json"
        cases = [
            (lambda cs: cs[0].pop("question"), (f, "chain 'syn-001'", "'question'")),
            (lambda cs: cs[0].pop("id"), (f, "chain number 1", "'id'")),
            (lambda cs: cs[1].update(id="syn-001"), (f, "chain 'syn-001'", "more than one chain")),
            (lambda cs: cs[0].update(hops=[]), (f, "chain 'syn-001'", "no hops")),
            (lambda cs: cs[0].update(hops="h"), (f, "chain 'syn-001'", "'hops'", "not a list")),
            (lambda cs: cs[0]["hops"][1].pop("answer"), (f, "chain 'syn-001', hop 2", "'answer'")),
            (lambda cs: cs[0]["hops"][0].update(start=7), (f, "chain 'syn-001', hop 1", "'start'")),
            (lambda cs: cs[0]["hops"][0].update(passages="p1"), (f, "chain 'syn-001', hop 1", "'passages'")),
            (lambda cs: cs[0]["hops"][1].update(passages=["p404"]), (f, "chain 'syn-001', hop 2", "'p404'", "not in the passages file")),
            (lambda cs: cs[0]["hops"][1].update(start="Lake Orren"), (f, "chain 'syn-001', hop 2", "not linear", "same_entity_as_previous_answer")),
            (lambda cs: cs[0]["hops"][0].update(start_aliases=["AV"]), (f, "chain 'syn-001', hop 1", "unknown field", "start_aliases")),
            (lambda cs: cs[0].update(answer="x"), (f, "chain 'syn-001'", "unknown field")),
            (lambda cs: cs[0]["hops"][0].update(same_entity_as_previous_answer=True), (f, "chain 'syn-001', hop 1", "first hop")),
            (lambda cs: cs.clear(), (f, "no chains")),
        ]
        for change, needles in cases:
            with self.subTest(needles=needles):
                self.refused(*needles, chains=self.chains_with(change))

    def test_proposal_errors_name_the_file_and_the_proposal(self):
        f = "proposals-changed.json"
        cases = [
            (lambda ps: ps[0]["evidence"].update(text="The village lies by the River Teth."), (f, "proposal 'add-teth'", "does not occur in passage 'p1'")),
            (lambda ps: ps[0]["evidence"].update(passage="p404"), (f, "proposal 'add-teth'", "'p404'", "not in the passages file")),
            (lambda ps: ps[0].update(object="Lake Orren"), (f, "proposal 'add-teth'", "object 'Lake Orren'", "not a node", "passage 'p1'")),
            (lambda ps: ps[0].update(targets=[{"chain": "nope", "hop": 1}]), (f, "proposal 'add-teth'", "'nope'")),
            (lambda ps: ps[0].update(targets=[{"chain": "syn-001", "hop": 3}]), (f, "proposal 'add-teth'", "no hop 3")),
            (lambda ps: ps[0].update(kind="rewrite"), (f, "proposal 'add-teth'", "'kind'")),
            (lambda ps: ps[0].pop("relation"), (f, "proposal 'add-teth'", "'relation'")),
            (lambda ps: ps[0].update(subject="River Teth", relation="empties into", object="Whale Sea"), (f, "proposal 'add-teth'", "already has that relation")),
            (lambda ps: ps[1].update(id="add-teth"), (f, "proposal 'add-teth'", "more than one proposal")),
            (lambda ps: ps[2].update(drop="Brightmoor town"), (f, "proposal 'merge-brightmoor'", "drop 'Brightmoor town'", "not a node")),
            (lambda ps: ps[2].update(keep="Brightmoor city"), (f, "proposal 'merge-brightmoor'", "same node")),
        ]
        for change, needles in cases:
            with self.subTest(needles=needles):
                self.refused(*needles, proposals=self.proposals_with(change))

    def test_file_level_errors(self):
        (self.root / "bad.json").write_text("{not json", encoding="utf-8")
        self.refused("bad.json", "not valid JSON", chains=self.root / "bad.json")
        self.refused("could not be read", chains=self.root / "absent.json")
        self.refused("expected a list", chains=self.write_json("obj.json", {"rows": []}))
        dup = self.root / "dup.jsonl"
        dup.write_text((self.ex / "passages.jsonl").read_text(encoding="utf-8") * 2, encoding="utf-8")
        self.refused("dup.jsonl line 6", "'p1' is repeated", passages=dup)
        self.refused("graph could not be read", graph="chains.json", builder="lightrag")
        self.refused("--scope", scope="half")

    def test_an_existing_output_directory_is_refused_and_left_alone(self):
        out = self.root / "sample"
        out.mkdir()
        (out / "keep.txt").write_text("mine", encoding="utf-8")
        with self.assertRaises(A.AnalyzeError) as cm:
            self.build()
        self.assertIn("already exists", str(cm.exception))
        self.assertEqual([p.name for p in out.iterdir()], ["keep.txt"])

    def test_a_sample_the_loader_refuses_is_not_published(self):
        orig = C.load_sample
        try:
            def refuse(_):
                raise C.ContractError("TOO_LARGE", "too many nodes or proposals")
            C.load_sample = refuse
            self.refused("did not pass the workbench's own check", "--scope chain-passages")
        finally:
            C.load_sample = orig


class ContractOfTheUserSource(Base):
    def reload_with(self, change_manifest=None, change_chain=None):
        self.n = getattr(self, "n", 0) + 1
        self.build(out=f"sample-{self.n}")
        d = self.root / f"sample-{self.n}"
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        if change_chain:
            rows = [json.loads(x) for x in (d / "chains.jsonl").read_text(encoding="utf-8").splitlines()]
            change_chain(rows)
            text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
            (d / "chains.jsonl").write_text(text, encoding="utf-8")
            man["files"]["chains.jsonl"]["sha256"] = C.sha256_hex(text.encode("utf-8"))
        if change_manifest:
            change_manifest(man)
        (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        with self.assertRaises(C.ContractError) as cm:
            C.load_sample(d)
        return cm.exception.code

    def test_a_user_sample_cannot_pose_as_synthetic_or_as_a_dev_sample(self):
        self.assertEqual(self.reload_with(lambda m: m.update(synthetic=True)), "BAD_MANIFEST")
        self.assertEqual(self.reload_with(lambda m: m.pop("judgment_scope")), "BAD_MANIFEST")
        self.assertEqual(self.reload_with(lambda m: m["provenance"].update(dev_qids_sha256="0" * 64)), "BAD_MANIFEST")
        self.assertEqual(self.reload_with(change_chain=lambda rows: rows[0].update(split="dev")), "NOT_DEV")
        self.assertEqual(self.reload_with(lambda m: m.update(source="dev-sample", judgment_scope="exported-subgraph")), "NOT_DEV")

    def test_the_user_supplied_method_and_the_user_source_go_together(self):
        def other_method(m):
            g = m["generators"][0]
            g["method"] = "rule"
            g["generator_id"] = C.generator_id(g)
        self.assertEqual(self.reload_with(other_method), "NOT_DEV")
        # and the other way round: a sample that is not a user's cannot declare a user-supplied generator
        from edgeprobation.hopmend import sample_fixture
        d = self.root / "fixture-user-method"
        sample_fixture.build(d)
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        g = man["generators"][0]
        g["method"] = "user-supplied"
        g["generator_id"] = C.generator_id(g)
        (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        with self.assertRaises(C.ContractError) as cm:
            C.load_sample(d)
        self.assertEqual(cm.exception.code, "NOT_DEV", str(cm.exception))
        self.assertIn("user-supplied", str(cm.exception))

    def test_a_synthetic_sample_cannot_carry_user_chains(self):
        d = self.root / "fixture"
        F.build(d)
        rows = [json.loads(x) for x in (d / "chains.jsonl").read_text(encoding="utf-8").splitlines()]
        rows[0]["split"] = "user"
        text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
        (d / "chains.jsonl").write_text(text, encoding="utf-8")
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        man["files"]["chains.jsonl"]["sha256"] = C.sha256_hex(text.encode("utf-8"))
        (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        with self.assertRaises(C.ContractError) as cm:
            C.load_sample(d)
        self.assertEqual(cm.exception.code, "NOT_DEV")


class ServedSample(Base):
    """The produced sample through the HTTP routes: preview, approve, export, revert, export."""

    def client(self, builder, graph):
        self.build(builder, graph, out=f"sample-{builder}")
        n = [0]

        def clock():
            n[0] += 1
            return f"2026-11-30T00:00:{n[0]:02d}Z"
        self.svc = RepairService(C.load_sample(self.root / f"sample-{builder}"), self.root / f"operator-{builder}", clock=clock)
        return TestClient(create_app(self.svc))

    def test_preview_approve_export_revert_export_on_both_graph_forms(self):
        for builder, graph in (("hippo", "rows.jsonl"), ("lightrag", "lightrag")):
            with self.subTest(builder=builder):
                c = self.client(builder, graph)
                st = c.get("/api/hopmend/state").json()
                self.assertEqual((st["source"], st["synthetic"], st["sample"], st["judgment_scope"], st["writable"]), ("user-sample", False, True, "full-graph", True))
                detail = c.get("/api/hopmend/chains/syn-001").json()
                self.assertFalse(detail["chain"]["connected"])
                self.assertEqual(detail["chain"]["split"], "user")
                self.assertEqual([p["proposal_id"] for p in detail["proposals"]], ["add-teth"])
                empty = c.get("/api/hopmend/export").json()
                self.assertEqual((empty["format"], empty["version"], empty["count"]["applied"], empty["repairs"]), ("hopmend-applied-repairs", 1, 0, []))
                pv = c.post("/api/hopmend/repairs/preview", json={"proposal_ids": ["add-teth"]}).json()
                self.assertTrue(pv["paths_after"]["syn-001"]["connected"])
                done = c.post("/api/hopmend/repairs/commit", json={"proposal_ids": ["add-teth"], "preview_hash": pv["preview_hash"], "idempotency_key": "k1"}).json()
                self.assertTrue(c.get("/api/hopmend/chains/syn-001").json()["chain"]["connected"])
                doc = c.get("/api/hopmend/export").json()
                self.assertEqual(doc["count"], {"applied": 1, "in_effect": 1, "reverted": 0, "partly_reverted": 0})
                self.assertEqual(doc["sample"]["source"], "user-sample")
                self.assertEqual(doc["current_state_hash"], done["state_hash_after"])
                self.assertIn("never writes to your graph files", doc["note"])
                r = doc["repairs"][0]
                self.assertEqual((r["event_id"], r["kind"], r["proposal_id"], r["in_effect"], r["reverted"], r["actor"]), (done["event_id"], "add_relation", "add-teth", True, False, "operator"))
                rel = r["relation"]
                self.assertEqual((rel["subject"].lower(), rel["relation"], rel["object"].lower(), rel["passage_id"]), ("alma vale", "lies on", "river teth", "p1"))
                want = ("h:alma vale", "h:river teth") if builder == "hippo" else ("Alma Vale", "River Teth")   # the node ids of the graph files
                self.assertEqual((rel["subject_source_node_id"], rel["object_source_node_id"]), want)
                self.assertEqual(r["evidence"], [{"passage_id": "p1", "sentence_index": 1, "text_span": "The village lies on the River Teth."}])
                self.assertEqual((r["state_hash_before"], r["state_hash_after"]), (doc["sample"]["base_state_hash"], done["state_hash_after"]))
                self.assertEqual(r["targets"], [{"chain": "syn-001", "hop_id": "h1"}])
                rp = c.post("/api/hopmend/repairs/revert/preview", json={"event_id": done["event_id"], "edit_ids": None}).json()
                rv = c.post("/api/hopmend/repairs/revert/commit", json={"event_id": done["event_id"], "edit_ids": None, "preview_hash": rp["preview_hash"], "idempotency_key": "k2"}).json()
                self.assertFalse(c.get("/api/hopmend/chains/syn-001").json()["chain"]["connected"])
                doc = c.get("/api/hopmend/export").json()
                self.assertEqual(doc["count"], {"applied": 1, "in_effect": 0, "reverted": 1, "partly_reverted": 0})
                r = doc["repairs"][0]
                self.assertEqual((r["in_effect"], r["reverted"], r["revert_event_ids"], r["reverted_edit_ids"]), (False, True, [rv["event_id"]], r["edit_ids"]))
                self.assertEqual(doc["current_state_hash"], doc["sample"]["base_state_hash"])

    def test_a_partial_repair_and_a_merge(self):
        c = self.client("hippo", "rows.jsonl")
        pv = c.post("/api/hopmend/repairs/preview", json={"proposal_ids": ["add-orren"]}).json()
        after = pv["paths_after"]["syn-004"]
        self.assertFalse(after["connected"])                                            # one hop repaired, the chain stays broken
        self.assertEqual([h["fact"] for h in after["hops"]], [True, True, False])
        pv = c.post("/api/hopmend/repairs/preview", json={"proposal_ids": ["merge-brightmoor"]}).json()
        self.assertTrue(pv["paths_after"]["syn-003"]["connected"])
        c.post("/api/hopmend/repairs/commit", json={"proposal_ids": ["merge-brightmoor"], "preview_hash": pv["preview_hash"], "idempotency_key": "k1"})
        r = c.get("/api/hopmend/export").json()["repairs"][0]
        self.assertEqual((r["kind"], r["relation"]), ("merge_nodes", None))
        self.assertEqual((r["merge"]["keep"], r["merge"]["drop"]), ({"node_id": "h:brightmoor", "source_node_id": "h:brightmoor"},
                                                                    {"node_id": "h:brightmoor city", "source_node_id": "h:brightmoor city"}))
        self.assertEqual([(m["passage_id"], m["surface"]) for m in r["merge"]["mentions"]], [("p4", "brightmoor city")])

    def test_export_command(self):
        c = self.client("hippo", "rows.jsonl")
        pv = c.post("/api/hopmend/repairs/preview", json={"proposal_ids": ["add-teth"]}).json()
        c.post("/api/hopmend/repairs/commit", json={"proposal_ids": ["add-teth"], "preview_hash": pv["preview_hash"], "idempotency_key": "k1"})
        args = ["export-repairs", "--sample", str(self.root / "sample-hippo"), "--operator-out", str(self.root / "operator-hippo")]
        code, out, _ = quiet(serve.main, args)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["repairs"][0]["relation"]["relation"], "lies on")
        target = self.root / "repairs.json"
        self.assertEqual(quiet(serve.main, args + ["--out", str(target)])[0], 0)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["count"]["in_effect"], 1)
        self.assertEqual(quiet(serve.main, args + ["--out", str(target)])[0], 2)          # an existing file is not replaced
        self.assertEqual(quiet(serve.main, args[:3] + ["--operator-out", str(self.root / "no-such-dir")])[0], 2)

    def test_the_synthetic_sample_exports_too(self):
        F.build(self.root / "fixture")
        svc = RepairService(C.load_sample(self.root / "fixture"), self.root / "op-fixture")
        pv = svc.preview(["pr-r2-001"])
        svc.commit(["pr-r2-001"], pv["preview_hash"], "k")
        doc = RX.build(svc, exported_at="2026-11-30T00:00:00Z")
        self.assertEqual((doc["exported_at"], doc["sample"]["source"], doc["repairs"][0]["relation"]["subject_source_node_id"]),
                         ("2026-11-30T00:00:00Z", "synthetic-fixture", "src:n_alma"))


class NoResearchData(unittest.TestCase):
    """The user's path (analyze, its example, the export of repairs) reads nothing of the research repository.

    A static check of the three modules: they import only the product modules named here and the standard library, every product module
    they import is on the install package's list, and their text names none of the research inputs (the data folder, the dev question
    list, the allow-list of passages, the precision-sample exclusions, the research tools)."""

    MODULES = ("analyze.py", "analyze_example.py", "repair_export.py")
    ALLOWED_PRODUCT = {"contracts", "detect", "diagnose", "audit", "fixture_audit", "state_adapter", "loop.state", "repair_service", "edgeprobation.loop.state"}
    STDLIB = {"__future__", "argparse", "hashlib", "json", "os", "shutil", "sys", "uuid", "collections", "pathlib", "datetime", "xml.sax.saxutils"}
    # generic names only: this file is public, so the names of the study's own folders are not spelled here. The export rule USERPATH
    # (tools/export_public.py, not public) checks those.
    FORBIDDEN_TEXT = ("data/", "dev_qids", "dev_allowed", "p3_", "tools/", "hopmend_sample", "contracts_guard", "FORBIDDEN_PATH",
                      "musique", "2wiki", "getenv", "environ")

    def imports(self, path):
        out = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                out |= {("abs", a.name) for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                base = ("." * node.level) + (node.module or "")
                if node.module is None:
                    out |= {("rel", a.name) for a in node.names}
                else:
                    out.add(("rel" if node.level else "abs", node.module if not node.level else base.lstrip(".")))
        return out

    def test_imports_are_product_modules_or_standard_library(self):
        for name in self.MODULES:
            for kind, mod in self.imports(SRC / name):
                with self.subTest(module=name, imported=mod):
                    self.assertIn(mod, self.ALLOWED_PRODUCT if kind == "rel" else self.STDLIB)

    def test_text_names_no_research_input(self):
        for name in self.MODULES:
            text = (SRC / name).read_text(encoding="utf-8")
            text = text.replace('"dev_qids_sha256": None', "")       # the manifest field a user's sample must leave empty
            for word in self.FORBIDDEN_TEXT:
                with self.subTest(module=name, word=word):
                    self.assertNotIn(word, text)

    def test_the_install_package_lists_every_module_the_commands_import(self):
        listing = REPO / "packaging" / "allowlist.txt"
        listed = {line.strip() for line in listing.read_text(encoding="utf-8").splitlines()}
        for name in self.MODULES:
            self.assertIn(f"src/edgeprobation/hopmend/{name}", listed)
            for kind, mod in self.imports(SRC / name):
                if kind == "rel":
                    rel = mod.replace("edgeprobation.", "").replace(".", "/")
                    path = f"src/edgeprobation/{rel}.py" if rel.startswith("loop/") else f"src/edgeprobation/hopmend/{rel}.py"
                    self.assertIn(path, listed, f"{name} imports {mod}, which the install package does not list")


if __name__ == "__main__":
    unittest.main()
