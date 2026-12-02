"""W3 tests: repair service on the synthetic sample (spec A3, A4, A5b, A6)."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from edgeprobation.hopmend import contracts as C, sample_fixture as F
from edgeprobation.hopmend.repair_service import RepairService, ServiceError, state_from_sample


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sample_dir = Path(self.tmp.name) / "sample"
        F.build(self.sample_dir)
        self.sample = C.load_sample(self.sample_dir)
        self.out = Path(self.tmp.name) / "operator_out"
        self.clock_n = 0
        self.svc = self.make()

    def make(self):
        def clock():
            self.clock_n += 1
            return f"2026-11-21T00:00:{self.clock_n:02d}Z"
        return RepairService(self.sample, self.out, clock=clock)

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, pid, key="k1"):
        pv = self.svc.preview([pid])
        return self.svc.commit([pid], pv["preview_hash"], key)

    def event_of(self, res):
        return res["event_id"]

    def connected(self, qid):
        return self.svc.chain_view(qid)["connected"]


class HashMemo(Base):
    def test_the_installed_hash_follows_every_event_and_matches_a_fresh_computation(self):
        before = self.svc.state_hash()
        self.assertEqual(before, self.svc.state.state_hash())
        self.assertFalse(self.connected("syn-001"))
        res = self.apply("pr-r2-001")
        self.assertNotEqual(self.svc.state_hash(), before)
        self.assertEqual(self.svc.state_hash(), self.svc.state.state_hash())
        self.assertTrue(self.connected("syn-001"))
        pv = self.svc.revert_preview(res["event_id"])
        self.svc.revert_commit(res["event_id"], None, pv["preview_hash"], "k-revert")
        self.assertEqual(self.svc.state_hash(), before)
        self.assertEqual(self.svc.state_hash(), self.svc.state.state_hash())
        self.assertFalse(self.connected("syn-001"))

    def test_a_reinstall_from_disk_refreshes_the_hash(self):
        self.apply("pr-r2-001")
        h = self.svc.state_hash()
        other = self.make()                              # a second service on the same operator directory recovers the event
        self.assertEqual(other.state_hash(), h)
        self.assertEqual(other.state_hash(), other.state.state_hash())

    def test_if_the_hash_of_a_new_snapshot_cannot_be_computed_the_previous_snapshot_and_its_hash_stay_together(self):
        before_hash, before_revision, before_events = self.svc.state_hash(), self.svc.revision(), list(self.svc.snapshot()["events"])
        real = self.svc._load_disk
        calls = []

        def broken_load():
            snap = real()
            calls.append(1)
            if len(calls) >= 2:                          # the first load is the entry recovery; the second one follows the publication
                def boom():
                    raise RuntimeError("hash failed")
                snap.state.state_hash = boom
            return snap

        pv = self.svc.preview(["pr-r2-001"])
        with mock.patch.object(self.svc, "_load_disk", broken_load):
            with self.assertRaises(ServiceError):
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k-broken")
        # nothing of the new snapshot was installed: state, events, revision and hash all still describe the previous one
        self.assertEqual(self.svc.state_hash(), self.svc.state.state_hash())
        self.assertEqual(self.svc.state_hash(), before_hash)
        self.assertEqual(self.svc.revision(), before_revision)
        self.assertEqual(self.svc.snapshot()["events"], before_events)
        self.assertFalse(self.connected("syn-001"))
        self.assertTrue(self.svc.write_disabled)        # writes stay blocked while the outcome is uncertain

    def test_states_that_are_not_installed_are_hashed_fresh(self):
        pv = self.svc.preview(["pr-r2-001"])             # the preview evaluates a State that is not the installed one
        self.assertNotEqual(pv["state_hash_after"], self.svc.state_hash())
        for q in ("syn-001", "syn-004"):                 # reads never change the installed State
            self.svc.chain_view(q)
            self.svc.subgraph(q)
        self.assertEqual(self.svc.state_hash(), self.svc.state.state_hash())


class Evaluation(Base):
    def test_initial_state_matches_the_declared_chains(self):
        for row in self.sample.chains:
            view = self.svc.chain_view(row["qid"])
            self.assertEqual(view["connected"], row["connected"], row["qid"])
            for h, vh in zip(row["hops"], view["hops"]):
                self.assertEqual(vh["fact"], h["fact"], f"{row['qid']}/{h['hop_id']}")


class R2Lifecycle(Base):
    def test_apply_connects_and_revert_breaks_it_again(self):
        before = self.svc.state_hash()
        pv = self.svc.preview(["pr-r2-001"])
        self.assertFalse(pv["paths_before"]["syn-001"]["connected"])
        self.assertTrue(pv["paths_after"]["syn-001"]["connected"])
        self.assertEqual(pv["state_hash_before"], before)
        res = self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertTrue(self.connected("syn-001"))
        ev = res["event_id"]
        rp = self.svc.revert_preview(ev)
        self.svc.revert_commit(ev, None, rp["preview_hash"], "k2")
        self.assertFalse(self.connected("syn-001"))
        self.assertEqual(self.svc.state_hash(), before)

    def test_non_target_edges_are_unchanged(self):
        pv = self.svc.preview(["pr-r2-001"])
        self.assertEqual(len(pv["changed_edge_ids"]), 1)

    def test_partial_repair_does_not_connect_the_chain(self):
        self.apply("pr-r2-002")
        view = self.svc.chain_view("syn-004")
        self.assertFalse(view["connected"])
        self.assertTrue(next(h for h in view["hops"] if h["hop_id"] == "h2")["fact"])
        self.assertFalse(next(h for h in view["hops"] if h["hop_id"] == "h3")["fact"])

    def test_reapply_after_revert_is_refused(self):
        res = self.apply("pr-r2-001")
        ev = res["event_id"]
        rp = self.svc.revert_preview(ev)
        self.svc.revert_commit(ev, None, rp["preview_hash"], "k2")
        with self.assertRaises(ServiceError) as cm:
            self.svc.preview(["pr-r2-001"])
        self.assertEqual(cm.exception.code, "BAD_TRANSITION")

    def test_apply_twice_is_refused(self):
        self.apply("pr-r2-001")
        with self.assertRaises(ServiceError) as cm:
            self.svc.preview(["pr-r2-001"])
        self.assertEqual(cm.exception.code, "BAD_TRANSITION")


class R1Merge(Base):
    def test_merge_is_one_event_with_relinks_and_connects_the_chain(self):
        self.assertFalse(self.connected("syn-003"))
        res = self.apply("pr-r1-001")
        self.assertTrue(self.connected("syn-003"))
        ev = self.svc.audit[-1]
        self.assertEqual(len(ev["edit_ids"]), 2)  # one RELINK per mention

    def test_one_relink_can_be_reverted_alone_then_the_rest(self):
        before = self.svc.state_hash()
        res = self.apply("pr-r1-001")
        evid, ev = res["event_id"], self.svc.audit[-1]
        one, rest = ev["edit_ids"][0], ev["edit_ids"][1]
        rp = self.svc.revert_preview(evid, [one])
        self.svc.revert_commit(evid, [one], rp["preview_hash"], "k2")
        self.assertNotEqual(self.svc.state_hash(), before)
        rp = self.svc.revert_preview(evid, [rest])
        self.svc.revert_commit(evid, [rest], rp["preview_hash"], "k3")
        self.assertEqual(self.svc.state_hash(), before)
        with self.assertRaises(ServiceError) as cm:  # the same edit cannot be reverted twice
            self.svc.revert_preview(evid, [one])
        self.assertEqual(cm.exception.code, "BAD_TRANSITION")

    def test_whole_event_revert_restores_the_state(self):
        before = self.svc.state_hash()
        res = self.apply("pr-r1-001")
        rp = self.svc.revert_preview(res["event_id"])
        self.svc.revert_commit(res["event_id"], None, rp["preview_hash"], "k2")
        self.assertEqual(self.svc.state_hash(), before)
        self.assertFalse(self.connected("syn-003"))


class Errors(Base):
    def test_stale_preview_is_refused(self):
        pv = self.svc.preview(["pr-r2-001"])
        self.apply("pr-r2-002", "other")
        with self.assertRaises(ServiceError) as cm:
            self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "STALE_PREVIEW")

    def test_wrong_hash_is_refused(self):
        with self.assertRaises(ServiceError) as cm:
            self.svc.commit(["pr-r2-001"], "0" * 64, "k1")
        self.assertEqual(cm.exception.code, "STALE_PREVIEW")

    def test_unknown_proposal_and_empty_request(self):
        with self.assertRaises(ServiceError) as cm:
            self.svc.preview(["nope"])
        self.assertEqual((cm.exception.code, cm.exception.http), ("NOT_FOUND", 404))
        with self.assertRaises(ServiceError) as cm:
            self.svc.preview([])
        self.assertEqual(cm.exception.code, "BAD_REQUEST")

    def test_read_only_server_refuses_commit(self):
        ro = RepairService(self.sample, None)
        pv = ro.preview(["pr-r2-001"])
        with self.assertRaises(ServiceError) as cm:
            ro.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual((cm.exception.code, cm.exception.http), ("READ_ONLY", 403))

    def test_m0_applies_one_proposal_per_request(self):
        with self.assertRaises(ServiceError) as cm:
            self.svc.preview(["pr-r2-001", "pr-r2-002"])
        self.assertEqual((cm.exception.code, cm.exception.http), ("BAD_REQUEST", 400))

    def test_auto_eligible_proposal_is_refused_even_if_the_sample_object_is_changed_after_load(self):
        import copy
        sample = self.sample
        svc = RepairService(sample, Path(self.tmp.name) / "o2")
        sample.proposals[0]["gate"]["status"] = "AUTO_ELIGIBLE"  # mutated after the service copied the proposals
        pv = svc.preview(["pr-r2-001"])
        svc.commit(["pr-r2-001"], pv["preview_hash"], "k")  # the service's own copy is still HUMAN_ONLY
        mutated = copy.deepcopy(self.sample)
        with self.assertRaises(ServiceError) as cm:
            RepairService(mutated, Path(self.tmp.name) / "o3")
        self.assertEqual(cm.exception.code, "BAD_TRANSITION")

    def test_a_proposal_moving_one_mention_twice_is_refused(self):
        import copy
        sample = copy.deepcopy(self.sample)
        sample.proposals[2]["edits"].append(dict(sample.proposals[2]["edits"][0]))
        with self.assertRaises(ServiceError) as cm:
            RepairService(sample, Path(self.tmp.name) / "o4")
        self.assertEqual(cm.exception.code, "PROPOSAL_CONFLICT")


class Idempotency(Base):
    def test_same_key_same_body_replays_the_first_response(self):
        pv = self.svc.preview(["pr-r2-001"])
        a = self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        h = self.svc.state_hash()
        b = self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(a, b)
        self.assertEqual(self.svc.state_hash(), h)

    def test_same_key_different_body_conflicts(self):
        pv = self.svc.preview(["pr-r2-001"])
        self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        pv2 = self.svc.preview(["pr-r2-002"])
        with self.assertRaises(ServiceError) as cm:
            self.svc.commit(["pr-r2-002"], pv2["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "IDEMPOTENCY_CONFLICT")

    def test_replay_survives_a_restart(self):
        pv = self.svc.preview(["pr-r2-001"])
        a = self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        again = self.make()
        self.assertEqual(again.commit(["pr-r2-001"], pv["preview_hash"], "k1"), a)

    def test_revert_response_lost_then_retried(self):
        res = self.apply("pr-r2-001")
        ev = res["event_id"]
        rp = self.svc.revert_preview(ev)
        a = self.svc.revert_commit(ev, None, rp["preview_hash"], "kr")
        b = self.svc.revert_commit(ev, None, rp["preview_hash"], "kr")
        self.assertEqual(a, b)

    def test_a_retry_of_a_response_stored_without_state_hash_before_gets_it_from_the_ledger(self):
        pv = self.svc.preview(["pr-r2-001"])
        a = self.svc.commit(["pr-r2-001"], pv["preview_hash"], "ka")
        rp = self.svc.revert_preview(a["event_id"])
        r = self.svc.revert_commit(a["event_id"], None, rp["preview_hash"], "kr")
        stored = {}
        for n in ("op-001", "op-002"):                   # rewrite both records in the format of the previous version
            d = self.out / n
            rec = json.loads((d / "idempotency.json").read_text())
            del rec["response"]["state_hash_before"]
            text = json.dumps(rec, sort_keys=True) + "\n"
            (d / "idempotency.json").write_text(text)
            comp = json.loads((d / "complete.json").read_text())
            comp["files"]["idempotency.json"] = C.sha256_hex(text.encode("utf-8"))
            (d / "complete.json").write_text(json.dumps(comp, sort_keys=True, indent=1) + "\n")
            stored[n] = text
        again = self.make()                              # restart
        revision, current = again.revision(), again.state_hash()
        self.assertEqual(again.commit(["pr-r2-001"], pv["preview_hash"], "ka"), a)
        self.assertEqual(again.revert_commit(a["event_id"], None, rp["preview_hash"], "kr"), r)
        self.assertEqual((a["state_hash_before"], r["state_hash_before"]), (self.svc.base_hash, a["state_hash_after"]))
        self.assertEqual((again.revision(), again.state_hash()), (revision, current))   # no new event
        self.assertEqual(sorted(p.name for p in self.out.iterdir() if not p.name.startswith(".")), ["op-001", "op-002"])
        for n, text in stored.items():                   # the stored files are not rewritten
            self.assertEqual((self.out / n / "idempotency.json").read_text(), text)


class Durability(Base):
    def test_restart_recovers_completed_events(self):
        self.apply("pr-r2-001")
        (self.out / ".tmp-partial").mkdir()  # an unfinished write is ignored
        again = self.make()
        self.assertEqual(again.state_hash(), self.svc.state_hash())
        self.assertTrue(again.chain_view("syn-001")["connected"])
        self.assertEqual(again.proposal_status("pr-r2-001"), "APPLIED")

    def test_recovery_fails_closed(self):
        self.apply("pr-r2-001")
        op = self.out / "op-001"
        cases = {
            "state file removed": lambda: (op / "state" / "edges.jsonl").unlink(),
            "ledger changed": lambda: (op / "ledger.json").write_text((op / "ledger.json").read_text() + " "),
            "completion manifest removed": lambda: (op / "complete.json").unlink(),
            "numbered directory without manifest": lambda: (self.out / "op-009").mkdir(),
            "unexpected entry": lambda: (self.out / "notes.txt").write_text("x"),
        }
        for name, damage in cases.items():
            with self.subTest(name):
                self.tearDown(); self.setUp()
                self.apply("pr-r2-001")
                op = self.out / "op-001"
                damage()
                with self.assertRaises(ServiceError) as cm:
                    self.make()
                self.assertEqual(cm.exception.code, "RECOVERY_FAILED", name)

    def test_gap_in_event_numbers_and_other_run_fail_closed(self):
        self.apply("pr-r2-001")
        os_rename = __import__("os").rename
        os_rename(self.out / "op-001", self.out / "op-003")
        with self.assertRaises(ServiceError) as cm:
            self.make()
        self.assertEqual(cm.exception.code, "RECOVERY_FAILED")
        os_rename(self.out / "op-003", self.out / "op-001")
        comp = json.loads((self.out / "op-001" / "complete.json").read_text())
        comp["run_id"] = "hm-0000000000000000"
        (self.out / "op-001" / "complete.json").write_text(json.dumps(comp))
        with self.assertRaises(ServiceError) as cm:
            self.make()
        self.assertEqual(cm.exception.code, "RECOVERY_FAILED")

    def test_published_ledger_passes_the_contract_schema(self):
        self.apply("pr-r2-001")
        led = json.loads((self.out / "op-001" / "ledger.json").read_text())
        C.validate(led, C.SCHEMAS[C.SCHEMA_LEDGER])

    def test_io_failure_during_publish_leaves_the_state_unchanged(self):
        before = self.svc.state_hash()
        pv = self.svc.preview(["pr-r2-001"])
        with mock.patch("edgeprobation.hopmend.repair_service.os.rename", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(self.svc.state_hash(), before)
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "PROPOSED")
        self.assertFalse([p for p in self.out.iterdir() if p.name.startswith(".tmp-")])
        self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")  # a retry works

    def test_failure_after_the_rename_disables_writes_instead_of_claiming_no_change(self):
        pv = self.svc.preview(["pr-r2-001"])
        with mock.patch.object(RepairService, "_resync", side_effect=OSError("cannot reload")):
            # the writer's own resync at lock time must work, so fail only the one after publishing
            calls = {"n": 0}
            real = RepairService._resync
            def flaky(self_):
                calls["n"] += 1
                if calls["n"] > 1:
                    raise OSError("cannot reload")
            with mock.patch.object(RepairService, "_resync", flaky):
                with self.assertRaises(ServiceError) as cm:
                    self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        with self.assertRaises(ServiceError) as cm2:
            self.svc.preview_ok = None
            self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k2")
        self.assertEqual(cm2.exception.code, "WRITE_DISABLED")
        self.assertEqual(self.make().proposal_status("pr-r2-001"), "APPLIED")  # the disk has the event

    def test_concurrent_commits_one_wins(self):
        pv = self.svc.preview(["pr-r2-001"])
        results = []
        def go(key):
            try:
                results.append(self.svc.commit(["pr-r2-001"], pv["preview_hash"], key))
            except ServiceError as e:
                results.append(e.code)
        ts = [threading.Thread(target=go, args=(f"k{i}",)) for i in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        ok = [r for r in results if isinstance(r, dict)]
        self.assertEqual(len(ok), 1, results)
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "APPLIED")

    def test_ledger_links_proposal_edit_event_and_hashes(self):
        res = self.apply("pr-r2-001")
        led = json.loads((self.out / "op-001" / "ledger.json").read_text())
        en = led["entries"][0]
        self.assertEqual((led["schema"], en["proposal_id"], en["kind"]), (C.SCHEMA_LEDGER, "pr-r2-001", "COMMIT"))
        self.assertEqual(en["state_hash_after"], res["state_hash_after"])
        self.assertEqual(en["generator_id"], self.sample.proposals[0]["generator"]["generator_id"])
        self.assertEqual(led["run_id"], self.sample.run_id)


class TwoInstances(Base):
    """Two service instances on one operator directory (two processes behave the same: the lock is an OS flock)."""

    def test_second_writer_with_a_stale_preview_is_refused_and_nothing_is_lost(self):
        other = self.make()
        pa = self.svc.preview(["pr-r2-001"])
        pb = other.preview(["pr-r2-002"])
        self.svc.commit(["pr-r2-001"], pa["preview_hash"], "a")
        with self.assertRaises(ServiceError) as cm:
            other.commit(["pr-r2-002"], pb["preview_hash"], "b")
        self.assertEqual(cm.exception.code, "STALE_PREVIEW")
        pb2 = other.preview(["pr-r2-002"])  # the other instance now sees the first event
        other.commit(["pr-r2-002"], pb2["preview_hash"], "b2")
        again = self.make()
        self.assertEqual(again.proposal_status("pr-r2-001"), "APPLIED")
        self.assertEqual(again.proposal_status("pr-r2-002"), "APPLIED")
        self.assertEqual(len([p for p in self.out.iterdir() if p.name.startswith("op-")]), 2)

    def test_lock_timeout_is_an_explicit_error(self):
        import fcntl, os
        other = RepairService(self.sample, self.out, lock_timeout=0.1)
        fd = os.open(self.out / ".lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            pv = other.preview(["pr-r2-001"])
            with self.assertRaises(ServiceError) as cm:
                other.commit(["pr-r2-001"], pv["preview_hash"], "k")
            self.assertEqual((cm.exception.code, cm.exception.http), ("LOCK_TIMEOUT", 503))
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


class RevertBinding(Base):
    def test_cross_event_revert_is_refused(self):
        a = self.apply("pr-r2-001", "k1")
        b = self.apply("pr-r2-002", "k2")
        ev_a = a["event_id"]
        ev_b = b["event_id"]
        ids_a = [e for e in self.svc.audit if e["event_id"] == ev_a][0]["edit_ids"]
        rp = self.svc.revert_preview(ev_a, ids_a)
        with self.assertRaises(ServiceError) as cm:
            self.svc.revert_commit(ev_b, ids_a, rp["preview_hash"], "kx")  # event B with A's edits
        self.assertIn(cm.exception.code, ("BAD_REQUEST", "STALE_PREVIEW"))
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "APPLIED")

    def test_empty_or_repeated_edit_ids_are_refused(self):
        a = self.apply("pr-r2-001")
        for ids in ([], ["x", "x"]):
            with self.assertRaises(ServiceError) as cm:
                self.svc.revert_preview(a["event_id"], ids)
            self.assertEqual(cm.exception.code, "BAD_REQUEST")

    def test_partial_revert_status_is_partially_reverted_until_every_edit_is_reverted(self):
        res = self.apply("pr-r1-001")
        evid, ev = res["event_id"], self.svc.audit[-1]
        rp = self.svc.revert_preview(evid, [ev["edit_ids"][0]])
        self.svc.revert_commit(evid, [ev["edit_ids"][0]], rp["preview_hash"], "k2")
        self.assertEqual(self.svc.proposal_status("pr-r1-001"), "PARTIALLY_REVERTED")
        rp = self.svc.revert_preview(evid, [ev["edit_ids"][1]])
        self.svc.revert_commit(evid, [ev["edit_ids"][1]], rp["preview_hash"], "k3")
        self.assertEqual(self.svc.proposal_status("pr-r1-001"), "REVERTED")


class RevertTargetsTheEvent(Base):
    """An edit id is a hash of the edit's content, so two proposals that make the same change share edit ids. A revert is
    bound to the event id it names: only that event's edits, and only the reverts of that event, decide what it undoes."""

    def with_proposals(self, *extra):
        """A service whose sample also holds `extra` = (new proposal id, proposal copied from, edits or None to keep them)."""
        import copy
        sample = copy.deepcopy(self.sample)
        by_id = {p["proposal_id"]: p for p in sample.proposals}
        for new_id, src, edits in extra:
            p = copy.deepcopy(by_id[src])
            p["proposal_id"] = new_id
            if edits is not None:
                p["edits"] = edits
            sample.proposals.append(p)
        self.sample, self.out = sample, Path(self.tmp.name) / "operator_out_twins"
        self.svc = self.make()

    def revert(self, event_id, key, edit_ids=None):
        rp = self.svc.revert_preview(event_id, edit_ids)
        return self.svc.revert_commit(event_id, edit_ids, rp["preview_hash"], key)

    def commit_row(self, event_id):
        return next(a for a in self.svc.audit if a["event_id"] == event_id and a["op"] == "COMMIT")

    def test_a_second_proposal_with_the_same_relation_is_reverted_after_the_first_was_reverted(self):
        self.with_proposals(("pr-r2-001-twin", "pr-r2-001", None))
        base = self.svc.state_hash()
        a = self.apply("pr-r2-001", "k1")
        self.revert(a["event_id"], "k2")
        b = self.apply("pr-r2-001-twin", "k3")                       # the same relation, applied again by another proposal
        self.assertTrue(self.connected("syn-001"))
        self.assertNotEqual(a["event_id"], b["event_id"])
        self.assertEqual(self.commit_row(a["event_id"])["edit_ids"], self.commit_row(b["event_id"])["edit_ids"])
        rp = self.svc.revert_preview(b["event_id"])
        self.assertEqual(rp["state_hash_before"], self.svc.state_hash())
        self.assertEqual(rp["state_hash_after"], base)
        r = self.svc.revert_commit(b["event_id"], None, rp["preview_hash"], "k4")
        self.assertEqual(self.svc.state_hash(), base)
        self.assertFalse(self.connected("syn-001"))
        last = self.svc.snapshot()["events"][-1]
        self.assertEqual((last["event_id"], last["kind"], last["reverts_event_id"], last["proposal_id"]),
                         (r["event_id"], "REVERT", b["event_id"], "pr-r2-001-twin"))
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "REVERTED")
        self.assertEqual(self.svc.proposal_status("pr-r2-001-twin"), "REVERTED")
        for ev in (a["event_id"], b["event_id"]):                    # each event is reverted once, by its own id
            with self.assertRaises(ServiceError) as cm:
                self.svc.revert_preview(ev)
            self.assertEqual(cm.exception.code, "BAD_TRANSITION")

    def test_the_first_event_stays_reverted_while_the_second_is_in_effect(self):
        self.with_proposals(("pr-r2-001-twin", "pr-r2-001", None))
        a = self.apply("pr-r2-001", "k1")
        self.revert(a["event_id"], "k2")
        self.apply("pr-r2-001-twin", "k3")
        applied = self.svc.state_hash()
        with self.assertRaises(ServiceError) as cm:                  # reverting the first event again must not undo the second
            self.svc.revert_preview(a["event_id"])
        self.assertEqual(cm.exception.code, "BAD_TRANSITION")
        self.assertEqual(self.svc.state_hash(), applied)
        self.assertTrue(self.connected("syn-001"))
        self.assertEqual(self.svc.proposal_status("pr-r2-001-twin"), "APPLIED")

    def test_a_restarted_service_reverts_the_second_proposal(self):
        self.with_proposals(("pr-r2-001-twin", "pr-r2-001", None))
        base = self.svc.state_hash()
        a = self.apply("pr-r2-001", "k1")
        self.revert(a["event_id"], "k2")
        b = self.apply("pr-r2-001-twin", "k3")
        self.svc = self.make()                                       # a new instance recovers the three events from disk
        self.revert(b["event_id"], "k4")
        self.assertEqual(self.svc.state_hash(), base)

    def test_a_merge_made_again_by_another_proposal_reverts_one_edit_at_a_time(self):
        self.with_proposals(("pr-r1-001-twin", "pr-r1-001", None))
        base = self.svc.state_hash()
        a = self.apply("pr-r1-001", "k1")
        self.revert(a["event_id"], "k2")
        b = self.apply("pr-r1-001-twin", "k3")
        self.assertTrue(self.connected("syn-003"))
        one, rest = self.commit_row(b["event_id"])["edit_ids"]
        self.revert(b["event_id"], "k4", [one])
        self.assertEqual(self.svc.proposal_status("pr-r1-001-twin"), "PARTIALLY_REVERTED")
        self.revert(b["event_id"], "k5", [rest])
        self.assertEqual(self.svc.proposal_status("pr-r1-001-twin"), "REVERTED")
        self.assertEqual(self.svc.proposal_status("pr-r1-001"), "REVERTED")
        self.assertEqual(self.svc.state_hash(), base)

    def back_edits(self):
        """RELINK edits that move the merged mentions back to the node they start on."""
        cur = self.svc.state.current_assignments()
        edits = next(p for p in self.sample.proposals if p["proposal_id"] == "pr-r1-001")["edits"]
        return [{"op": "RELINK", "mention_id": e["mention_id"], "node_id": cur[e["mention_id"]]} for e in edits]

    def test_the_later_of_two_applied_events_with_the_same_edits_reverts_alone(self):
        self.with_proposals(("pr-r1-001-twin", "pr-r1-001", None), ("pr-r1-back", "pr-r1-001", self.back_edits()))
        self.apply("pr-r1-001", "k1")
        back = self.apply("pr-r1-back", "k2")
        after_back = self.svc.state_hash()
        self.assertEqual(after_back, back["state_hash_after"])
        b = self.apply("pr-r1-001-twin", "k3")
        self.revert(b["event_id"], "k4")                             # undoes the twin's moves only
        self.assertEqual(self.svc.state_hash(), after_back)
        self.assertEqual(self.svc.proposal_status("pr-r1-001"), "APPLIED")
        self.assertEqual(self.svc.proposal_status("pr-r1-001-twin"), "REVERTED")

    def test_a_row_set_back_to_its_value_by_later_events_is_still_a_revert_conflict(self):
        # A -> B -> A on the same mentions: the values match the first event's result again, but two later events wrote them
        self.with_proposals(("pr-r1-001-twin", "pr-r1-001", None), ("pr-r1-back", "pr-r1-001", self.back_edits()))
        a = self.apply("pr-r1-001", "k1")
        self.apply("pr-r1-back", "k2")
        self.apply("pr-r1-001-twin", "k3")
        now = self.svc.state_hash()
        with self.assertRaises(ServiceError) as cm:
            self.svc.revert_preview(a["event_id"])
        self.assertEqual(cm.exception.code, "REVERT_CONFLICT")
        self.assertEqual(self.svc.state_hash(), now)

    def test_an_edge_deprecated_and_restored_later_is_a_revert_conflict_for_the_event_that_added_it(self):
        target = next(p for p in self.sample.proposals if p["proposal_id"] == "pr-r2-001")["edits"][0]["edge"]["edge_id"]
        self.with_proposals(("pr-dep", "pr-r2-001", [{"op": "DEPRECATE", "target": target}]),
                            ("pr-res", "pr-r2-001", [{"op": "RESTORE", "target": target}]))
        a = self.apply("pr-r2-001", "k1")
        self.apply("pr-dep", "k2")
        self.apply("pr-res", "k3")
        now = self.svc.state_hash()
        with self.assertRaises(ServiceError) as cm:
            self.svc.revert_preview(a["event_id"])
        self.assertEqual(cm.exception.code, "REVERT_CONFLICT")
        self.assertEqual(self.svc.state_hash(), now)
        self.assertTrue(self.connected("syn-001"))

    def test_a_later_change_that_was_reverted_does_not_block_the_earlier_event(self):
        target = next(p for p in self.sample.proposals if p["proposal_id"] == "pr-r2-001")["edits"][0]["edge"]["edge_id"]
        self.with_proposals(("pr-dep", "pr-r2-001", [{"op": "DEPRECATE", "target": target}]))
        base = self.svc.state_hash()
        a = self.apply("pr-r2-001", "k1")
        d = self.apply("pr-dep", "k2")
        self.revert(d["event_id"], "k3")
        self.revert(a["event_id"], "k4")
        self.assertEqual(self.svc.state_hash(), base)


class AuditorAgreement(Base):
    """The screen-side evaluator must agree with the canonical auditor and reach on the sample, before and after edits."""

    def gold(self, qid):
        return next(g for g in F.GOLD if g["qid"] == qid)

    def check(self, qid, svc=None):
        from edgeprobation.hopmend.fixture_audit import audit_chain
        svc = svc or self.svc
        live = svc.chain_view(qid)
        ref = audit_chain(self.sample.graph, svc.state, self.gold(qid))
        self.assertEqual(live["connected"], ref["connected"], qid)
        self.assertEqual(live["need"], ref["need"], qid)
        self.assertEqual([h["fact"] for h in live["hops"]], [h["fact"] for h in ref["hops"]], qid)
        self.assertEqual([b["state"] for b in live["bridges"]], [b["state"] for b in ref["bridges"]], qid)
        self.assertEqual(live["reach"]["FORWARD"], ref["reach"]["FORWARD"], qid)
        self.assertEqual(live["reach"], ref["reach"], qid)  # FORWARD, BOTH, PASSAGE and SEARCH are all the auditor's
        self.assertEqual([(h["tags"], h["a_nodes"], h["b_nodes"]) for h in live["hops"]],
                         [(h["tags"], h["a_nodes"], h["b_nodes"]) for h in ref["hops"]], qid)
        return live["connected"]

    def test_initial_state_agrees_for_every_chain(self):
        for row in self.sample.chains:
            self.check(row["qid"])

    def test_apply_and_revert_change_the_state_the_way_the_auditor_sees_it(self):
        for pid, qid in (("pr-r2-001", "syn-001"), ("pr-r1-001", "syn-003")):
            with self.subTest(pid):
                self.assertFalse(self.check(qid))
                res = self.apply(pid, f"k-{pid}")
                self.assertTrue(self.check(qid))
                rp = self.svc.revert_preview(res["event_id"])
                self.svc.revert_commit(res["event_id"], None, rp["preview_hash"], f"r-{pid}")
                self.assertFalse(self.check(qid))

    def test_partial_repair_agrees_with_the_auditor(self):
        self.apply("pr-r2-002", "k")
        self.assertFalse(self.check("syn-004"))


    def test_a_valid_two_step_r2_agrees_with_the_auditor(self):
        # Norland -> River Teth added in p1: Alma Vale - Norland - River Teth is a two-step path the auditor accepts
        from edgeprobation.hopmend import contracts as CC
        try:
            from tests.test_hopmend_contracts import rewrite
        except ModuleNotFoundError:  # the contract tests and their helper are not part of the public tree
            self.skipTest("needs the sample-rewriting helper of the contract tests, which the public tree does not hold")
        def f(rows):
            e = F.add_edit("Norland", "has river", "River Teth", "p1")
            rows.append({**rows[0], "proposal_id": "pr-r2-two-step", "targets": [{"qid": "syn-001", "hop_id": "h1"}],
                         "evidence": [{"passage_id": "p1", "sentence_index": 1, "text_span": "The village lies on the River Teth."}],
                         "fact": {"s_mention": "Norland", "rel": "has river", "o_mention": "River Teth"}, "edits": [e]})
        sd = Path(self.tmp.name) / "s2"
        F.build(sd)
        rewrite(sd, "proposals.jsonl", f)
        import json as _j
        m = _j.loads((sd / "manifest.json").read_text()); m["files"]["proposals.jsonl"]["count"] += 1
        (sd / "manifest.json").write_text(_j.dumps(m, sort_keys=True, indent=1) + "\n")
        sample = CC.load_sample(sd)
        svc = RepairService(sample, Path(self.tmp.name) / "o2")
        self.assertFalse(self.check("syn-001", svc))
        pv = svc.preview(["pr-r2-two-step"])
        svc.commit(["pr-r2-two-step"], pv["preview_hash"], "k")
        self.assertTrue(self.check("syn-001", svc))   # the screen-side value is the auditor's two-step connection
        self.assertTrue(svc.chain_view("syn-001")["reach"]["BOTH"])

    def test_reverting_only_the_unused_alias_relink_agrees_with_the_auditor(self):
        res = self.apply("pr-r1-001")
        ev = self.svc.audit[-1]
        evid = res["event_id"]
        # revert whichever RELINK moves the alias "the capital"; the other keeps the entity merged
        from edgeprobation.loop.state import mention_id
        alias = mention_id("p4", "the capital")
        one = next(i for i, ch in zip(ev["edit_ids"], [c for c in ev["changes"] if c["table"] == "assign"]) if ch["key"] == alias)
        rp = self.svc.revert_preview(evid, [one])
        self.svc.revert_commit(evid, [one], rp["preview_hash"], "k-alias")
        self.check("syn-003")

    def test_passage_and_search_reach_follow_the_state(self):
        for pid, qid in (("pr-r1-001", "syn-003"), ("pr-r2-001", "syn-001")):
            self.apply(pid, f"k-{pid}")
            self.check(qid)
        self.assertTrue(self.svc.chain_view("syn-003")["reach"]["PASSAGE"])


class PublishFailures(Base):
    def event_dirs(self):
        return sorted(p.name for p in self.out.iterdir() if p.name.startswith("op-"))

    def test_an_error_after_the_rename_reloads_the_event_and_refuses_writes(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        real = RS._fsync_dir
        def failing(path):
            if Path(path) == self.out:
                raise OSError("parent fsync failed")
            return real(path)
        with mock.patch.object(RS, "_fsync_dir", failing):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        self.assertEqual(self.event_dirs(), ["op-001"])
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "APPLIED")           # reads show what is on disk
        self.assertTrue(self.svc.chain_view("syn-001")["connected"])
        with self.assertRaises(ServiceError) as cm2:
            self.svc.commit(["pr-r2-002"], self.svc.preview(["pr-r2-002"])["preview_hash"], "k2")
        self.assertEqual(cm2.exception.code, "WRITE_DISABLED")
        again = self.make()
        self.assertEqual(again.proposal_status("pr-r2-001"), "APPLIED")
        self.assertEqual(again.commit(["pr-r2-001"], pv["preview_hash"], "k1")["proposal_id"], "pr-r2-001")  # retry replays

    def test_a_rename_that_fails_before_publishing_stays_retryable(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        with mock.patch.object(RS.os, "rename", side_effect=OSError("rename refused")):
            with self.assertRaises(OSError):
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertFalse(self.svc.write_disabled)
        self.assertEqual(self.event_dirs(), [])
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "PROPOSED")
        self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")   # a plain retry works
        self.assertEqual(self.event_dirs(), ["op-001"])

    def test_a_rename_that_completed_but_raised_before_the_mark_is_treated_as_published(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        real = RS.os.rename
        def rename_then_fail(a, b):
            real(a, b)
            raise OSError("interrupted after the rename")
        with mock.patch.object(RS.os, "rename", rename_then_fail):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        self.assertTrue(self.svc.write_disabled)
        self.assertEqual(self.event_dirs(), ["op-001"])
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "APPLIED")    # reads show what is on disk
        self.assertTrue(self.svc.chain_view("syn-001")["connected"])
        again = self.make()
        self.assertEqual(again.commit(["pr-r2-001"], pv["preview_hash"], "k1")["proposal_id"], "pr-r2-001")

    def test_publication_check_that_cannot_read_the_manifest_is_unknown_not_unpublished(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        real_rename, real_read = RS.os.rename, RS.Path.read_text
        calls = {"n": 0}
        def rename_then_fail(a, b):
            real_rename(a, b)
            raise OSError("interrupted after the rename")
        def read_text(self_, *args, **kw):
            if self_.name == "complete.json" and calls["n"] == 0:
                calls["n"] += 1
                raise OSError("transient read error")
            return real_read(self_, *args, **kw)
        with mock.patch.object(RS.os, "rename", rename_then_fail), mock.patch.object(RS.Path, "read_text", read_text):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        self.assertTrue(self.svc.write_disabled)
        n = len(self.svc.events)
        self.assertEqual((n, len(self.svc.audit), len(self.svc.entries)), (1, 1, 1))       # the reload then succeeded and is whole
        self.assertEqual(self.svc.state_hash(), self.svc.events[-1]["state_hash_after"])
        again = self.make()
        self.assertEqual(again.commit(["pr-r2-001"], pv["preview_hash"], "k1")["proposal_id"], "pr-r2-001")    # replay

    def test_the_final_directory_decides_even_when_the_temporary_name_exists_again(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        real = RS.os.rename
        def rename_recreate_tmp_fail(a, b):
            real(a, b)
            Path(a).mkdir()                      # both the temporary and the final directory now exist
            raise OSError("interrupted")
        with mock.patch.object(RS.os, "rename", rename_recreate_tmp_fail):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        self.assertTrue(self.svc.write_disabled)
        self.assertEqual(self.svc.proposal_status("pr-r2-001"), "APPLIED")
        self.assertEqual(self.make().proposal_status("pr-r2-001"), "APPLIED")   # the leftover .tmp-* directory is ignored

    def test_an_error_while_checking_the_outcome_is_unknown_and_disables_writes(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        with mock.patch.object(RS.os, "rename", side_effect=OSError("rename failed")), \
                mock.patch.object(RS.os.path, "lexists", side_effect=OSError("cannot look")):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        self.assertTrue(self.svc.write_disabled)
        self.assertEqual(self.event_dirs(), [])
        self.assertTrue(any(p.name.startswith(".tmp-") for p in self.out.iterdir()))   # kept for diagnosis

    def test_an_event_number_clash_with_the_temporary_directory_intact_stays_not_published(self):
        from edgeprobation.hopmend import repair_service as RS
        pv = self.svc.preview(["pr-r2-001"])
        real = RS.os.rename
        def clash(a, b):
            Path(b).mkdir()
            (Path(b) / "complete.json").write_text(json.dumps({"event_id": "f" * 64, "seq": 1}))
            (Path(b) / "x").write_text("keeps the directory non-empty")
            return real(a, b)                    # fails: the target directory is not empty
        with mock.patch.object(RS.os, "rename", clash):
            with self.assertRaises(OSError):
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k1")
        self.assertFalse(self.svc.write_disabled)                           # a plain, retryable failure

    def test_a_failed_recovery_keeps_the_last_validated_snapshot(self):
        from edgeprobation.hopmend import repair_service as RS
        self.apply("pr-r2-001", "k1")
        pv = self.svc.preview(["pr-r2-002"])
        before = (self.svc.state_hash(), len(self.svc.events), len(self.svc.audit), len(self.svc.entries), self.svc.last_seq)
        with mock.patch.object(RS, "_file_hash", side_effect=OSError("read error")):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-002"], pv["preview_hash"], "k2")   # the writer's own resync fails first
        self.assertEqual(cm.exception.code, "RECOVERY_FAILED")
        after = (self.svc.state_hash(), len(self.svc.events), len(self.svc.audit), len(self.svc.entries), self.svc.last_seq)
        self.assertEqual(before, after)                       # nothing half-installed
        self.assertEqual(self.event_dirs(), ["op-001"])

    def test_a_reload_failure_after_publishing_leaves_a_consistent_snapshot_and_disables_writes(self):
        from edgeprobation.hopmend import repair_service as RS
        self.apply("pr-r2-001", "k1")
        pv = self.svc.preview(["pr-r2-002"])
        flag = {"renamed": False}
        real_rename, real_hash = RS.os.rename, RS._file_hash
        def rename(a, b):
            real_rename(a, b); flag["renamed"] = True
        def file_hash(path):
            if flag["renamed"]:
                raise OSError("read error after the rename")
            return real_hash(path)
        with mock.patch.object(RS.os, "rename", rename), mock.patch.object(RS, "_file_hash", file_hash):
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-002"], pv["preview_hash"], "k2")
        self.assertEqual(cm.exception.code, "RESULT_UNCERTAIN")
        n = len(self.svc.events)
        self.assertEqual((n, len(self.svc.audit), len(self.svc.entries)), (1, 1, 1))     # the last validated snapshot, whole
        self.assertEqual(self.svc.state_hash(), self.svc.events[-1]["state_hash_after"])
        self.assertEqual(self.event_dirs(), ["op-001", "op-002"])
        self.assertEqual(self.make().proposal_status("pr-r2-002"), "APPLIED")

    def test_lock_file_problems_are_service_errors(self):
        import os as _os
        pv = self.svc.preview(["pr-r2-001"])
        lock = self.out / ".lock"
        for make in (lambda: lock.mkdir(), lambda: _os.mkfifo(lock), lambda: _os.symlink(self.out / "x", lock)):
            lock.unlink() if lock.is_symlink() or (lock.exists() and lock.is_file()) else (lock.rmdir() if lock.is_dir() else None)
            make()
            with self.assertRaises(ServiceError) as cm:
                self.svc.commit(["pr-r2-001"], pv["preview_hash"], "k")
            self.assertEqual(cm.exception.code, "IO_ERROR")
            lock.unlink() if (lock.is_symlink() or lock.is_fifo()) else lock.rmdir()
            lock.touch()

    def test_malformed_completion_manifests_fail_closed(self):
        self.apply("pr-r2-001")
        comp = self.out / "op-001" / "complete.json"
        good = comp.read_text()
        for bad in ("not json", json.dumps({**json.loads(good), "schema": "other/1"}),
                    json.dumps({**json.loads(good), "event_id": "0" * 64})):
            comp.write_text(bad)
            with self.assertRaises(ServiceError) as cm:
                self.make()
            self.assertEqual(cm.exception.code, "RECOVERY_FAILED")
        comp.write_text(good)
        self.make()

    def test_a_service_for_a_different_base_state_is_refused(self):
        import copy
        sample = copy.copy(self.sample)
        sample.state_hash = "0" * 64
        with self.assertRaises(ServiceError) as cm:
            RepairService(sample, Path(self.tmp.name) / "o9")
        self.assertEqual(cm.exception.code, "RUN_MISMATCH")


class RealProcesses(Base):
    SCRIPT = (
        "import sys, json\n"
        "from pathlib import Path\n"
        "from edgeprobation.hopmend import contracts as C\n"
        "from edgeprobation.hopmend.repair_service import RepairService, ServiceError\n"
        "sample = C.load_sample(sys.argv[1])\n"
        "svc = RepairService(sample, sys.argv[2])\n"
        "try:\n"
        "    r = svc.commit([sys.argv[3]], sys.argv[4], sys.argv[5])\n"
        "    print(json.dumps({'ok': r['event_id']}))\n"
        "except ServiceError as e:\n"
        "    print(json.dumps({'err': e.code}))\n")

    def run_children(self, specs):
        import subprocess, sys
        env = {**__import__("os").environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        procs = [subprocess.Popen([sys.executable, "-c", self.SCRIPT, str(self.sample_dir), str(self.out), *sp], stdout=subprocess.PIPE,
                                  text=True, env=env) for sp in specs]
        return [json.loads(p.communicate(timeout=60)[0].strip().splitlines()[-1]) for p in procs]

    def test_two_real_processes_committing_the_same_preview_leave_exactly_one_event(self):
        pv = self.svc.preview(["pr-r2-001"])
        res = self.run_children([("pr-r2-001", pv["preview_hash"], "ka"), ("pr-r2-001", pv["preview_hash"], "kb")])
        self.assertEqual(sorted(("ok" in r) for r in res), [False, True], res)
        self.assertEqual(sorted(p.name for p in self.out.iterdir() if p.name.startswith("op-")), ["op-001"])
        self.assertEqual(self.make().proposal_status("pr-r2-001"), "APPLIED")

    def test_a_process_with_a_stale_preview_is_refused_after_another_process_wrote(self):
        pa, pb = self.svc.preview(["pr-r2-001"]), self.svc.preview(["pr-r2-002"])
        first = self.run_children([("pr-r2-001", pa["preview_hash"], "ka")])
        second = self.run_children([("pr-r2-002", pb["preview_hash"], "kb")])
        self.assertIn("ok", first[0])
        self.assertEqual(second[0], {"err": "STALE_PREVIEW"})
        again = self.make()
        pb2 = again.preview(["pr-r2-002"])
        again.commit(["pr-r2-002"], pb2["preview_hash"], "kb2")
        self.assertEqual(self.make().proposal_status("pr-r2-001"), "APPLIED")


if __name__ == "__main__":
    unittest.main()
