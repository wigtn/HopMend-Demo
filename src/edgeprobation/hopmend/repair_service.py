"""HopMend repair service (spec section 6, W3): loop/transaction.py plus the duties the core does not have.

The core validates, seals and inverts edits on an in-memory State. This service adds:
* an OS process lock on the operator directory (flock) held for every write; under it the latest published state is
  recovered, the state hash is compared (CAS), the event number is allocated and the event is published;
* durable publishing: files, then the temporary directory, then rename, then the parent directory are fsynced, and each
  event carries a completion manifest (file hashes, before/after state hashes, sequence, run id, base state hash);
* fail-closed recovery: a missing or tampered file, a gap or duplicate number, another run or base state, a broken
  before/after chain or a ledger that fails its schema stops the service from starting;
* idempotent retries (key scope = operation + key, request fingerprint = SHA-256 of the canonical body, the stored
  response is replayed before the CAS), written inside the event so they are atomic with it;
* M0 rules: one proposal per request, a proposal's whole edit list sealed in one preview, apply -> revert with re-apply
  refused, only HUMAN_ONLY proposals, one RELINK per mention;
* a revert names its event id: it is computed from that event and that event's reverts only, and it is refused when a
  row it would undo was last written by another event still in effect.
After a published event nothing is trusted from memory: the state is reloaded from disk; if that fails the instance
refuses further writes (RESULT_UNCERTAIN). $0, no network.
"""
from __future__ import annotations

import copy
import fcntl
import json
import os
import re
import stat
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..loop import transaction as TX
from ..loop.state import State, StateError, sha
from . import contracts as C
from .fixture_audit import AuditContext
from .state_adapter import state_from_graph

HTTP = {"BAD_REQUEST": 400, "READ_ONLY": 403, "NOT_FOUND": 404, "STALE_PREVIEW": 409, "TAMPERED_PREVIEW": 409,
        "NO_OP": 409, "BAD_TRANSITION": 409, "PROPOSAL_CONFLICT": 409, "PARTIAL_EVENT": 409, "REVERT_CONFLICT": 409,
        "RUN_MISMATCH": 409, "IDEMPOTENCY_CONFLICT": 409, "LOCK_TIMEOUT": 503, "WRITE_DISABLED": 503,
        "RECOVERY_FAILED": 500, "RESULT_UNCERTAIN": 500, "IO_ERROR": 500, "TOO_LARGE": 413}
OP_DIR = re.compile(r"^op-(\d{3,})$")
STATE_FILES = ("edges.jsonl", "assignments.jsonl", "nodes.jsonl")


class ServiceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.http = code, message, HTTP.get(code, 400)


def _map(e: StateError) -> ServiceError:
    code = getattr(e, "code", str(e).split(":")[0])
    if code in ("STALE_PREVIEW", "TAMPERED_PREVIEW", "NO_OP", "BAD_TRANSITION", "PARTIAL_EVENT", "REVERT_CONFLICT"):
        return ServiceError(code, str(e))
    if code in ("ALREADY_REVERTED", "COMMIT_MISMATCH"):
        return ServiceError("BAD_TRANSITION", str(e))
    if code == "EDIT_NOT_COMMITTED":
        return ServiceError("NOT_FOUND", str(e))
    return ServiceError("BAD_REQUEST", str(e))


def state_from_sample(sample: C.Sample) -> State:
    """The loop State of a sample, built by the canonical adapter (the loader compared its hash with the manifest):
    one State edge per (view edge, passage)."""
    return state_from_graph(sample.graph)


class Evaluator:
    """Hop and chain connection on a State by the canonical path: State.write -> graph.load_loop -> Auditor.chain ->
    chain_reach (+ global_alignment), the same code the research scorer uses. Nothing here re-implements a rule. The audit
    graph of a State is built once and cached by the State hash."""

    def __init__(self, sample: C.Sample, initial: State):
        self.sample = sample
        self.origin: dict[str, set[str]] = {}
        for row in initial.assignment_log:
            self.origin.setdefault(row["node_id"], set()).add(row["mention_id"])
        self._ctx: dict[str, AuditContext] = {}

    def state_hash(self, state: State, known: str | None = None) -> str:
        """State.state_hash(). `known` is the hash the service computed when it installed that State; any other State is hashed here."""
        return known if known is not None else state.state_hash()

    def canon(self, state: State, nid: str) -> str:
        """The node a (possibly merged) node id stands for now; used for the sub-graph, not for scoring."""
        cur = state.current_assignments()
        targets = {cur.get(m) for m in self.origin.get(nid, ())}
        if nid not in targets and len(targets) == 1 and None not in targets:
            return next(iter(targets))
        return nid

    def context(self, state: State, known_hash: str | None = None) -> AuditContext:
        h = self.state_hash(state, known_hash)
        if h not in self._ctx:
            if len(self._ctx) >= 16:
                self._ctx.pop(next(iter(self._ctx)))
            self._ctx[h] = AuditContext(self.sample.graph, state)
        return self._ctx[h]

    def chain(self, state: State, row: dict, known_hash: str | None = None) -> dict:
        gold = {"qid": row["qid"], "hops": [{"id": h["hop_id"], "a": h["a"], "b": h["b"], "passages": h["passage_ids"]} for h in row["hops"]],
                "bridges": [{"left": b["left"], "right": b["right"], "entity": b["entity"]} for b in row["bridges"]]}
        res = self.context(state, known_hash).chain(gold)
        return {"qid": row["qid"], "connected": bool(res["connected"]), "need": res["need"], "primary": res["primary"],
                "hops": [{"hop_id": h["id"], "fact": bool(h["fact"]), "fact_forward": bool(h.get("fwd_a")), "tags": h["tags"],
                          "a_status": h["a_status"], "b_status": h["b_status"],
                          "a_nodes": h["a_nodes"], "b_nodes": h["b_nodes"]} for h in res["hops"]],
                "bridges": [{k: b[k] for k in ("left", "right", "entity", "state")} for b in res["bridges"]],
                "reach": res["reach"], "reach_basis": "computed"}


def _event_id(audit_row: dict, kind: str, target: str) -> str:
    """The id an event is stored under. The core's id hashes the sealed preview and a timestamp in seconds, so two events with the same
    changes in one second (the same relation applied by two proposals, or their reverts) would share it. The stored id also binds the
    proposal (commit) or the event it reverts (revert); ids already on disk are read as stored."""
    return sha(["hopmend-event", kind, audit_row["event_id"], target])


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_durable(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())


def _file_hash(path: Path) -> str:
    return C.sha256_hex(path.read_bytes())


@dataclass
class _Snap:
    """One validated view of the operator directory. Recovery builds a new one and it replaces the old one in a single step."""
    state: State
    audit: list
    entries: list
    events: list
    idem: dict
    last_seq: int


class RepairService:
    def __init__(self, sample: C.Sample, operator_dir: str | Path | None = None, *, clock=_now, lock_timeout: float = 5.0):
        self.sample = sample
        self.clock = clock
        self.lock_timeout = lock_timeout
        self.operator_dir = Path(operator_dir) if operator_dir else None
        self.lock = threading.RLock()
        self.write_disabled = False
        self.last_recovery_failed = False   # the latest write-entry recovery failed (the snapshot may be older than the disk)
        self.initial = state_from_sample(sample)
        self.base_hash = self.initial.state_hash()
        if self.base_hash != sample.state_hash or self.base_hash != sample.manifest["base_state_hash"]:
            raise ServiceError("RUN_MISMATCH", "the State built for this service differs from the sample's base state hash")
        # an immutable copy: changing the Sample object after loading cannot change what the service applies
        self.props = {p["proposal_id"]: copy.deepcopy(p) for p in sample.proposals}
        for p in self.props.values():
            self._check_proposal_shape(p)
        self.eval = Evaluator(sample, self.initial)
        self.chains = {r["qid"]: r for r in sample.chains}
        self._install(self._empty_snap())
        if self.operator_dir:
            if self.operator_dir.is_symlink():
                raise ServiceError("RECOVERY_FAILED", "the operator directory is a symlink")
            self.operator_dir.mkdir(parents=True, exist_ok=True)
            with self.lock:
                self._resync()

    # ---- proposal checks (service boundary, not only load time)
    def _check_proposal_shape(self, p: dict) -> None:
        pid = p["proposal_id"]
        if p["gate"]["status"] != "HUMAN_ONLY":
            raise ServiceError("BAD_TRANSITION", f"proposal {pid}: only HUMAN_ONLY proposals can be applied")
        relinks = [e["mention_id"] for e in p["edits"] if e["op"] == "RELINK"]
        if len(relinks) != len(set(relinks)):
            raise ServiceError("PROPOSAL_CONFLICT", f"proposal {pid}: one mention is moved more than once")
        adds = [e["edge"]["edge_id"] for e in p["edits"] if e["op"] == "ADD"]
        if len(adds) != len(set(adds)):
            raise ServiceError("PROPOSAL_CONFLICT", f"proposal {pid}: one edge is added more than once")

    def _install(self, snap: _Snap) -> None:
        # The hash is computed before anything is replaced: if it fails, the previous snapshot and its hash stay together. The service
        # never edits an installed State (every event produces a new State object installed here), so the hash is computed once per install.
        h = snap.state.state_hash()
        self.state, self.audit, self.entries = snap.state, snap.audit, snap.entries
        self.events, self.idem, self.last_seq = snap.events, snap.idem, snap.last_seq
        self._installed_hash = h

    def _empty_snap(self) -> _Snap:
        return _Snap(self.initial.copy(), [], [], [], {}, 0)

    # ---- locking
    @contextmanager
    def _writer(self):
        if self.read_only:
            raise ServiceError("READ_ONLY", "the server was started without an operator output directory")
        if self.write_disabled:
            raise ServiceError("WRITE_DISABLED", "an earlier write ended in an uncertain state; restart the service to recover")
        with self.lock:
            try:
                fd = os.open(self.operator_dir / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    os.close(fd)
                    raise ServiceError("IO_ERROR", "the lock file is not a regular file")
            except OSError as e:
                raise ServiceError("IO_ERROR", f"the lock file cannot be opened ({e.strerror})")
            try:
                deadline = time.monotonic() + self.lock_timeout
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() > deadline:
                            raise ServiceError("LOCK_TIMEOUT", "another process holds the operator directory lock")
                        time.sleep(0.02)
                try:
                    self._resync()  # the latest published state, whoever wrote it
                    self.last_recovery_failed = False
                except ServiceError:
                    self.last_recovery_failed = True
                    raise
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    def _resync(self) -> None:
        """Re-read the operator directory into a new snapshot and install it only when every check passed. A failed recovery
        leaves the last validated snapshot in place (reads keep serving it; the error is raised to the caller)."""
        self._install(self._load_disk())

    # ---- reads (one consistent snapshot under the lock)
    @property
    def read_only(self) -> bool:
        return self.operator_dir is None

    def snapshot(self) -> dict:
        with self.lock:
            return {"current_state_hash": self._installed_hash, "events": [dict(e) for e in self.events],
                    "write_disabled": self.write_disabled, "last_seq": self.last_seq,
                    "last_recovery_failed": self.last_recovery_failed}

    def state_hash(self) -> str:
        with self.lock:
            return self._installed_hash

    def chain_view(self, qid: str) -> dict:
        row = self.chains.get(qid)
        if row is None:
            raise ServiceError("NOT_FOUND", f"chain {qid}")
        with self.lock:
            return self.eval.chain(self.state, row)

    def _mention_info(self) -> dict:
        """mention id -> (passage id, surface) for every mention of the sample graph (immutable, built once)."""
        if getattr(self, "_mention_memo", None) is None:
            from ..loop.state import mention_id as _mid
            info = {}
            for n in self.sample.graph["nodes"]:
                for pid in n["passage_ids"]:
                    for surf in [n["name"], *n["aliases"]]:
                        info[_mid(pid, surf)] = (pid, surf)
            self._mention_memo = info
        return self._mention_memo

    def revision(self) -> int:
        with self.lock:
            return len(self.events)

    def subgraph(self, qid: str) -> dict:
        """Nodes, edges and passages that explain a chain on the current State: the end nodes of its hops as the canonical
        auditor sees them, the other end of every added edge that touches them (so a two-step repair shows its middle node),
        and the State edges between those nodes. Aliases and passages of a node are the mentions currently assigned to it."""
        row = self.chains.get(qid)
        if row is None:
            raise ServiceError("NOT_FOUND", f"chain {qid}")
        with self.lock:
            st = self.state
            info = self._mention_info()
            cur = st.current_assignments()
            base_edges = set(self.initial.edges)
            view = self.eval.chain(st, row, self._installed_hash)
            base_ids = {n for h in view["hops"] for n in h["a_nodes"] + h["b_nodes"]}   # fixed before anything is added to it
            ends = {eid: st.endpoints(e, cur) for eid, e in st.edges.items()}
            # edges added by committed events whose proposal targets THIS chain (an edge another chain's repair added is not shown)
            proposal_of = {ev["event_id"]: ev["proposal_id"] for ev in self.events if ev["kind"] == "COMMIT"}
            mine = set()
            for a in self.audit:
                pid = proposal_of.get(a["event_id"]) if a["op"] == "COMMIT" else None
                if pid in self.props and any(t["qid"] == qid for t in self.props[pid]["targets"]):
                    mine |= {x for x in a["changed_edge_ids"] if x in st.edges and x not in base_edges}
            live_ids = set(base_ids)
            for eid in sorted(mine):                      # one step only: the other end of an added edge that touches a hop end node
                s_, o_ = ends[eid]
                if s_ and o_ and (s_ in base_ids or o_ in base_ids):
                    live_ids |= {s_, o_}
            by_node = {nid: {"node_id": nid, "name": st.nodes[nid]["label"], "aliases": set(), "passage_ids": set()}
                       for nid in live_ids if nid in st.nodes}
            for mid, nid in cur.items():
                if nid in by_node and mid in info:
                    pid, surf = info[mid]
                    by_node[nid]["passage_ids"].add(pid)
                    if surf != by_node[nid]["name"]:
                        by_node[nid]["aliases"].add(surf)
            order = []                                           # deterministic: hop end nodes in chain order, then the rest by id
            for h in view["hops"]:
                for n in h["a_nodes"] + h["b_nodes"]:
                    if n in by_node and n not in order:
                        order.append(n)
            order += sorted(n for n in by_node if n not in order)
            nodes = [{**by_node[n], "aliases": sorted(by_node[n]["aliases"]), "passage_ids": sorted(by_node[n]["passage_ids"])} for n in order]
            edges = []
            for eid, e in st.edges.items():
                s_, o_ = ends[eid]
                if s_ in by_node and o_ in by_node:
                    edges.append({"edge_id": eid, "s": s_, "o": o_, "rel": e["p_label"], "passage_ids": [e["passage_id"]],
                                  "status": e["status"], "added": eid not in base_edges})
            pids = {p for h in row["hops"] for p in h["passage_ids"]} | {p for n in nodes for p in n["passage_ids"]}
            passages = [p for p in self.sample.graph["passages"] if p["passage_id"] in pids]
            return {"nodes": nodes, "edges": edges, "passages": passages, "current_state_hash": st.state_hash(),
                    "revision": len(self.events)}

    def proposal_status(self, pid: str) -> str:
        """PROPOSED, APPLIED, PARTIALLY_REVERTED or REVERTED (all of the proposal's edits reverted)."""
        with self.lock:
            applied, reverted = set(), set()
            for ev in self.events:
                if ev["proposal_id"] != pid:
                    continue
                (applied if ev["kind"] == "COMMIT" else reverted).update(ev["edit_ids"])
            if not applied:
                return "PROPOSED"
            if not (applied & reverted):
                return "APPLIED"
            return "REVERTED" if applied <= reverted else "PARTIALLY_REVERTED"

    # ---- recovery (fail closed)
    def _fail(self, msg: str):
        raise ServiceError("RECOVERY_FAILED", msg)

    def _load_disk(self) -> _Snap:
        try:
            return self._load_disk_checked()
        except ServiceError:
            raise
        except Exception as e:  # unreadable or malformed files, missing keys, bad JSON: all one fail-closed error
            raise ServiceError("RECOVERY_FAILED", f"the operator directory could not be read: {type(e).__name__}")

    def _load_disk_checked(self) -> _Snap:
        snap = self._empty_snap()
        found = []
        for p in self.operator_dir.iterdir():
            if p.name.startswith("."):
                continue  # .lock and .tmp-* directories of unfinished writes
            m = OP_DIR.match(p.name)
            if not m:
                self._fail(f"unexpected entry {p.name!r} in the operator directory")
            found.append((int(m.group(1)), p))
        found.sort()
        if [n for n, _ in found] != list(range(1, len(found) + 1)):
            self._fail(f"event numbers are not 1..{len(found)}: {[n for n, _ in found]}")
        prev_hash = self.base_hash
        for n, d in found:
            if d.is_symlink() or not d.is_dir():
                self._fail(f"{d.name} is not a plain directory")
            cm = d / "complete.json"
            if not cm.is_file() or cm.is_symlink():
                self._fail(f"{d.name} has no completion manifest")
            comp = json.loads(cm.read_text())
            want = set(comp["files"]) | {"complete.json"}
            sd = d / "state"
            if not sd.is_dir() or sd.is_symlink():
                self._fail(f"{d.name}: state directory missing")
            have = {x.name for x in d.iterdir() if x.name != "state"} | {f"state/{x.name}" for x in sd.iterdir()}
            if have != want:
                self._fail(f"{d.name}: files differ from the completion manifest")
            for fname, h in comp["files"].items():
                f = d / fname
                if f.is_symlink() or not f.is_file() or _file_hash(f) != h:
                    self._fail(f"{d.name}/{fname}: missing or changed")
            led = json.loads((d / "ledger.json").read_text())
            try:
                C.validate(led, C.SCHEMAS[C.SCHEMA_LEDGER])
            except C.ContractError as e:
                self._fail(f"{d.name}: ledger fails its schema: {e}")
            if comp.get("schema") != C.SCHEMA_EVENT_COMPLETE or comp["event_id"] != led["event_id"]:
                self._fail(f"{d.name}: the completion manifest does not belong to this ledger")
            if comp["seq"] != n or comp["run_id"] != self.sample.run_id or led["run_id"] != self.sample.run_id:
                self._fail(f"{d.name}: sequence or run id differs")
            if comp["base_state_hash"] != self.base_hash:
                self._fail(f"{d.name}: another base state")
            en = led["entries"][0]
            if en["state_hash_before"] != prev_hash or comp["state_hash_before"] != prev_hash:
                self._fail(f"{d.name}: the before-state does not follow the previous event")
            st = State.read(d / "state")
            if st.state_hash() != en["state_hash_after"] or comp["state_hash_after"] != en["state_hash_after"]:
                self._fail(f"{d.name}: the stored state does not match its after-hash")
            prev_hash = en["state_hash_after"]
            snap.state = st
            snap.entries.append(en)
            rows = [json.loads(x) for x in (d / "audit.jsonl").read_text().splitlines() if x.strip()]
            if [r["event_id"] for r in rows] != [led["event_id"]]:
                self._fail(f"{d.name}: the audit row does not belong to this ledger")
            snap.audit.extend(rows)
            snap.events.append({"event_id": led["event_id"], "kind": en["kind"], "proposal_id": en["proposal_id"],
                                "at": en["at"], "edit_ids": en["edit_ids"], "reverts_event_id": en["reverts_event_id"],
                                "state_hash_before": en["state_hash_before"], "state_hash_after": en["state_hash_after"],
                                "paths_before": led["paths_before"],
                                "paths_after": led["paths_after"], "generator_id": en["generator_id"]})
            if (d / "idempotency.json").is_file():
                rec = json.loads((d / "idempotency.json").read_text())
                if "state_hash_before" not in rec["response"]:   # stored before responses carried it: filled in memory from this event's ledger
                    rec["response"] = {**rec["response"], "state_hash_before": en["state_hash_before"]}
                snap.idem[(rec["scope"], rec["key"])] = rec
            snap.last_seq = n
        return snap

    def _publish(self, audit_row: dict, entry: dict, paths_before, paths_after, new_state: State, idem: dict, pub: dict) -> None:
        seq = self.last_seq + 1
        tmp = self.operator_dir / f".tmp-{uuid.uuid4().hex}"
        tmp.mkdir()
        try:
            led = {"schema": C.SCHEMA_LEDGER, "run_id": self.sample.run_id, "event_id": audit_row["event_id"],
                   "entries": [entry], "paths_before": paths_before, "paths_after": paths_after}
            C.validate(led, C.SCHEMAS[C.SCHEMA_LEDGER])  # what is written must pass its own schema
            _write_durable(tmp / "audit.jsonl", json.dumps(audit_row, sort_keys=True) + "\n")
            _write_durable(tmp / "ledger.json", json.dumps(led, sort_keys=True, indent=1) + "\n")
            _write_durable(tmp / "idempotency.json", json.dumps(idem, sort_keys=True) + "\n")
            new_state.write(tmp / "state")  # fsyncs each file
            _fsync_dir(tmp / "state")
            files = {name: _file_hash(tmp / name) for name in ("audit.jsonl", "ledger.json", "idempotency.json")}
            files.update({f"state/{n}": _file_hash(tmp / "state" / n) for n in STATE_FILES})
            comp = {"schema": C.SCHEMA_EVENT_COMPLETE, "seq": seq, "run_id": self.sample.run_id,
                    "base_state_hash": self.base_hash, "event_id": audit_row["event_id"],
                    "state_hash_before": entry["state_hash_before"], "state_hash_after": entry["state_hash_after"],
                    "files": files}
            _write_durable(tmp / "complete.json", json.dumps(comp, sort_keys=True, indent=1) + "\n")
            _fsync_dir(tmp)
            final = self.operator_dir / f"op-{seq:03d}"
            try:
                os.rename(tmp, final)
            except BaseException:
                # An exception from the rename call proves nothing: look at the target before deciding.
                state = self._publication_state(final, audit_row["event_id"], seq, tmp)
                if state == "PUBLISHED":
                    pub["renamed"] = True
                elif state == "UNKNOWN":
                    pub["unknown"] = True
                raise
            pub["renamed"] = True  # from here on the event is on disk, whatever happens next
            _fsync_dir(self.operator_dir)
        except BaseException:
            if not pub.get("unknown"):   # leave the temporary directory for diagnosis when the outcome is not known
                import shutil
                shutil.rmtree(tmp, ignore_errors=True)
            raise

    @staticmethod
    def _publication_state(final: Path, event_id: str, seq: int, tmp: Path) -> str:
        """After an exception from the rename call, decide what happened to the event directory:
        PUBLISHED      the target exists and its completion manifest names this event and sequence;
        NOT_PUBLISHED  the target does not exist and the temporary directory is still there, or the target is another event's
                       directory (a number clash) and the temporary directory is still there;
        UNKNOWN        everything else, including any error while looking. UNKNOWN is never treated as not published."""
        try:
            if not os.path.lexists(final):
                return "NOT_PUBLISHED" if tmp.is_dir() else "UNKNOWN"
            if final.is_symlink() or not final.is_dir():
                return "UNKNOWN"
            try:
                comp = json.loads((final / "complete.json").read_text())
            except Exception:
                return "UNKNOWN"
            if comp.get("event_id") == event_id and comp.get("seq") == seq:
                return "PUBLISHED"
            return "NOT_PUBLISHED" if tmp.is_dir() else "UNKNOWN"
        except Exception:
            return "UNKNOWN"

    def _publish_and_reload(self, audit_row, entry, paths_before, paths_after, new_state, idem) -> None:
        """Publish one event and install what is on disk. An error before the rename means nothing was published and is
        raised as it is. An error after the rename (a failed parent fsync, an interrupted reload) means the event is on disk
        but its durability or visibility is not confirmed: the instance reloads what it can, refuses further writes and
        reports RESULT_UNCERTAIN; a restart recovers from the directory."""
        pub = {"renamed": False}
        try:
            self._publish(audit_row, entry, paths_before, paths_after, new_state, idem, pub)
        except BaseException:
            if not pub["renamed"] and not pub.get("unknown"):
                raise                     # confirmed not published: the original error, writes stay possible, a retry is safe
            self.write_disabled = True
            try:
                self._resync()
            except Exception:
                pass  # keep the last validated snapshot
            raise ServiceError("RESULT_UNCERTAIN", "the event is on disk, or may be, but a step around publishing failed (durability or "
                                                   "outcome not confirmed); writes are refused until the service restarts")
        try:
            self._resync()
        except Exception:
            self.write_disabled = True
            raise ServiceError("RESULT_UNCERTAIN", "the event was published but the state could not be reloaded; writes are "
                                                   "refused until the service restarts")

    # ---- helpers
    def _proposal(self, pid: str) -> dict:
        p = self.props.get(pid)
        if p is None:
            raise ServiceError("NOT_FOUND", f"proposal {pid}")
        if p["applies_to"]["run_id"] != self.sample.run_id:
            raise ServiceError("RUN_MISMATCH", f"proposal {pid}")
        return p

    def _paths(self, state: State, qids) -> dict:
        known = self._installed_hash if state is self.state else None
        return {q: self.eval.chain(state, self.chains[q], known) for q in sorted(qids)}

    def _fingerprint(self, body: dict) -> str:
        return C.sha256_hex(C.canon(body))

    def _plan(self, proposal_ids: list[str]) -> dict:
        if not isinstance(proposal_ids, list) or not proposal_ids or len(set(proposal_ids)) != len(proposal_ids):
            raise ServiceError("BAD_REQUEST", "proposal_ids must be a non-empty list without repeats")
        if len(proposal_ids) != 1:
            raise ServiceError("BAD_REQUEST", "M0 applies one proposal per request")
        pid = proposal_ids[0]
        p = self._proposal(pid)
        if self.proposal_status(pid) != "PROPOSED":
            raise ServiceError("BAD_TRANSITION", f"proposal {pid} was already applied or reverted; re-apply is not supported in M0")
        try:
            sealed = TX.preview(self.state, p["edits"])
        except StateError as e:
            code = getattr(e, "code", "")
            raise ServiceError("PROPOSAL_CONFLICT" if code in ("NO_OP", "BAD_TRANSITION", "NO_SUCH_EDGE") else _map(e).code,
                               f"proposal {pid}: {e}")
        return {"proposal_id": pid, "sealed": sealed, "edits": p["edits"], "targets": p["targets"], "proposal": p}

    def _view(self, plan: dict) -> dict:
        after = TX.applied(self.state, plan["sealed"])
        qids = {t["qid"] for t in plan["targets"]}
        sealed = plan["sealed"]
        return {"proposal_id": plan["proposal_id"], "preview_hash": sealed["preview_hash"],
                "state_hash_before": self.state.state_hash(), "state_hash_after": after.state_hash(),
                "edits": plan["edits"], "edit_ids": sealed["edit_ids"], "changed_edge_ids": sealed["changed_edge_ids"],
                "paths_before": self._paths(self.state, qids), "paths_after": self._paths(after, qids)}

    # ---- repairs
    def preview(self, proposal_ids: list[str]) -> dict:
        with self.lock:
            return self._view(self._plan(proposal_ids))

    def _idem_lookup(self, scope: str, key: str, fp: str):
        rec = self.idem.get((scope, key))
        if rec is None:
            return None
        if rec["fingerprint"] != fp:
            raise ServiceError("IDEMPOTENCY_CONFLICT", "the idempotency key was used with a different request body")
        return rec["response"]

    def commit(self, proposal_ids: list[str], preview_hash: str, idempotency_key: str, actor: str = "operator") -> dict:
        body = {"proposal_ids": list(proposal_ids), "preview_hash": preview_hash, "actor": actor}
        scope, fp = f"{self.sample.run_id}:commit", self._fingerprint(body)
        with self._writer():
            replay = self._idem_lookup(scope, idempotency_key, fp)
            if replay is not None:
                return replay
            plan = self._plan(proposal_ids)
            view = self._view(plan)
            if view["preview_hash"] != preview_hash:
                raise ServiceError("STALE_PREVIEW", "the state or the proposal changed since the preview; request a new preview")
            try:
                new_state, audit_row = TX.commit(self.state, plan["sealed"], plan["edits"], actor=actor, at=self.clock())
            except StateError as e:
                raise _map(e)
            audit_row = {**audit_row, "event_id": _event_id(audit_row, "commit", plan["proposal_id"])}
            qids = {t["qid"] for t in plan["targets"]}
            entry = {"proposal_id": plan["proposal_id"], "edit_ids": audit_row["edit_ids"],
                     "state_hash_before": audit_row["state_hash_before"], "state_hash_after": audit_row["state_hash_after"],
                     "preview_hash": audit_row["preview_hash"], "actor": actor, "at": audit_row["at"], "kind": "COMMIT",
                     "reverts_event_id": None, "generator_id": plan["proposal"]["generator"]["generator_id"]}
            resp = {"event_id": audit_row["event_id"], "proposal_id": plan["proposal_id"],
                    "state_hash_before": audit_row["state_hash_before"], "state_hash_after": audit_row["state_hash_after"]}
            idem = {"scope": scope, "key": idempotency_key, "fingerprint": fp, "response": resp}
            self._publish_and_reload(audit_row, entry, self._paths(self.state, qids), self._paths(new_state, qids), new_state, idem)
            return resp

    def _event(self, event_id: str) -> dict:
        for a in self.audit:
            if a["event_id"] == event_id and a["op"] == "COMMIT":
                return a
        raise ServiceError("NOT_FOUND", f"event {event_id}")

    def _revert_ids(self, event_id: str, edit_ids: list[str] | None) -> tuple[dict, list[str]]:
        ev = self._event(event_id)
        if edit_ids is None:
            return ev, list(ev["edit_ids"])
        if not isinstance(edit_ids, list) or not edit_ids or len(set(edit_ids)) != len(edit_ids):
            raise ServiceError("BAD_REQUEST", "edit_ids must be null or a non-empty list without repeats")
        if not set(edit_ids) <= set(ev["edit_ids"]):
            raise ServiceError("BAD_REQUEST", "edit_ids must be edits of that event")
        return ev, sorted(edit_ids)

    @staticmethod
    def _revert_hash(tx_hash: str, event_id: str, ids: list[str]) -> str:
        """The preview hash of a revert binds the core's seal to the event and the chosen edits."""
        return sha(["hopmend-revert", tx_hash, event_id, sorted(ids)])

    def _revert_log(self, ev: dict) -> list[dict]:
        """The audit rows a revert of one event is computed from: its COMMIT row and the REVERT rows of that same event.
        An edit id is a hash of the edit's content, so another event that made the same change carries the same ids; with
        the whole log, that event's commit or revert would decide this revert (ALREADY_REVERTED, REVERT_CONFLICT)."""
        mine = {e["event_id"] for e in self.events if e["kind"] == "REVERT" and e["reverts_event_id"] == ev["event_id"]}
        return [ev] + [a for a in self.audit if a["op"] == "REVERT" and a["event_id"] in mine]

    def _check_last_writer(self, event_id: str, changes: list[dict]) -> None:
        """REVERT_CONFLICT when a row the revert would undo was last written by another event that is still in effect. The
        core compares values only, so a row that later events changed and set back to the same value passes its check."""
        owners: dict[tuple, list[str]] = {}
        for a, e in zip(self.audit, self.events):   # one audit row per event, in event order
            for ch in a["changes"]:
                k = (ch["table"], ch["key"])
                if e["kind"] == "COMMIT":
                    owners.setdefault(k, []).append(e["event_id"])
                elif e["reverts_event_id"] in owners.get(k, ()):
                    owners[k].remove(e["reverts_event_id"])
        for ch in changes:
            last = owners.get((ch["table"], ch["key"]))
            if last and last[-1] != event_id:
                raise ServiceError("REVERT_CONFLICT", f"{ch['table']} {ch['key']} was changed by a later event")

    def _seal_revert(self, ev: dict, ids: list[str]) -> tuple[list[dict], dict]:
        log = self._revert_log(ev)
        try:
            sealed = TX.preview_revert(self.state, log, ids)
        except StateError as e:
            raise _map(e)
        self._check_last_writer(ev["event_id"], sealed["changes"])
        return log, sealed

    def revert_preview(self, event_id: str, edit_ids: list[str] | None = None) -> dict:
        with self.lock:
            ev, ids = self._revert_ids(event_id, edit_ids)
            _, sealed = self._seal_revert(ev, ids)
            return {"preview_hash": self._revert_hash(sealed["preview_hash"], event_id, ids),
                    "state_hash_before": sealed["state_hash_before"], "state_hash_after": sealed["state_hash_after"],
                    "edit_ids": sealed["edit_ids"], "changed_edge_ids": sealed["changed_edge_ids"]}

    def revert_commit(self, event_id: str, edit_ids: list[str] | None, preview_hash: str, idempotency_key: str,
                      actor: str = "operator") -> dict:
        body = {"event_id": event_id, "edit_ids": edit_ids, "preview_hash": preview_hash, "actor": actor}
        scope, fp = f"{self.sample.run_id}:revert", self._fingerprint(body)
        with self._writer():
            replay = self._idem_lookup(scope, idempotency_key, fp)
            if replay is not None:
                return replay
            ev, ids = self._revert_ids(event_id, edit_ids)
            log, sealed = self._seal_revert(ev, ids)
            if self._revert_hash(sealed["preview_hash"], event_id, ids) != preview_hash:
                raise ServiceError("STALE_PREVIEW", "the state, the event or the chosen edits differ from the preview; request a new preview")
            try:
                new_state, audit_row = TX.commit_revert(self.state, sealed, log, ids, actor=actor, at=self.clock())
            except StateError as e:
                raise _map(e)
            audit_row = {**audit_row, "event_id": _event_id(audit_row, "revert", event_id)}
            pid = next((e["proposal_id"] for e in self.events if e["event_id"] == event_id and e["kind"] == "COMMIT"), None)
            if pid is None:
                raise ServiceError("NOT_FOUND", f"event {event_id}")
            qids = {t["qid"] for t in self.props[pid]["targets"]} if pid in self.props else set()
            entry = {"proposal_id": pid, "edit_ids": ids, "state_hash_before": audit_row["state_hash_before"],
                     "state_hash_after": audit_row["state_hash_after"], "preview_hash": audit_row["preview_hash"],
                     "actor": actor, "at": audit_row["at"], "kind": "REVERT", "reverts_event_id": event_id,
                     "generator_id": self.props[pid]["generator"]["generator_id"] if pid in self.props else None}
            resp = {"event_id": audit_row["event_id"], "proposal_id": pid, "state_hash_before": audit_row["state_hash_before"],
                    "state_hash_after": audit_row["state_hash_after"]}
            idem = {"scope": scope, "key": idempotency_key, "fingerprint": fp, "response": resp}
            self._publish_and_reload(audit_row, entry, self._paths(self.state, qids), self._paths(new_state, qids), new_state, idem)
            return resp
