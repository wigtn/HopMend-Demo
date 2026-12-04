"""FR-01 graph loaders (PRD r5 ``docs/prd/graph-repair-by-navigation.md`` §3).

Three sources become one in-memory representation of nodes, edges, mentions and passages:

* ``load_hippo``: judgment A, the team's normalized HippoRAG 2 OpenIE file (``run-hippo/h2-*.jsonl``), with the
  original surfaces of the official OpenIE file attached when it is given.
* ``load_lightrag``: judgment B, LightRAG ``graph_chunk_entity_relation.graphml``. Hub nodes whose ``file_path``
  was truncated by LightRAG get their passage list back from ``kv_store_entity_chunks.json``.
* ``load_loop``: development data, the loop state (``edges.jsonl``, ``assignments.jsonl``, ``nodes.jsonl``).

Representation
--------------
* ``Node``: id, display name, surface forms, passages it was extracted from, description, type.
* ``Edge``: stored as extracted, directed ``s -> o``. Readers that ignore direction use ``Graph.neighbors`` and
  ``Graph.edges_between``; ``Graph.out_neighbors`` keeps the direction.
* Passages: ``Graph.passages`` is the passage universe of the source (all passages the source covers, also those
  without any node). ``Graph.passage_nodes`` lists only passages with at least one node.
* Mentions: ``Graph.passage_forms[p][node]`` holds the surfaces of ``node`` in passage ``p`` (original text when the
  source keeps it). ``Graph.passage_extra_mentions[p]`` holds surfaces the extractor named in ``p`` that are not a
  node of ``p`` (HippoRAG NER entities outside every triple).

Measurement rules (CLAUDE.md): malformed input raises ``GraphLoadError`` instead of being skipped, data-level
oddities are counted in ``Graph.meta`` with a warning, nothing is silently counted as zero. Standard library only.
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

HIPPO, LIGHTRAG, LOOP = "hippo", "lightrag", "loop"
HIPPO_PREFIX = "h:"

GRAPHML_NS = "{http://graphml.graphdrawing.org/xmlns}"
LIGHTRAG_SEP = "<SEP>"
LIGHTRAG_TRUNCATION_MARK = "...truncated...(KEEP Old)"
# LightRAG appends one of these tokens when it cuts a file_path list at MAX_FILE_PATHS (lightrag-hku 1.5.7: "KEEP Old" and "FIFO"
# from the merge path, "KEEP n/N" or "FIFO n/N" from the rebuild path). Any other token holding the placeholder is an unknown mark:
# it is dropped with a warning, never kept as a passage id.
LIGHTRAG_TRUNCATION_PLACEHOLDER = "...truncated..."
_TRUNCATION_KNOWN = re.compile(r"^\.\.\.truncated\.\.\.\((?:KEEP Old|FIFO|(?:KEEP|FIFO) \d+/\d+)\)$")
_CHUNK_ID = re.compile(r"^(?P<passage>.+)-chunk-\d+$")
_NON_ALNUM = re.compile(r"[^a-z0-9 ]")


class GraphLoadError(Exception):
    """Input that a loader cannot read faithfully (bad JSON, wrong shape, duplicate passage, broken reference)."""


@dataclass(slots=True)
class Node:
    id: str
    name: str
    forms: list[str] = field(default_factory=list)
    passages: set[str] = field(default_factory=set)
    desc: str | None = None
    type: str | None = None


@dataclass(frozen=True, slots=True)
class Edge:
    s: str
    o: str
    rel: str
    passages: tuple[str, ...]
    eid: str | None = None  # source edge id (loop edge_id); None when the source has none
    desc: str | None = None  # LightRAG edge description
    weight: float | None = None  # LightRAG edge weight
    status: str | None = None  # loop status MAIN | PROBATION | DEPRECATED
    rel_id: str | None = None  # loop Wikidata PID when mapped


class Graph:
    """One graph in the shared representation. Indexes for neighbours are built on first use and cached."""

    def __init__(self, system: str, nodes: dict[str, Node], edges: list[Edge], passages: set[str],
                 passage_nodes: dict[str, set[str]], passage_forms: dict[str, dict[str, set[str]]],
                 passage_extra_mentions: dict[str, set[str]] | None = None, meta: dict[str, Any] | None = None):
        self.system = system
        self.nodes = nodes
        self.edges = edges
        self.passages = passages
        self.passage_nodes = passage_nodes
        self.passage_forms = passage_forms
        self.passage_extra_mentions = passage_extra_mentions if passage_extra_mentions is not None else {}
        self.meta = meta if meta is not None else {}
        self._incident: dict[str, tuple[int, ...]] | None = None
        self._adj: dict[str, frozenset[str]] | None = None
        self._out: dict[str, frozenset[str]] | None = None

    # ---------- indexes ----------
    def _build_index(self) -> None:
        inc: dict[str, list[int]] = defaultdict(list)
        adj: dict[str, set[str]] = defaultdict(set)
        out: dict[str, set[str]] = defaultdict(set)
        for i, e in enumerate(self.edges):
            inc[e.s].append(i)
            if e.o != e.s:
                inc[e.o].append(i)
                adj[e.s].add(e.o)
                adj[e.o].add(e.s)
                out[e.s].add(e.o)
        self._incident = {k: tuple(v) for k, v in inc.items()}
        self._adj = {k: frozenset(v) for k, v in adj.items()}
        self._out = {k: frozenset(v) for k, v in out.items()}

    def neighbors(self, node_id: str) -> frozenset[str]:
        """Undirected neighbours. A self-loop does not make a node its own neighbour."""
        if self._adj is None:
            self._build_index()
        return self._adj.get(node_id, frozenset())

    def out_neighbors(self, node_id: str) -> frozenset[str]:
        """Directed neighbours along extracted edges ``node_id -> o`` (self-loops excluded)."""
        if self._out is None:
            self._build_index()
        return self._out.get(node_id, frozenset())

    def incident(self, node_id: str) -> list[Edge]:
        """Edges touching ``node_id`` in either direction, in edge-list order (a self-loop appears once)."""
        if self._incident is None:
            self._build_index()
        return [self.edges[i] for i in self._incident.get(node_id, ())]

    def edges_between(self, a_ids: str | Iterable[str], b_ids: str | Iterable[str]) -> list[Edge]:
        """Edges with one end in ``a_ids`` and the other in ``b_ids``, direction ignored, each edge once, in
        edge-list order. A node in both sets matches its own self-loop."""
        a, b = _as_set(a_ids), _as_set(b_ids)
        if len(b) < len(a):
            a, b = b, a
        if self._incident is None:
            self._build_index()
        hit: set[int] = set()
        for x in a:
            for i in self._incident.get(x, ()):
                e = self.edges[i]
                if (e.o if e.s == x else e.s) in b:
                    hit.add(i)
        return [self.edges[i] for i in sorted(hit)]

    # ---------- summaries ----------
    def counts(self) -> dict[str, int]:
        if self._adj is None:
            self._build_index()
        return {
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "passages": len(self.passages),
            "passages_with_nodes": len(self.passage_nodes),
            "node_passage_pairs": sum(len(v) for v in self.passage_nodes.values()),
            "edge_passage_rows": sum(len(e.passages) for e in self.edges),
            "undirected_node_pairs": sum(len(v) for v in self._adj.values()) // 2,
            "self_loops": sum(1 for e in self.edges if e.s == e.o),
            "passages_with_extra_mentions": len(self.passage_extra_mentions),
            "extra_mentions": sum(len(v) for v in self.passage_extra_mentions.values()),
        }

    def validate(self) -> list[str]:
        """Internal consistency problems; an empty list means none. Each item is ``"<problem>: <count> e.g. ..."``."""
        problems: dict[str, list[str]] = defaultdict(list)
        for e in self.edges:
            for end in (e.s, e.o):
                if end not in self.nodes:
                    problems["edge endpoint not a node"].append(end)
            for p in e.passages:
                if p not in self.passages:
                    problems["edge passage outside the passage universe"].append(p)
        node_pass: dict[str, set[str]] = defaultdict(set)
        for p, ns in self.passage_nodes.items():
            if p not in self.passages:
                problems["passage_nodes key outside the passage universe"].append(p)
            if not ns:
                problems["passage_nodes entry is empty"].append(p)
            forms = self.passage_forms.get(p, {})
            for n in ns:
                node_pass[n].add(p)
                if n not in self.nodes:
                    problems["passage node not a node"].append(n)
                if not forms.get(n):
                    problems["passage node without a form"].append(f"{p}/{n}")
            for n in forms:
                if n not in ns:
                    problems["form for a node that is not a node of the passage"].append(f"{p}/{n}")
        for p in self.passage_forms:
            if p not in self.passage_nodes:
                problems["passage_forms key without passage_nodes"].append(p)
        for nid, n in self.nodes.items():
            if n.id != nid:
                problems["node id differs from its key"].append(nid)
            if n.passages != node_pass.get(nid, set()):
                problems["node.passages differs from passage_nodes"].append(nid)
        return [f"{k}: {len(v)} e.g. {sorted(set(v))[:3]}" for k, v in sorted(problems.items())]


def _as_set(ids: str | Iterable[str]) -> set[str]:
    return {ids} if isinstance(ids, str) else set(ids)


# ---------- helpers ----------
def repo_relative(path: str | Path) -> str:
    """Repo-relative POSIX path for meta: relative to the nearest parent with ``pyproject.toml``; otherwise the part
    from the last ``data`` component; otherwise the file name. Never an absolute path."""
    p = Path(path).resolve()
    for parent in p.parents:
        if (parent / "pyproject.toml").is_file():
            return p.relative_to(parent).as_posix()
    parts = p.parts
    if "data" in parts:
        i = len(parts) - 1 - parts[::-1].index("data")
        return Path(*parts[i:]).as_posix()
    return p.name


def _jsonl(path: Path) -> Iterator[tuple[int, Any]]:
    with open(path, encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                yield ln, json.loads(line)
            except json.JSONDecodeError as exc:
                raise GraphLoadError(f"{repo_relative(path)}:{ln}: bad JSON ({exc.msg})") from exc


def _passage_ids(path: str | Path) -> list[str]:
    """Passage ids of a ``passages.jsonl`` (``passage_id`` field); duplicates are an error."""
    path = Path(path)
    ids: list[str] = []
    seen: set[str] = set()
    for ln, r in _jsonl(path):
        p = r.get("passage_id") if isinstance(r, dict) else None
        if not isinstance(p, str) or not p:
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: row without passage_id")
        if p in seen:
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: duplicate passage_id {p}")
        seen.add(p)
        ids.append(p)
    return ids


def _forms_default(passage_nodes: dict[str, set[str]], nodes: dict[str, Node]) -> dict[str, dict[str, set[str]]]:
    return {p: {n: {nodes[n].name} for n in ns} for p, ns in passage_nodes.items()}


def _sample(xs: Iterable[str], k: int = 5) -> list[str]:
    return sorted(set(xs))[:k]


# ---------- HippoRAG (judgment A) ----------
def hippo_normalize(text: Any) -> str:
    """Endpoint normalization that produced the team's ``run-hippo/h2-*.jsonl`` files (measured on h2-base against
    the official OpenIE file, ``docs/evidence/hopmend-fr01-20261103``): lowercase, every character outside
    ``[a-z0-9 ]`` becomes a space, whitespace runs collapse to one space, strip. An empty result becomes the literal
    ``"[]"`` (the team code returned ``str([])`` for it; h2-base has such a node). HippoRAG d5c8329
    ``text_processing`` does the same without collapsing whitespace and without the ``"[]"`` case."""
    words = _NON_ALNUM.sub(" ", str(text).lower()).split()
    return " ".join(words) if words else "[]"


def hippo_normalize_relation(text: Any) -> str:
    """Relation text in h2 files: the official relation with surrounding whitespace stripped, case kept."""
    return str(text).strip()


def load_hippo(path_h2_jsonl: str | Path, official_openie: str | Path | None = None,
               passages_path: str | Path | None = None) -> Graph:
    """Judgment A graph from a team-normalized HippoRAG OpenIE file (``h2-base.jsonl`` or a repaired variant).

    Rows are ``{"passage_id", "entities", "triples": [[s, rel, o], ...]}`` with normalized ``s``/``o``.
    Node id is ``"h:" + s``. An edge is one distinct ``(s, rel, o)`` over the whole file (HippoRAG's fact set);
    ``Edge.passages`` lists every passage that has it. A passage's nodes are its triple endpoints, as in
    HippoRAG's passage-entity edges. ``entities`` that are not endpoints go to ``passage_extra_mentions``.

    ``official_openie``: the official OpenIE file with original surfaces. Its triples and NER entities are mapped
    with ``hippo_normalize`` onto nodes of the same passage and become ``passage_forms`` and ``Node.forms``;
    NER entities that map to no node of the passage go to ``passage_extra_mentions``. Match rates are in
    ``meta["official_openie"]``.

    ``passages_path``: a ``passages.jsonl``; when given, passage ids of both files are checked against it.
    """
    t0 = time.perf_counter()
    path = Path(path_h2_jsonl)
    passages: set[str] = set()
    passage_ends: dict[str, set[str]] = {}
    passage_facts: dict[str, set[tuple[str, str, str]]] = {}
    fact_passages: dict[tuple[str, str, str], list[str]] = {}
    extra: dict[str, set[str]] = defaultdict(set)
    c: Counter = Counter()
    not_normalized: set[str] = set()
    rel_not_stripped: set[str] = set()
    keep_facts = official_openie is not None

    for ln, r in _jsonl(path):
        p = r.get("passage_id") if isinstance(r, dict) else None
        if not isinstance(p, str) or not p:
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: row without passage_id")
        if p in passages:
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: duplicate passage_id {p}")
        passages.add(p)
        triples = r.get("triples")
        if triples is None:
            triples = []
        if not isinstance(triples, list):
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: triples is not a list")
        seen: set[tuple[str, str, str]] = set()
        ends: set[str] = set()
        for t in triples:
            if not (isinstance(t, list) and len(t) == 3 and all(isinstance(x, str) for x in t)):
                raise GraphLoadError(f"{repo_relative(path)}:{ln}: triple is not three strings: {t!r}")
            c["triple_rows"] += 1
            key = (t[0], t[1], t[2])
            if key in seen:
                c["duplicate_rows_within_passage"] += 1
                continue
            seen.add(key)
            if key[0] == key[2]:
                c["self_loops"] += 1
            fact_passages.setdefault(key, []).append(p)
            ends.add(key[0])
            ends.add(key[2])
            for x in (key[0], key[2]):
                if hippo_normalize(x) != x:
                    not_normalized.add(x)
            if hippo_normalize_relation(key[1]) != key[1]:
                rel_not_stripped.add(key[1])
        if ends:
            passage_ends[p] = ends
        if keep_facts:
            passage_facts[p] = seen
        ents = r.get("entities") or []
        if not isinstance(ents, list):
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: entities is not a list")
        for e in ents:
            if not isinstance(e, str):
                raise GraphLoadError(f"{repo_relative(path)}:{ln}: entity is not a string: {e!r}")
            if e not in ends:
                extra[p].add(e)
                c["entities_not_endpoints"] += 1

    nodes: dict[str, Node] = {}
    passage_nodes: dict[str, set[str]] = {}
    for p, ends in passage_ends.items():
        ids = set()
        for x in ends:
            nid = HIPPO_PREFIX + x
            n = nodes.get(nid)
            if n is None:
                n = nodes[nid] = Node(id=nid, name=x, forms=[x])
            n.passages.add(p)
            ids.add(nid)
        passage_nodes[p] = ids
    edges = [Edge(s=HIPPO_PREFIX + s, o=HIPPO_PREFIX + o, rel=rel, passages=tuple(ps))
             for (s, rel, o), ps in fact_passages.items()]
    passage_forms = _forms_default(passage_nodes, nodes)

    warnings: list[str] = []
    if not_normalized:
        warnings.append(f"{len(not_normalized)} endpoint strings are not fixed points of hippo_normalize, "
                        f"e.g. {_sample(not_normalized, 3)}")
    if rel_not_stripped:
        warnings.append(f"{len(rel_not_stripped)} relation strings have surrounding whitespace")
    for k in ("duplicate_rows_within_passage", "self_loops"):
        if c[k]:
            warnings.append(f"{c[k]} {k.replace('_', ' ')} in the h2 file")

    meta: dict[str, Any] = {
        "system": HIPPO,
        "source": {"h2_jsonl": repo_relative(path)},
        "counts": {
            "passages": len(passages),
            "passages_with_triples": len(passage_ends),
            "triple_rows": c["triple_rows"],
            "duplicate_rows_within_passage": c["duplicate_rows_within_passage"],
            "self_loops": c["self_loops"],
            "unique_facts": len(edges),
            "phrase_nodes": len(nodes),
            "entities_not_endpoints": c["entities_not_endpoints"],
            "endpoints_not_normalized": len(not_normalized),
            "relations_not_stripped": len(rel_not_stripped),
        },
        "warnings": warnings,
    }

    if official_openie is not None:
        stats = _attach_hippo_surfaces(Path(official_openie), passages, passage_nodes, passage_facts,
                                       passage_forms, nodes, extra)
        meta["source"]["official_openie"] = repo_relative(official_openie)
        meta["official_openie"] = stats
        if stats["passages_not_in_h2"] or stats["h2_passages_not_in_official"]:
            warnings.append("official OpenIE and h2 passage ids differ")

    if passages_path is not None:
        ids = set(_passage_ids(passages_path))
        meta["source"]["passages"] = repo_relative(passages_path)
        meta["passages_check"] = {
            "passages_jsonl": len(ids),
            "h2_passages_not_in_passages_jsonl": len(passages - ids),
            "passages_jsonl_not_in_h2": len(ids - passages),
            "sample_unknown": _sample(passages - ids),
        }
        if passages - ids or ids - passages:
            warnings.append("h2 passage ids differ from passages.jsonl")

    g = Graph(HIPPO, nodes, edges, passages, passage_nodes, passage_forms, dict(extra), meta)
    meta["load_seconds"] = round(time.perf_counter() - t0, 3)
    return g


def _attach_hippo_surfaces(path: Path, passages: set[str], passage_nodes: dict[str, set[str]],
                           passage_facts: dict[str, set[tuple[str, str, str]]],
                           passage_forms: dict[str, dict[str, set[str]]], nodes: dict[str, Node],
                           extra: dict[str, set[str]]) -> dict[str, Any]:
    c: Counter = Counter()
    seen_docs: set[str] = set()
    found: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    unknown: list[str] = []
    for ln, r in _jsonl(path):
        p = r.get("passage_id") if isinstance(r, dict) else None
        if not isinstance(p, str) or not p:
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: row without passage_id")
        if p in seen_docs:
            raise GraphLoadError(f"{repo_relative(path)}:{ln}: duplicate passage_id {p}")
        seen_docs.add(p)
        c["docs"] += 1
        if p not in passages:
            unknown.append(p)
            continue
        pn = passage_nodes.get(p, set())
        facts = passage_facts.get(p, set())
        for t in r.get("triples") or []:
            if not (isinstance(t, list) and len(t) == 3):
                c["triples_not_three_items"] += 1  # HippoRAG drops these too
                continue
            c["triples"] += 1
            s, rel, o = (str(x) for x in t)
            ns, no = hippo_normalize(s), hippo_normalize(o)
            if ns == no:
                c["triples_self_loop_after_normalization"] += 1
            elif (ns, hippo_normalize_relation(rel), no) in facts:
                c["triples_matching_a_fact_of_the_passage"] += 1
            else:
                c["triples_without_matching_fact"] += 1
            for raw, n in ((s, ns), (o, no)):
                nid = HIPPO_PREFIX + n
                if nid in pn:
                    found[p][nid].add(raw)
                else:
                    c["triple_endpoints_without_node_in_passage"] += 1
        for e in r.get("entities") or []:
            c["ner_entities"] += 1
            nid = HIPPO_PREFIX + hippo_normalize(e)
            if nid in pn:
                found[p][nid].add(str(e))
                c["ner_entities_on_a_node_of_the_passage"] += 1
            else:
                extra[p].add(str(e))
                c["ner_entities_without_node_in_passage"] += 1

    pairs = with_surface = 0
    all_forms: dict[str, set[str]] = defaultdict(set)
    for p, ns in passage_nodes.items():
        for nid in ns:
            pairs += 1
            got = found.get(p, {}).get(nid)
            if got:
                with_surface += 1
                passage_forms[p][nid] = set(got)
            all_forms[nid] |= passage_forms[p][nid]
    for nid, n in nodes.items():
        n.forms = sorted(all_forms.get(nid) or {n.name})
    matched_denominator = c["triples"] - c["triples_self_loop_after_normalization"]
    return {
        "docs": c["docs"],
        "passages_not_in_h2": len(unknown),
        "h2_passages_not_in_official": len(passages - seen_docs),
        "triples": c["triples"],
        "triples_not_three_items": c["triples_not_three_items"],
        "triples_self_loop_after_normalization": c["triples_self_loop_after_normalization"],
        "triples_matching_a_fact_of_the_passage": c["triples_matching_a_fact_of_the_passage"],
        "triples_without_matching_fact": c["triples_without_matching_fact"],
        "triple_match_rate": _rate(c["triples_matching_a_fact_of_the_passage"], matched_denominator),
        "triple_endpoints_without_node_in_passage": c["triple_endpoints_without_node_in_passage"],
        "ner_entities": c["ner_entities"],
        "ner_entities_on_a_node_of_the_passage": c["ner_entities_on_a_node_of_the_passage"],
        "ner_entities_without_node_in_passage": c["ner_entities_without_node_in_passage"],
        "node_passage_pairs": pairs,
        "node_passage_pairs_with_original_surface": with_surface,
        "surface_match_rate": _rate(with_surface, pairs),
        "nodes_with_original_surface": len(all_forms),
        "note": "pairs without an original surface keep the normalized name as their form",
    }


def _rate(num: int, den: int) -> float | str:
    """Ratio rounded to 6 places; ``"undefined"`` when the denominator is 0 (never 0)."""
    return round(num / den, 6) if den else "undefined"


# ---------- LightRAG (judgment B) ----------
def _split_sep(value: str | None, unknown_marks: list[str] | None = None) -> tuple[list[str], bool]:
    """``<SEP>``-separated tokens without empty ones, and whether a LightRAG truncation mark was present.

    A token holding the truncation placeholder is a mark, never a passage id: the known forms (``KEEP Old``, ``FIFO``,
    ``KEEP n/N``, ``FIFO n/N``) are dropped silently, any other form is dropped and appended to ``unknown_marks``."""
    toks: list[str] = []
    truncated = False
    for tok in (value or "").split(LIGHTRAG_SEP):
        if LIGHTRAG_TRUNCATION_PLACEHOLDER in tok:
            truncated = True
            if not _TRUNCATION_KNOWN.match(tok.strip()) and unknown_marks is not None:
                unknown_marks.append(tok)
            continue
        if tok:
            toks.append(tok)
    return toks, truncated


def _graphml_attrs(el: ET.Element, keys: dict[str, str], where: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for d in el.findall(GRAPHML_NS + "data"):
        k = keys.get(d.get("key") or "")
        if k is None:
            raise GraphLoadError(f"{where}: data with undeclared key {d.get('key')!r}")
        out[k] = d.text or ""
    return out


def load_lightrag(dir: str | Path, passages_path: str | Path | None = None) -> Graph:  # noqa: A002 - name from FR-01
    """Judgment B graph from a LightRAG working directory.

    Reads ``graph_chunk_entity_relation.graphml`` with ``iterparse``. Node id is the graphml node id (equal to
    ``entity_id``; a mismatch is counted). Node passages come from ``file_path`` (``<SEP>``-separated passage ids).
    Nodes whose ``file_path`` carries a LightRAG truncation mark (any form; an unknown form is warned about) get the full list from
    ``kv_store_entity_chunks.json`` (chunk id ``<passage_id>-chunk-NNN``); only graphml nodes are looked up, so
    entities that exist only in the store (written after the graphml) are ignored and listed in meta. A store
    entry updated after the newest graphml ``created_at`` is flagged, because it may hold chunks the graphml
    never saw. Edge passages come from the edge ``file_path``. LightRAG keeps no per-passage surface, so a
    node's form is its name. ``rel`` is the edge ``keywords``; ``desc`` and ``weight`` are kept.

    ``passages_path``: a ``passages.jsonl``; when given it is the passage universe and unknown ids are counted.
    ``kv_store_doc_status.json``, when present, gives per-passage processing status counts in meta.
    """
    t0 = time.perf_counter()
    d = Path(dir)
    gpath = d / "graph_chunk_entity_relation.graphml"
    if not gpath.is_file():
        raise GraphLoadError(f"{repo_relative(gpath)}: not found")
    where = repo_relative(gpath)
    keys: dict[str, str] = {}
    raw_nodes: dict[str, dict[str, Any]] = {}
    raw_edges: list[tuple[str, str, dict[str, str], list[str]]] = []
    truncated_nodes: dict[str, list[str]] = {}
    truncated_edges: list[str] = []
    unknown_marks: list[str] = []
    id_mismatch: list[str] = []
    edgedefault = None
    snapshot = None
    try:
        for _, el in ET.iterparse(gpath, events=("end",)):
            tag = el.tag
            if tag == GRAPHML_NS + "key":
                keys[el.get("id") or ""] = el.get("attr.name") or ""
            elif tag == GRAPHML_NS + "node":
                nid = el.get("id")
                if not nid:
                    raise GraphLoadError(f"{where}: node without id")
                if nid in raw_nodes:
                    raise GraphLoadError(f"{where}: duplicate node id {nid!r}")
                a = _graphml_attrs(el, keys, where)
                if a.get("entity_id", nid) != nid:
                    id_mismatch.append(nid)
                toks, trunc = _split_sep(a.get("file_path"), unknown_marks)
                if trunc:
                    truncated_nodes[nid] = toks
                raw_nodes[nid] = {"attrs": a, "passages": toks}
                snapshot = _max_time(snapshot, a.get("created_at"))
                el.clear()
            elif tag == GRAPHML_NS + "edge":
                s, o = el.get("source"), el.get("target")
                if not s or not o:
                    raise GraphLoadError(f"{where}: edge without source/target")
                a = _graphml_attrs(el, keys, where)
                toks, trunc = _split_sep(a.get("file_path"), unknown_marks)
                if trunc:
                    truncated_edges.append(f"{s} -- {o}")
                raw_edges.append((s, o, a, toks))
                snapshot = _max_time(snapshot, a.get("created_at"))
                el.clear()
            elif tag == GRAPHML_NS + "graph":
                edgedefault = el.get("edgedefault")
    except ET.ParseError as exc:
        raise GraphLoadError(f"{where}: graphml parse error ({exc})") from exc

    warnings: list[str] = []
    if unknown_marks:
        warnings.append(f"{len(unknown_marks)} file_path tokens hold an unknown truncation mark (dropped, not read as passage ids): "
                        f"{sorted(set(unknown_marks))[:3]}")
    recovery: dict[str, Any] = {"truncated_nodes": sorted(truncated_nodes), "store": None, "per_node": {},
                                "unrecovered": [], "store_entities_not_in_graphml": [],
                                "recovered_after_graphml_snapshot": [], "graphml_snapshot_created_at": snapshot}
    if truncated_nodes:
        kv_path = d / "kv_store_entity_chunks.json"
        if not kv_path.is_file():
            recovery["unrecovered"] = sorted(truncated_nodes)
            warnings.append(f"{len(truncated_nodes)} truncated nodes and no kv_store_entity_chunks.json")
        else:
            recovery["store"] = repo_relative(kv_path)
            try:
                kv = json.loads(kv_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise GraphLoadError(f"{repo_relative(kv_path)}: bad JSON ({exc.msg})") from exc
            if not isinstance(kv, dict):
                raise GraphLoadError(f"{repo_relative(kv_path)}: top level is not an object")
            recovery["store_entities_not_in_graphml"] = sorted(set(kv) - set(raw_nodes))
            for nid in sorted(truncated_nodes):
                kept = truncated_nodes[nid]
                entry = kv.get(nid)
                if not isinstance(entry, dict) or not isinstance(entry.get("chunk_ids"), list):
                    recovery["unrecovered"].append(nid)
                    continue
                chunk_passages: list[str] = []
                bad_chunks: list[str] = []
                for ch in entry["chunk_ids"]:
                    m = _CHUNK_ID.match(str(ch))
                    if m:
                        chunk_passages.append(m.group("passage"))
                    else:
                        bad_chunks.append(str(ch))
                recovered = set(chunk_passages)
                kept_missing = sorted(set(kept) - recovered)
                upd = entry.get("update_time")
                after = isinstance(upd, (int, float)) and snapshot is not None and upd > snapshot
                if after:
                    recovery["recovered_after_graphml_snapshot"].append(nid)
                recovery["per_node"][nid] = {
                    "file_path_kept": len(kept),
                    "chunk_ids": len(entry["chunk_ids"]),
                    "store_count": entry.get("count"),
                    "bad_chunk_ids": len(bad_chunks),
                    "recovered_passages": len(recovered),
                    "kept_not_in_store": len(kept_missing),
                    "store_update_time": upd,
                }
                if bad_chunks:
                    recovery["unrecovered"].append(nid)
                    continue
                raw_nodes[nid]["passages"] = sorted(recovered | set(kept))
            if recovery["unrecovered"]:
                warnings.append(f"truncated nodes not recovered: {recovery['unrecovered']}")
            if recovery["recovered_after_graphml_snapshot"]:
                warnings.append("store entries updated after the graphml snapshot: "
                                f"{recovery['recovered_after_graphml_snapshot']}")
            if recovery["store_entities_not_in_graphml"]:
                warnings.append(f"{len(recovery['store_entities_not_in_graphml'])} kv_store_entity_chunks entities are "
                                "not in the graphml (written after it); ignored")
    if truncated_edges:
        warnings.append(f"{len(truncated_edges)} edges have a truncated file_path (not recovered)")
    if id_mismatch:
        warnings.append(f"{len(id_mismatch)} nodes whose entity_id differs from the graphml id")

    nodes: dict[str, Node] = {}
    passage_nodes: dict[str, set[str]] = defaultdict(set)
    for nid, r in raw_nodes.items():
        a = r["attrs"]
        name = a.get("entity_id") or nid
        n = Node(id=nid, name=name, forms=[name], passages=set(r["passages"]),
                 desc=a.get("description") or None, type=a.get("entity_type") or None)
        nodes[nid] = n
        for p in n.passages:
            passage_nodes[p].add(nid)
    edges: list[Edge] = []
    for s, o, a, toks in raw_edges:
        if s not in nodes or o not in nodes:
            raise GraphLoadError(f"{where}: edge {s!r} -- {o!r} refers to a missing node")
        w = a.get("weight")
        try:
            weight = float(w) if w not in (None, "") else None
        except ValueError as exc:
            raise GraphLoadError(f"{where}: edge {s!r} -- {o!r} weight {w!r} is not a number") from exc
        edges.append(Edge(s=s, o=o, rel=a.get("keywords", ""), passages=tuple(dict.fromkeys(toks)),
                          desc=a.get("description") or None, weight=weight))

    node_tokens = set(passage_nodes)
    edge_tokens = {p for e in edges for p in e.passages}
    if passages_path is not None:
        universe = set(_passage_ids(passages_path))
    else:
        universe = node_tokens | edge_tokens
    unknown_node = node_tokens - universe
    unknown_edge = edge_tokens - universe
    if unknown_node or unknown_edge:
        warnings.append(f"passage ids outside the universe: nodes {len(unknown_node)}, edges {len(unknown_edge)}")

    missing_on_endpoint: list[str] = []
    missing_before_recovery = 0
    kept_only = {nid: set(toks) for nid, toks in truncated_nodes.items()}
    for e in edges:
        for p in e.passages:
            for end in (e.s, e.o):
                if p not in nodes[end].passages:
                    missing_on_endpoint.append(f"{e.s} -- {e.o} @ {p}: not in passages of {end}")
                if p not in kept_only.get(end, nodes[end].passages):
                    missing_before_recovery += 1

    meta: dict[str, Any] = {
        "system": LIGHTRAG,
        "source": {"graphml": where},
        "edgedefault": edgedefault,
        "counts": {
            "nodes": len(nodes),
            "edges": len(edges),
            "passages": len(universe),
            "passages_with_nodes": len(node_tokens),
            "passages_in_edge_file_paths": len(edge_tokens),
            "unknown_passage_ids_nodes": len(unknown_node),
            "unknown_passage_ids_edges": len(unknown_edge),
            "truncated_nodes": len(truncated_nodes),
            "truncated_edges": len(truncated_edges),
            "unknown_truncation_marks": len(unknown_marks),
            "entity_id_mismatch": len(id_mismatch),
            "edge_passage_endpoint_pairs_not_in_node_passages": len(missing_on_endpoint),
            "edge_passage_endpoint_pairs_not_in_node_passages_before_recovery": missing_before_recovery,
        },
        "edge_passage_endpoint_pairs_not_in_node_passages_sample": missing_on_endpoint[:5],
        "file_path_recovery": recovery,
        "warnings": warnings,
    }
    if passages_path is not None:
        meta["source"]["passages"] = repo_relative(passages_path)
    ds_path = d / "kv_store_doc_status.json"
    if ds_path.is_file():
        try:
            ds = json.loads(ds_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise GraphLoadError(f"{repo_relative(ds_path)}: bad JSON ({exc.msg})") from exc
        status = {k: (v.get("status") if isinstance(v, dict) else None) for k, v in ds.items()}
        processed = {k for k, s in status.items() if s == "processed"}
        meta["source"]["doc_status"] = repo_relative(ds_path)
        meta["doc_status"] = {
            "entries": len(status),
            "by_status": dict(sorted(Counter(str(s) for s in status.values()).items())),
            "not_processed": sorted(k for k in status if k not in processed),
            "processed_without_nodes": sorted(processed - node_tokens),
            "with_nodes_not_processed": sorted(node_tokens - processed),
        }

    g = Graph(LIGHTRAG, nodes, edges, universe, dict(passage_nodes), _forms_default(passage_nodes, nodes), {}, meta)
    meta["load_seconds"] = round(time.perf_counter() - t0, 3)
    return g


def _max_time(cur: float | None, value: str | None) -> float | None:
    if value in (None, ""):
        return cur
    try:
        v = float(value)
    except ValueError:
        return cur
    return v if cur is None or v > cur else cur


# ---------- loop state (development data) ----------
def load_loop(state_dir: str | Path, passages_path: str | Path | None = None) -> Graph:
    """Development graph from a loop state directory (``edges.jsonl``, ``assignments.jsonl``, ``nodes.jsonl``).

    An EXTRACTED edge links the current nodes of its subject and object mentions (``mention_id(passage, mention)``
    looked up in the latest assignments) and has its own passage. Literal objects and edges with an unassigned
    mention are not edges between nodes; they are counted in meta, and the assigned mention still counts as a
    mention of its node. An INFERRED edge links its nodes; its passages are those of its evidence edges. All
    statuses are kept (``Edge.status``), as in ``kg_cause_audit_v2.py``; readers filter if they need to.
    The passage universe is ``extractions.jsonl`` of the state directory when present (rows with an ``error`` are
    listed as failed in meta), else ``passages_path``, else the passages of the edges.
    """
    from ..loop.state import EXTRACTED, INFERRED, State, mention_id

    t0 = time.perf_counter()
    d = Path(state_dir)
    if not (d / "edges.jsonl").is_file() or not (d / "assignments.jsonl").is_file():
        raise GraphLoadError(f"{repo_relative(d)}: edges.jsonl or assignments.jsonl not found")
    try:
        st = State.read(d)
    except (json.JSONDecodeError, KeyError) as exc:
        raise GraphLoadError(f"{repo_relative(d)}: cannot read loop state ({exc})") from exc
    assign = st.current_assignments()
    forms: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    c: Counter = Counter()
    edges: list[Edge] = []
    for eid in sorted(st.edges):
        e = st.edges[eid]
        kind = e.get("kind")
        if kind == EXTRACTED:
            c["extracted"] += 1
            p = e.get("passage_id")
            if not p or not e.get("s_mention"):
                raise GraphLoadError(f"{repo_relative(d)}: extracted edge {eid} without passage or subject")
            s_node = assign.get(mention_id(p, e["s_mention"]))
            if s_node:
                forms[p][s_node].add(e["s_mention"])
            else:
                c["subject_unassigned"] += 1
            if e.get("o_literal") is not None:
                c["literal_object"] += 1
                continue
            o_node = assign.get(mention_id(p, e["o_mention"])) if e.get("o_mention") else None
            if o_node:
                forms[p][o_node].add(e["o_mention"])
            else:
                c["object_unassigned"] += 1
            if not (s_node and o_node):
                c["skipped_unassigned_endpoint"] += 1
                continue
            edges.append(Edge(s=s_node, o=o_node, rel=e.get("p_label") or "", passages=(p,), eid=eid,
                              status=e.get("status"), rel_id=e.get("pid")))
        elif kind == INFERRED:
            c["inferred"] += 1
            ps = sorted({st.edges[x]["passage_id"] for x in e.get("evidence_edge_ids") or []
                         if x in st.edges and st.edges[x].get("passage_id")})
            if len(ps) == 0:
                c["inferred_without_evidence_passage"] += 1
            edges.append(Edge(s=e["s_node"], o=e["o_node"], rel=e.get("p_label") or e.get("pid") or "",
                              passages=tuple(ps), eid=eid, status=e.get("status"), rel_id=e.get("pid")))
        else:
            raise GraphLoadError(f"{repo_relative(d)}: edge {eid} kind {kind!r}")

    nodes: dict[str, Node] = {}
    for nid, row in st.nodes.items():
        label = row.get("label") or nid
        nodes[nid] = Node(id=nid, name=label)
    missing_nodes: set[str] = set()
    for nid in set(assign.values()) | {x for e in edges for x in (e.s, e.o)}:
        if nid not in nodes:
            missing_nodes.add(nid)
            nodes[nid] = Node(id=nid, name=nid)
    passage_nodes: dict[str, set[str]] = {}
    passage_forms: dict[str, dict[str, set[str]]] = {}
    for p, by_node in forms.items():
        passage_nodes[p] = set(by_node)
        passage_forms[p] = {n: set(f) for n, f in by_node.items()}
        for n in by_node:
            nodes[n].passages.add(p)
    all_forms: dict[str, set[str]] = defaultdict(set)
    for by_node in forms.values():
        for n, f in by_node.items():
            all_forms[n] |= f
    source_passage_diff = 0
    for nid, n in nodes.items():
        n.forms = sorted(all_forms.get(nid, set()) | {n.name})
        sp = set((st.nodes.get(nid) or {}).get("source_passage_ids") or [])
        if nid in st.nodes and sp != n.passages:
            source_passage_diff += 1

    warnings: list[str] = []
    failed: list[str] = []
    ex_path = d / "extractions.jsonl"
    edge_passages = {p for e in edges for p in e.passages} | set(passage_nodes)
    if ex_path.is_file():
        universe = set()
        for ln, r in _jsonl(ex_path):
            p = r.get("passage_id") if isinstance(r, dict) else None
            if not isinstance(p, str) or not p:
                raise GraphLoadError(f"{repo_relative(ex_path)}:{ln}: row without passage_id")
            universe.add(p)
            if r.get("error"):
                failed.append(p)
        universe_source = repo_relative(ex_path)
    elif passages_path is not None:
        universe = set(_passage_ids(passages_path))
        universe_source = repo_relative(passages_path)
    else:
        universe = set(edge_passages)
        universe_source = "edges"
    outside = edge_passages - universe
    if outside:
        warnings.append(f"{len(outside)} passages of edges or mentions are outside the passage universe")
    if failed:
        warnings.append(f"{len(failed)} passages whose extraction failed")
    if missing_nodes:
        warnings.append(f"{len(missing_nodes)} assigned node ids are missing from nodes.jsonl")

    meta: dict[str, Any] = {
        "system": LOOP,
        "source": {"state_dir": repo_relative(d), "passage_universe": universe_source},
        "counts": {
            "edge_rows": len(st.edges),
            "extracted_rows": c["extracted"],
            "inferred_rows": c["inferred"],
            "literal_object_rows": c["literal_object"],
            "subject_unassigned_rows": c["subject_unassigned"],
            "object_unassigned_rows": c["object_unassigned"],
            "rows_skipped_unassigned_endpoint": c["skipped_unassigned_endpoint"],
            "inferred_without_evidence_passage": c["inferred_without_evidence_passage"],
            "edges": len(edges),
            "edges_by_status": dict(sorted(Counter(str(e.status) for e in edges).items())),
            "self_loops": sum(1 for e in edges if e.s == e.o),
            "node_rows": len(st.nodes),
            "assigned_node_ids": len(set(assign.values())),
            "nodes_missing_from_nodes_jsonl": len(missing_nodes),
            "nodes": len(nodes),
            "passages": len(universe),
            "passages_with_nodes": len(passage_nodes),
            "nodes_whose_source_passage_ids_differ": source_passage_diff,
        },
        "failed_passages": sorted(failed),
        "warnings": warnings,
    }
    g = Graph(LOOP, nodes, edges, universe, passage_nodes, passage_forms, {}, meta)
    meta["load_seconds"] = round(time.perf_counter() - t0, 3)
    return g
