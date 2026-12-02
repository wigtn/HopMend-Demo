"""FR-012 ``impact_loop``: what an edit touches inside the loop KG. No gold, no seeds.

impact_loop(e) = (inferred edges that use e as evidence) + (directed simple
k-hop paths, k <= 4, in the loop fact graph that pass through e's fact).

The fact graph is the set of MAIN fact keys (s_node, pid, o_node) with node
objects; literals are not path steps. Path enumeration stops at ``path_cap``
per edge (pre-registered, FR-016 item 3) and reports that it stopped; a capped
count is a lower bound, never a silent truncation.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from .state import INFERRED, State

DEFAULT_PATH_CAP = 10_000


class FactGraph:
    def __init__(self, facts: Iterable[tuple]):
        self.out: dict[str, set[str]] = defaultdict(set)
        self.inn: dict[str, set[str]] = defaultdict(set)
        for s, _pid, o in facts:
            if isinstance(o, str) and not o.startswith("literal:") and s != o:
                self.out[s].add(o)
                self.inn[o].add(s)

    def _walks(self, start: str, step: dict[str, set[str]], depth: int, avoid: set[str]) -> list[list[str]]:
        """Simple node sequences from ``start`` (excluded) of length 0..depth along ``step``."""
        res: list[list[str]] = [[]]

        def rec(node: str, seen: set[str], path: list[str]) -> None:
            if len(path) == depth:
                return
            for nxt in sorted(step.get(node, ())):
                if nxt in seen:
                    continue
                path.append(nxt)
                res.append(list(path))
                seen.add(nxt)
                rec(nxt, seen, path)
                seen.discard(nxt)
                path.pop()

        rec(start, set(avoid) | {start}, [])
        return res

    def paths_through(self, u: str, v: str, *, k: int = 4, cap: int = DEFAULT_PATH_CAP) -> tuple[int, bool]:
        """Number of directed simple paths of 1..k hops that use the step u -> v."""
        if u == v:
            return 0, False
        left = self._walks(u, self.inn, k - 1, {v})   # nodes before u (reversed)
        right = self._walks(v, self.out, k - 1, {u})  # nodes after v
        n = 0
        for a in left:
            sa = set(a)
            for b in right:
                if len(a) + len(b) + 1 > k or sa & set(b):
                    continue
                n += 1
                if n >= cap:
                    return n, True
        return n, False


def edge_impact(state: State, edge_id: str, *, graph: FactGraph | None = None, k: int = 4,
                cap: int = DEFAULT_PATH_CAP) -> dict[str, Any]:
    e = state.edges[edge_id]
    inferred = sorted(i for i, x in state.edges.items()
                      if x["kind"] == INFERRED and edge_id in x.get("evidence_edge_ids", ()))
    key = state.fact_key(e)
    if graph is None:
        graph = FactGraph(state.main_facts())
    return impact_row(edge_id, inferred, key, graph, k=k, cap=cap)


def impact_row(edge_id: str, inferred: list[str], key: tuple | None, graph: FactGraph, *, k: int = 4,
               cap: int = DEFAULT_PATH_CAP) -> dict[str, Any]:
    """One ``edge_impact`` row from its parts (sorted inferred ids, fact key, fact graph); shared with the
    incremental batch previewer (``transaction.Chain``) so both build the same row."""
    if key is None or str(key[2]).startswith("literal:"):
        paths, capped = 0, False
    else:
        paths, capped = graph.paths_through(key[0], key[2], k=k, cap=cap)
    return {"edge_id": edge_id, "inferred_edges": inferred, "paths": paths, "paths_capped": capped,
            "impact_loop": len(inferred) + paths}


def snapshot(before: State, after: State, changed_edge_ids: list[str], *, k: int = 4,
             cap: int = DEFAULT_PATH_CAP) -> dict[str, Any]:
    """Preview impact snapshot (FR-011): impact of each changed edge over the MAIN facts
    of the state before and after the edit (so both a removed and an added fact count)."""
    graph = FactGraph(before.main_facts() | after.main_facts())
    rows = []
    for i in changed_edge_ids:
        st = after if i in after.edges else before
        rows.append(edge_impact(st, i, graph=graph, k=k, cap=cap))
    return snapshot_doc(rows, k=k, cap=cap)


def snapshot_doc(rows: list[dict[str, Any]], *, k: int = 4, cap: int = DEFAULT_PATH_CAP) -> dict[str, Any]:
    return {"k": k, "path_cap": cap, "edges": rows,
            "inferred_edges": sorted({x for r in rows for x in r["inferred_edges"]}),
            "paths": sum(r["paths"] for r in rows), "any_capped": any(r["paths_capped"] for r in rows)}
