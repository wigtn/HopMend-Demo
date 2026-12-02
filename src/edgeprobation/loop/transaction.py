"""FR-011 loop transaction core: preview -> commit, selective revert.

Operations (proposal kind -> operation: DELETE -> DEPRECATE, REPLACE -> REPLACE,
RELINK -> RELINK, SPLIT_ENTITY -> SPLIT_ENTITY):

* ``ADD``            {"op", "edge"}: a PROBATION edge becomes MAIN, or a new edge is added as MAIN
* ``REPLACE``        {"op", "target", "edge"}: target -> DEPRECATED, replacement edge -> MAIN
* ``DEPRECATE``      {"op", "target"}: MAIN | PROBATION -> DEPRECATED
* ``RESTORE``        {"op", "target"}: DEPRECATED -> MAIN (the only way back, FR-007(c))
* ``RELINK``         {"op", "mention_id", "node_id"}: move one mention to an existing node
* ``SPLIT_ENTITY``   {"op", "node_id", "new_node": {"node_id", "label"}, "mention_ids"}: move mentions of a node to a new node

Invariants (PRD FR-011, §7 "실행 정확성"):

* a commit applies exactly what its preview sealed (preview hash = hash of
  state before, edits, state after, impact snapshot);
* a preview made on another state is refused (``STALE_PREVIEW``) and a
  preview whose sealed content does not match is refused (``TAMPERED_PREVIEW``);
* edges outside the declared targets keep their hash (``NON_TARGET_CHANGED``
  aborts the operation);
* single and batch selective revert from the audit log; a revert whose target
  was changed by a later edit is refused (``REVERT_CONFLICT``);
* a subset of one event's edits can be reverted alone (one edge of a gate
  batch, one proposal) when its change rows do not share a row with the event's
  other edits (``PARTIAL_EVENT`` otherwise). The edit -> change-row map is
  rebuilt from the change rows of ADD / DEPRECATE / RESTORE / RELINK edits
  (``edit_change_map``), so the audit row format is unchanged and rows written
  before this rule work too. REPLACE / SPLIT_ENTITY edits revert with their
  whole event (the runner commits one proposal per event).

The audit row (``loop-audit/v1``) keeps the before/after values of every
change so a revert does not need the old state files. There is no query id.
"""

from __future__ import annotations

from typing import Any, Callable

from .state import DEPRECATED, MAIN, PROBATION, State, StateError, _canon, mention_id, sha

OPS = ("ADD", "REPLACE", "DEPRECATE", "RESTORE", "RELINK", "SPLIT_ENTITY")
PROPOSAL_TO_OP = {"DELETE": "DEPRECATE", "REPLACE": "REPLACE", "RELINK": "RELINK", "SPLIT_ENTITY": "SPLIT_ENTITY"}

ImpactFn = Callable[[State, State, list[str]], dict[str, Any]]


def edit_id(edit: dict[str, Any]) -> str:
    return sha(["edit", edit])


def _row(e: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if e is None else {k: v for k, v in e.items() if k != "seq"}


# ---------------------------------------------------------------- changes
# A change is {"table": "edge"|"assign"|"node", "key", "before", "after"}; for edges the
# values are rows without ``seq``, for assignments node ids, for nodes node rows.

def _plan(state: State, edits: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], set[str]]:
    """Validate edits against ``state`` and return (changes, declared target edge ids).

    ``work`` is a shallow copy: this function only replaces rows (never mutates one in place), so the input state
    is untouched without a deep copy of every edge row (a deep copy per edit made a 3.7k-edge gate batch take hours)."""
    work = _shallow(state)
    changes: list[dict[str, Any]] = []
    declared: set[str] = set()
    moved: set[str] = set()

    def set_edge(edge_id: str, after: dict[str, Any] | None) -> None:
        before = _row(work.edges.get(edge_id))
        changes.append({"table": "edge", "key": edge_id, "before": before, "after": after})
        declared.add(edge_id)
        if after is None:
            work.edges.pop(edge_id, None)
        else:
            work.edges[edge_id] = dict(after)

    def set_status(edge_id: str, allowed: tuple[str, ...], to: str, op: str) -> None:
        e = work.edges.get(edge_id)
        if e is None:
            raise StateError("NO_SUCH_EDGE", f"{op} {edge_id}")
        if e["status"] not in allowed:
            raise StateError("BAD_TRANSITION", f"{op} {edge_id}: {e['status']} -> {to}")
        set_edge(edge_id, {**_row(e), "status": to})

    def add(edge: dict[str, Any], op: str) -> None:
        cur = work.edges.get(edge["edge_id"])
        if cur is None:
            row = {**edge, "status": MAIN}
            work.check_edge(row)
            set_edge(edge["edge_id"], row)
        elif cur["status"] == PROBATION:
            set_status(edge["edge_id"], (PROBATION,), MAIN, op)
        else:
            raise StateError("BAD_TRANSITION", f"{op} {edge['edge_id']}: already {cur['status']} (DEPRECATED needs RESTORE)")

    def move(mid: str, node: str, cause: str) -> None:
        cur = work.current_assignments().get(mid)
        if cur is None:
            raise StateError("NO_SUCH_MENTION", mid)
        if cur == node:
            raise StateError("NO_OP", f"{mid} already on {node}")
        changes.append({"table": "assign", "key": mid, "before": cur, "after": node, "cause": cause})
        work.assignment_log.append({"mention_id": mid, "node_id": node, "cause": cause})
        moved.add(mid)

    for ed in edits:
        op = ed.get("op")
        if op not in OPS:
            raise StateError("BAD_OP", f"{op!r}")
        if op == "ADD":
            add(ed["edge"], op)
        elif op == "REPLACE":
            if ed["edge"]["edge_id"] == ed["target"]:
                raise StateError("NO_OP", "replacement equals target")
            set_status(ed["target"], (MAIN, PROBATION), DEPRECATED, op)
            add(ed["edge"], op)
        elif op == "DEPRECATE":
            set_status(ed["target"], (MAIN, PROBATION), DEPRECATED, op)
        elif op == "RESTORE":
            set_status(ed["target"], (DEPRECATED,), MAIN, op)
        elif op == "RELINK":
            if ed["node_id"] not in work.nodes:
                raise StateError("NO_SUCH_NODE", ed["node_id"])
            move(ed["mention_id"], ed["node_id"], "RELINK")
        elif op == "SPLIT_ENTITY":
            src, new = ed["node_id"], ed["new_node"]
            if src not in work.nodes:
                raise StateError("NO_SUCH_NODE", src)
            if new["node_id"] in work.nodes:
                raise StateError("NODE_EXISTS", new["node_id"])
            mids = list(ed["mention_ids"])
            cur = work.current_assignments()
            if not mids or any(cur.get(m) != src for m in mids):
                raise StateError("BAD_SPLIT", "every split mention must be on the source node")
            if len(mids) == sum(1 for v in cur.values() if v == src):
                raise StateError("BAD_SPLIT", "a split must leave at least one mention on the source node")
            row = {"label": new["label"], "source_passage_ids": sorted(new.get("source_passage_ids", [])),
                   "split_from": src}
            changes.append({"table": "node", "key": new["node_id"], "before": None, "after": row})
            work.nodes[new["node_id"]] = row
            for m in mids:
                move(m, new["node_id"], "SPLIT_ENTITY")

    # extracted edges whose endpoint mention moved are targets too
    for i, e in (state.edges.items() if moved else ()):
        if e["kind"] == "EXTRACTED":
            ends = {mention_id(e["passage_id"], e["s_mention"])}
            if e.get("o_mention") is not None:
                ends.add(mention_id(e["passage_id"], e["o_mention"]))
            if ends & moved:
                declared.add(i)
    return changes, declared


def _shallow(state: State) -> State:
    """A copy whose tables are new containers holding the same row objects (rows are replaced, never mutated)."""
    return State(edges=dict(state.edges), assignment_log=list(state.assignment_log), nodes=dict(state.nodes),
                 seq=state.seq)


def _apply(state: State, changes: list[dict[str, Any]], *, revert_of: str | None = None) -> State:
    out = state.copy()
    for ch in changes:
        if ch["table"] == "edge":
            if ch["after"] is None:
                out.edges.pop(ch["key"], None)
            else:
                out.seq += 1
                out.edges[ch["key"]] = {**ch["after"], "seq": out.seq}
        elif ch["table"] == "assign":
            row = {"mention_id": ch["key"], "node_id": ch["after"], "cause": ch.get("cause", "RELINK")}
            if revert_of:
                row["revert_of"] = revert_of
            out.assignment_log.append(row)
        elif ch["table"] == "node":
            if ch["after"] is None:
                out.nodes.pop(ch["key"], None)
            else:
                out.nodes[ch["key"]] = dict(ch["after"])
    return out


def _check_non_targets(before: State, after: State, declared: set[str]) -> list[str]:
    hb, ha = before.edge_hashes(), after.edge_hashes()
    changed = sorted(i for i in set(hb) | set(ha) if hb.get(i) != ha.get(i))
    stray = [i for i in changed if i not in declared]
    if stray:
        raise StateError("NON_TARGET_CHANGED", f"{len(stray)} edges outside the targets changed: {stray[:3]}")
    return changed


def _seal(kind: str, state: State, changes: list[dict[str, Any]], declared: set[str], edit_ids: list[str],
          impact: ImpactFn | None, revert_of: str | None = None) -> dict[str, Any]:
    after = _apply(state, changes, revert_of=revert_of)
    changed = _check_non_targets(state, after, declared)
    snapshot = impact(state, after, changed) if impact else _NO_IMPACT
    return _sealed(kind, state.state_hash(), after.state_hash(), edit_ids, changes, changed, snapshot)


_NO_IMPACT = {"inferred_edges": [], "paths": None}


def _sealed(kind: str, before_h: str, after_h: str, edit_ids: list[str], changes: list[dict[str, Any]],
            changed: list[str], snapshot: dict[str, Any]) -> dict[str, Any]:
    body = {"kind": kind, "state_hash_before": before_h, "state_hash_after": after_h, "edit_ids": edit_ids,
            "changes": changes, "changed_edge_ids": changed, "impact_snapshot_hash": sha(snapshot)}
    return {**body, "impact_snapshot": snapshot, "preview_hash": sha(body)}


# ---------------------------------------------------------------- public API

def preview(state: State, edits: list[dict[str, Any]], *, impact: ImpactFn | None = None) -> dict[str, Any]:
    changes, declared = _plan(state, edits)
    return _seal("COMMIT", state, changes, declared, [edit_id(e) for e in edits], impact)


def applied(state: State, sealed: dict[str, Any]) -> State:
    """The state a sealed COMMIT preview leads to (for chaining previews; ``commit`` re-checks it)."""
    if sealed.get("kind") != "COMMIT":
        raise StateError("BAD_OP", "applied() is for COMMIT previews")
    return _apply(state, sealed["changes"])


def _stale(state: State, sealed: dict[str, Any]) -> str:
    """STALE_PREVIEW wording: the sealed preview names the state it was made on, so the two cases are told apart."""
    before = sealed.get("state_hash_before")
    if not isinstance(before, str) or not before:
        return "the sealed preview names no state hash (not a preview of this KG); request a new preview"
    return (f"the KG changed after the preview (sealed on state {before[:12]}, the KG is now "
            f"{state.state_hash()[:12]}); request a new preview")


def commit(state: State, sealed: dict[str, Any], edits: list[dict[str, Any]], *, actor: str, at: str,
           impact: ImpactFn | None = None) -> tuple[State, dict[str, Any]]:
    """Apply ``edits`` if they are exactly what ``sealed`` previewed on this ``state``."""
    if state.state_hash() != sealed.get("state_hash_before"):
        raise StateError("STALE_PREVIEW", _stale(state, sealed))
    fresh = preview(state, edits, impact=impact)
    if not _sealed_ok(sealed, fresh):
        raise StateError("TAMPERED_PREVIEW", "edits or sealed content differ from the preview")
    return _finish(state, fresh, actor=actor, at=at)


_BODY = ("kind", "state_hash_before", "state_hash_after", "edit_ids", "changes", "changed_edge_ids", "impact_snapshot_hash")


def _sealed_ok(sealed: dict[str, Any], fresh: dict[str, Any]) -> bool:
    """The sealed preview is self-consistent and equals a fresh preview of the same edits."""
    return (sealed.get("preview_hash") == fresh["preview_hash"]
            and sha({k: sealed.get(k) for k in _BODY}) == sealed.get("preview_hash")
            and sha(sealed.get("impact_snapshot")) == sealed.get("impact_snapshot_hash"))


def _finish(state: State, sealed: dict[str, Any], *, actor: str, at: str, revert_of: str | None = None) -> tuple[State, dict[str, Any]]:
    after = _apply(state, sealed["changes"], revert_of=revert_of)
    if after.state_hash() != sealed["state_hash_after"]:
        raise StateError("COMMIT_MISMATCH", "applied state differs from the preview")
    return after, _audit_row(sealed, actor=actor, at=at, revert_of=revert_of)


def _audit_row(sealed: dict[str, Any], *, actor: str, at: str, revert_of: str | None = None) -> dict[str, Any]:
    audit = {"schema_version": "loop-audit/v1", "event_id": sha(["event", sealed["preview_hash"], at]),
             "op": sealed["kind"], "edit_ids": sealed["edit_ids"], "preview_hash": sealed["preview_hash"],
             "state_hash_before": sealed["state_hash_before"], "state_hash_after": sealed["state_hash_after"],
             "impact_snapshot_hash": sealed["impact_snapshot_hash"], "actor": actor, "at": at,
             "changes": sealed["changes"], "changed_edge_ids": sealed["changed_edge_ids"]}
    if revert_of:
        audit["revert_of"] = revert_of
    return audit


def _edit_of_change(ch: dict[str, Any]) -> dict[str, Any] | None:
    """The single-op edit that produces this change row, for audit rows without ``edit_changes``."""
    b, a = ch.get("before"), ch.get("after")
    if ch["table"] == "edge" and a is not None:
        if b is None or (b.get("status") == PROBATION and a.get("status") == MAIN):
            return {"op": "ADD", "edge": {k: v for k, v in a.items() if k != "status"}}
        if a.get("status") == DEPRECATED and b is not None:
            return {"op": "DEPRECATE", "target": ch["key"]}
        if b is not None and b.get("status") == DEPRECATED and a.get("status") == MAIN:
            return {"op": "RESTORE", "target": ch["key"]}
    if ch["table"] == "assign" and ch.get("cause") == "RELINK":
        return {"op": "RELINK", "mention_id": ch["key"], "node_id": a}
    return None


def edit_change_map(event: dict[str, Any]) -> dict[str, list[int]]:
    """Edit id -> indices of its rows in ``event['changes']``, rebuilt for edits whose change rows identify them
    (ADD / DEPRECATE / RESTORE / RELINK). Edits that cannot be rebuilt (REPLACE, SPLIT_ENTITY) are absent and can
    only be reverted with their whole event."""
    ids = set(event["edit_ids"])
    out: dict[str, list[int]] = {}
    for i, ch in enumerate(event["changes"]):
        ed = _edit_of_change(ch)
        if ed is not None and (eid := edit_id(ed)) in ids:
            out.setdefault(eid, []).append(i)
    return out


def edits_touching(event: dict[str, Any], edge_id: str) -> list[str]:
    """Edit ids of ``event`` whose change rows include the edge ``edge_id`` (empty when none is known)."""
    return sorted(k for k, idx in edit_change_map(event).items()
                  if any(event["changes"][i]["table"] == "edge" and event["changes"][i]["key"] == edge_id for i in idx))


def _event_changes(event: dict[str, Any], wanted: set[str]) -> list[dict[str, Any]]:
    """The change rows of the wanted edits of one event (all rows when every edit is wanted)."""
    mine = wanted & set(event["edit_ids"])
    if mine == set(event["edit_ids"]):
        return event["changes"]
    emap = edit_change_map(event)
    missing = sorted(mine - set(emap))
    if missing:
        raise StateError("PARTIAL_EVENT", f"edit {missing[0][:12]} of event {event['event_id'][:12]} cannot be "
                                          "separated from its event; revert the whole event")
    idx = sorted({i for k in mine for i in emap[k]})
    keys = {(event["changes"][i]["table"], event["changes"][i]["key"]) for i in idx}
    other = set(range(len(event["changes"]))) - set(idx)
    if any((event["changes"][i]["table"], event["changes"][i]["key"]) in keys for i in other):
        raise StateError("PARTIAL_EVENT", f"edits of event {event['event_id'][:12]} share rows; revert them together")
    return [event["changes"][i] for i in idx]


def _inverse(state: State, audit_log: list[dict[str, Any]], edit_ids: list[str]) -> tuple[list[dict[str, Any]], set[str]]:
    """Inverse changes of the committed edits ``edit_ids`` (single or batch), newest first."""
    wanted = set(edit_ids)
    events = [a for a in audit_log if a["op"] == "COMMIT" and wanted & set(a["edit_ids"])]
    found = {i for a in events for i in a["edit_ids"]} & wanted
    if found != wanted:
        raise StateError("EDIT_NOT_COMMITTED", f"{sorted(wanted - found)[:3]}")
    reverted = {i for a in audit_log if a["op"] == "REVERT" for i in a["edit_ids"]}
    if wanted & reverted:
        raise StateError("ALREADY_REVERTED", f"{sorted(wanted & reverted)[:3]}")
    picked = {a["event_id"]: _event_changes(a, wanted) for a in events}  # PARTIAL_EVENT when not separable
    inv: list[dict[str, Any]] = []
    declared: set[str] = set()
    work = state.copy()  # undo newest first, each step checked against the state it undoes
    for a in reversed(events):
        for ch in reversed(picked[a["event_id"]]):
            if ch["table"] == "edge":
                if _row(work.edges.get(ch["key"])) != ch["after"]:
                    raise StateError("REVERT_CONFLICT", f"edge {ch['key']} changed after the commit")
                declared.add(ch["key"])
            elif ch["table"] == "assign":
                if work.current_assignments().get(ch["key"]) != ch["after"]:
                    raise StateError("REVERT_CONFLICT", f"mention {ch['key']} moved after the commit")
            elif ch["table"] == "node":
                if work.nodes.get(ch["key"]) != ch["after"]:
                    raise StateError("REVERT_CONFLICT", f"node {ch['key']} changed after the commit")
            step = {**ch, "before": ch["after"], "after": ch["before"]}
            inv.append(step)
            work = _apply(work, [step])
    moved = {ch["key"] for ch in inv if ch["table"] == "assign"}
    for i, e in state.edges.items():
        if e["kind"] == "EXTRACTED":
            ends = {mention_id(e["passage_id"], e["s_mention"])}
            if e.get("o_mention") is not None:
                ends.add(mention_id(e["passage_id"], e["o_mention"]))
            if ends & moved:
                declared.add(i)
    return inv, declared


def preview_revert(state: State, audit_log: list[dict[str, Any]], edit_ids: list[str], *,
                   impact: ImpactFn | None = None) -> dict[str, Any]:
    inv, declared = _inverse(state, audit_log, edit_ids)
    return _seal("REVERT", state, inv, declared, sorted(edit_ids), impact, revert_of=sha(sorted(edit_ids)))


def commit_revert(state: State, sealed: dict[str, Any], audit_log: list[dict[str, Any]], edit_ids: list[str], *,
                  actor: str, at: str, impact: ImpactFn | None = None) -> tuple[State, dict[str, Any]]:
    if state.state_hash() != sealed.get("state_hash_before"):
        raise StateError("STALE_PREVIEW", _stale(state, sealed))
    fresh = preview_revert(state, audit_log, edit_ids, impact=impact)
    if not _sealed_ok(sealed, fresh):
        raise StateError("TAMPERED_PREVIEW", "revert differs from the preview")
    return _finish(state, fresh, actor=actor, at=at, revert_of=sha(sorted(edit_ids)))


# ---------------------------------------------------------------- batch chain

_RANK = {DEPRECATED: 0, PROBATION: 1, MAIN: 2}


class Chain:
    """A batch of single-edit transactions previewed (and committed) one after another on one state.

    ``Chain(state, impact=impact.snapshot)`` then ``sealed = chain.preview(edits)`` per transaction returns exactly
    what ``preview(work, edits, impact=impact.snapshot)`` returns on the state ``work`` reached by applying the
    earlier sealed previews with ``applied`` (same changes, state hashes, impact snapshot, preview hash). The
    difference is cost: that loop re-hashed every edge, deep-copied the state and rebuilt the fact graph per edit
    (about 1 s per edit on a 16k-edge KG); the chain keeps per-edge hashes, fact statuses, the MAIN fact graph and
    the evidence index, and updates only the rows an edit changes.

    Fast path: edits whose changes are edge rows only, none removed (ADD, DEPRECATE, RESTORE, REPLACE: the gate's
    edge commits and DELETE/REPLACE proposals). Anything else (RELINK, SPLIT_ENTITY: mentions or nodes move, so
    endpoints and hashes of other edges change) runs through ``preview``/``applied`` (or ``commit``) on the chain's
    state and the caches are rebuilt, so those edits use the same code as single transactions.

    ``commit(sealed, edits, actor=, at=)`` replays a sealed preview: refused if the chain's state hash is not the
    one it was sealed on (``STALE_PREVIEW``), if the sealed document is not self-consistent or the edits do not
    produce its changes on this state (``TAMPERED_PREVIEW``); then the changes are applied and the state hash after
    is checked (``COMMIT_MISMATCH``). It returns the audit row ``commit`` writes. The impact snapshot is not
    recomputed on commit: it is a function of the state (bound by the state hash) and the changes (re-derived).
    """

    def __init__(self, state: State, *, impact: ImpactFn | None = None):
        from . import impact as IM

        self._IM = IM
        if impact is not None and impact is not IM.snapshot:
            raise ValueError("Chain supports impact=None or impact.snapshot (FR-012 defaults)")
        self.impact = impact
        self._mid: dict[tuple[str, str], str] = {}
        self._load(_shallow(state))

    # ---------- caches
    def _load(self, st: State) -> None:
        from collections import defaultdict

        self.st = st
        self.assign = st.current_assignments()
        self.ehash: dict[str, str] = {}
        self.key: dict[str, tuple | None] = {}
        self.by_key: dict[tuple, set[str]] = defaultdict(set)
        self.ev: dict[str, set[str]] = defaultdict(set)
        for i, e in st.edges.items():
            self._index(i, e)
        self.kstat = {k: self._best(k) for k in self.by_key}
        self.graph = self._IM.FactGraph(())
        self.pairs: dict[tuple[str, str], int] = {}
        for k, s in self.kstat.items():
            if s == MAIN:
                self._pair(k, +1)
        self._a_json = _canon(sorted(self.assign.items()))
        self._n_json = _canon({k: st.nodes[k] for k in sorted(st.nodes)})
        self.ids = sorted(st.edges)
        self.seg = {i: _canon(i) + ":" + _canon(self.ehash[i]) for i in self.ids}
        self.hash = self._state_hash()

    def _m(self, passage_id: str, mention: str) -> str:
        k = (passage_id, mention)
        v = self._mid.get(k)
        if v is None:
            v = self._mid[k] = mention_id(passage_id, mention)
        return v

    def _ends(self, e: dict[str, Any]) -> tuple[str | None, str | None]:
        """``State.endpoints`` with cached mention ids and assignments."""
        if e["kind"] == "INFERRED":
            return e["s_node"], e["o_node"]
        s = self.assign.get(self._m(e["passage_id"], e["s_mention"]))
        o = None if e.get("o_literal") is not None else self.assign.get(self._m(e["passage_id"], e["o_mention"]))
        return s, o

    def _index(self, i: str, e: dict[str, Any]) -> None:
        s, o = self._ends(e)
        self.ehash[i] = sha({"edge": _row(e), "endpoints": [s, o]})  # State.edge_hash
        if s is None or e.get("pid") is None:  # State.fact_key
            key = None
        elif e.get("o_literal") is not None:
            key = (s, e["pid"], "literal:" + str(e["o_literal"]))
        else:
            key = None if o is None else (s, e["pid"], o)
        self.key[i] = key
        if key is not None:
            self.by_key[key].add(i)
        if e["kind"] == "INFERRED":
            for x in e.get("evidence_edge_ids", ()):
                self.ev[x].add(i)

    def _unindex(self, i: str) -> None:
        e = self.st.edges[i]
        k = self.key.pop(i)
        if k is not None:
            self.by_key[k].discard(i)
        if e["kind"] == "INFERRED":
            for x in e.get("evidence_edge_ids", ()):
                self.ev[x].discard(i)

    def _best(self, key: tuple) -> str | None:
        """``State.fact_status`` of one fact key (latest seq, then MAIN > PROBATION > DEPRECATED, then edge id)."""
        best = None
        for i in self.by_key.get(key, ()):
            e = self.st.edges[i]
            cand = (e.get("seq", 0), _RANK[e["status"]], i, e["status"])
            if best is None or cand[:3] > best[:3]:
                best = cand
        return None if best is None else best[3]

    def _pair(self, key: tuple, d: int) -> None:
        """Keep ``FactGraph(main facts)`` as counted (s, o) steps; a step exists while one fact in the set uses it."""
        s, _pid, o = key
        if not (isinstance(o, str) and not o.startswith("literal:") and s != o):
            return
        n = self.pairs.get((s, o), 0) + d
        if n:
            self.pairs[(s, o)] = n
        else:
            self.pairs.pop((s, o), None)
        if d > 0 and n == 1:
            self.graph.out[s].add(o)
            self.graph.inn[o].add(s)
        elif n == 0:
            self.graph.out[s].discard(o)
            self.graph.inn[o].discard(s)

    def _state_hash(self) -> str:
        import hashlib

        text = ('{"assignments":' + self._a_json + ',"edges":{' + ",".join(self.seg[i] for i in self.ids)
                + '},"nodes":' + self._n_json + "}")
        return hashlib.sha256(text.encode("utf-8")).hexdigest()  # == State.state_hash() (tested)

    @staticmethod
    def _fast(changes: list[dict[str, Any]]) -> bool:
        return all(ch["table"] == "edge" and ch["after"] is not None for ch in changes)

    def _advance(self, changes: list[dict[str, Any]], *, want_impact: bool) -> tuple[list[str], dict[str, Any] | None]:
        """Apply edge-only changes as ``_apply`` does and update the caches; return (changed ids, impact snapshot)."""
        import bisect

        hb: dict[str, str | None] = {}
        keys: set[tuple] = set()
        for ch in changes:
            i = ch["key"]
            hb.setdefault(i, self.ehash.get(i))
            if i in self.st.edges:
                if self.key.get(i) is not None:
                    keys.add(self.key[i])
                self._unindex(i)
            else:
                bisect.insort(self.ids, i)
            self.st.seq += 1
            self.st.edges[i] = row = {**ch["after"], "seq": self.st.seq}
            self._index(i, row)
            if self.key[i] is not None:
                keys.add(self.key[i])
            self.seg[i] = _canon(i) + ":" + _canon(self.ehash[i])
        changed = sorted(i for i in hb if hb[i] != self.ehash[i])  # _check_non_targets (no mention moved)
        before = {k: self.kstat.get(k) for k in keys}
        after = {k: self._best(k) for k in keys}
        added = [k for k in keys if after[k] == MAIN and before[k] != MAIN]
        removed = [k for k in keys if before[k] == MAIN and after[k] != MAIN]
        for k in keys:
            if after[k] is None:
                self.kstat.pop(k, None)
            else:
                self.kstat[k] = after[k]
        for k in added:  # the snapshot graph is MAIN facts before | after (impact.snapshot)
            self._pair(k, +1)
        snap = None
        if want_impact:
            if self.impact is None:
                snap = _NO_IMPACT
            else:
                IM = self._IM
                rows = [IM.impact_row(i, sorted(self.ev.get(i, ())), self.key[i], self.graph) for i in changed]
                snap = IM.snapshot_doc(rows)
        for k in removed:
            self._pair(k, -1)
        self.hash = self._state_hash()
        return changed, snap

    # ---------- public
    def preview(self, edits: list[dict[str, Any]]) -> dict[str, Any]:
        """``preview(work, edits, impact)`` on the chain's state, then advance the chain as ``applied`` does."""
        changes, _declared = _plan(self.st, edits)
        if not self._fast(changes):
            sealed = preview(self.st, edits, impact=self.impact)
            self._load(applied(self.st, sealed))
            return sealed
        before = self.hash
        changed, snap = self._advance(changes, want_impact=True)
        return _sealed("COMMIT", before, self.hash, [edit_id(e) for e in edits], changes, changed, snap)

    def commit(self, sealed: dict[str, Any], edits: list[dict[str, Any]], *, actor: str, at: str) -> dict[str, Any]:
        if self.hash != sealed.get("state_hash_before"):
            before = sealed.get("state_hash_before")
            raise StateError("STALE_PREVIEW", f"the KG changed after the preview (sealed on state {str(before)[:12]}, "
                                              f"the KG is now {self.hash[:12]}); request a new preview")
        if not (sealed.get("kind") == "COMMIT" and sha({k: sealed.get(k) for k in _BODY}) == sealed.get("preview_hash")
                and sha(sealed.get("impact_snapshot")) == sealed.get("impact_snapshot_hash")
                and sealed.get("edit_ids") == [edit_id(e) for e in edits]):
            raise StateError("TAMPERED_PREVIEW", "edits or sealed content differ from the preview")
        changes, _declared = _plan(self.st, edits)
        if changes != sealed["changes"]:
            raise StateError("TAMPERED_PREVIEW", "edits or sealed content differ from the preview")
        if not self._fast(changes):
            after, row = commit(self.st, sealed, edits, actor=actor, at=at, impact=self.impact)
            self._load(after)
            return row
        changed, _ = self._advance(changes, want_impact=False)
        if self.hash != sealed["state_hash_after"] or changed != sealed["changed_edge_ids"]:
            raise StateError("COMMIT_MISMATCH", "applied state differs from the preview")
        return _audit_row(sealed, actor=actor, at=at)

    def state(self) -> State:
        """The chain's state as an independent ``State`` (deep copy)."""
        return self.st.copy()
