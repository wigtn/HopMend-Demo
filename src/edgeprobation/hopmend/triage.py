"""Triage (priority) scores for the no-answer candidates. Exploratory, dev only, $0. Rule version: triage_v1.

The candidate lists are large (a past graph: 326,971 DET-REL rows). A triage score puts the candidates most worth a person's look first. It reads
only the graph and the passage text: no question, no answer, no gold. The weights below are fixed by rule, written down before any recall was
measured, and were not tuned on gold (tuning count: 0; see docs/results-det-triage-dev-20261122.md). Changing a number here is a new rule version
and has to be recorded as a tuning.

DET-REL candidate (pair x, y named together in passage p; rule SENTENCE or ANCHOR as in detect.k5_candidates):
    score = base + shared_bonus + isolated_bonus - hub_penalty - distance_penalty
    base              SENTENCE 4.0   (same-sentence co-mention is direct textual evidence)
                      ANCHOR   1.0   (title-entity containment only: the passage never says the two together in one sentence)
    shared_bonus      min(n_shared - 1, 3) * 1.0, n_shared = number of passages that hold both nodes (a pair seen together again and again
                      without an edge between them)
    isolated_bonus    2.0 if either node has degree 0 (it has no edge at all, so the missing relation would be its only link)
    hub_penalty       0.5 * log2(1 + deg x) + 0.5 * log2(1 + deg y)   (hubs co-occur with everything)
    distance_penalty  0.5 * log2(1 + gap / 50), gap = characters between the nearest mentions of the two nodes inside the passage text
Ties break by (passage, x, y), so the order never depends on hash seeds.

D1-BURIED link (host node m whose name holds the name of node c as whole words):
    score = 2.0 * min(inner_words - 1, 2) + 4.0 * (len(inner) / len(host name)) - 0.5 * log2(1 + passages(c)) - 0.5 * log2(1 + deg(c))
    A longer inner name, an inner name that is most of the host name, and a constituent node that is not a hub score higher.
    Ties break by (host id, constituent id, inner).

Per-passage top-k: for each passage, keep the k best candidates of that passage. A D1 link belongs to every passage of its host node; it is kept
when it is in the top k of at least one of them.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from .audit import fold

RULE_VERSION = "triage_v1"
DEFAULT_TOP_K = 3
SENT_WEIGHT = {"SENTENCE": 4.0, "ANCHOR": 1.0}
MAX_OCC = 5   # mentions kept per node when measuring the distance


def _occurrences(text_cf: str, forms) -> list[tuple[int, int]]:
    out = []
    for f in sorted(x.casefold() for x in forms):          # fixed order: the 50-mention cap below must not depend on set order
        if len(f) < 2:
            continue
        start = 0
        while len(out) < 50:
            i = text_cf.find(f, start)
            if i < 0:
                break
            out.append((i, i + len(f)))
            start = i + 1
    out.sort()
    return out[:MAX_OCC]


def _gap(a: list[tuple[int, int]], b: list[tuple[int, int]]):
    best = None
    for s1, e1 in a:
        for s2, e2 in b:
            gap = max(0, s2 - e1, s1 - e2)
            if best is None or gap < best:
                best = gap
    return best


def score_k5(g, passage_text: dict[str, str], cands: list[dict]) -> list[float]:
    """One score per DET-REL candidate (detect.k5_candidates rows), in the order given."""
    deg = {}

    def d(n):
        if n not in deg:
            deg[n] = len(g.neighbors(n))
        return deg[n]
    by_p = defaultdict(list)
    for i, c in enumerate(cands):
        by_p[c["passage"]].append(i)
    scores = [0.0] * len(cands)
    for p, idxs in by_p.items():
        text_cf = (passage_text.get(p) or "").casefold()
        forms = g.passage_forms.get(p, {})
        occ = {}

        def o(n):
            if n not in occ:
                occ[n] = _occurrences(text_cf, forms.get(n) or {g.nodes[n].name})
            return occ[n]
        for i in idxs:
            c = cands[i]
            x, y = c["x"], c["y"]
            n_shared = max(1, len(g.nodes[x].passages & g.nodes[y].passages))
            gap = _gap(o(x), o(y))
            s = SENT_WEIGHT.get(c["rule"], 0.0)
            s += float(min(n_shared - 1, 3))
            s += 2.0 if min(d(x), d(y)) == 0 else 0.0
            s -= 0.5 * math.log2(1 + d(x)) + 0.5 * math.log2(1 + d(y))
            s -= 0.5 * math.log2(1 + (gap if gap is not None else 400) / 50.0)
            scores[i] = s
    return scores


def score_d1(g, links: list[tuple]) -> list[float]:
    """One score per D1 link (host, constituent, inner[, words])."""
    out = []
    for link in links:
        m, c, sub = link[0], link[1], link[2]
        host = re.sub(r"^(the|a|an) ", "", fold(g.nodes[m].name))
        words = len(sub.split())
        s = 2.0 * min(words - 1, 2) + 4.0 * (len(sub) / max(1, len(host)))
        s -= 0.5 * math.log2(1 + len(g.nodes[c].passages)) + 0.5 * math.log2(1 + len(g.neighbors(c)))
        out.append(s)
    return out


def rank_order(keys: list[tuple], scores: list[float]) -> list[int]:
    """Indices best score first; ties by the key tuple."""
    return sorted(range(len(keys)), key=lambda i: (-scores[i], keys[i]))


def per_passage_top_k(passages: list[str], scores: list[float], keys: list[tuple], k: int) -> list[int]:
    """Indices kept when each passage keeps its k best rows (one passage per row)."""
    by_p = defaultdict(list)
    for i, p in enumerate(passages):
        by_p[p].append(i)
    keep = []
    for p in sorted(by_p):
        idx = sorted(by_p[p], key=lambda i: (-scores[i], keys[i]))
        keep.extend(idx[:k])
    return keep


def d1_top_k(g, links: list[tuple], scores: list[float], k: int) -> list[int]:
    """Indices of D1 links kept when each passage keeps the k best links whose host node is in it."""
    by_p = defaultdict(list)
    for i, link in enumerate(links):
        for p in g.nodes[link[0]].passages:
            by_p[p].append(i)
    keep = set()
    for p in sorted(by_p):
        idx = sorted(by_p[p], key=lambda i: (-scores[i], links[i][0], links[i][1], links[i][2]))
        keep.update(idx[:k])
    return sorted(keep)
