"""No-answer mode: one graph in, a per-cause report out, with no questions and no answers. $0, no network, no model.

    hopmend diagnose --graph <path> --builder lightrag|hippo|kggen [--passages <passages.jsonl>] [--openie <file>] [--out <dir>]

Inputs by builder (all existing graphs, nothing is rebuilt):
  lightrag  --graph is a LightRAG working directory (graph_chunk_entity_relation.graphml and the kv_store files).
  hippo     --graph is a normalized HippoRAG 2 OpenIE jsonl (one row per passage: passage_id, entities, triples);
            --openie adds the official file with the original surfaces.
  kggen     --graph is a jsonl of the same row shape, one row per passage (the output shape planned in
            docs/plan-generator-comparison-20261122.md section 4.3: per-passage extraction, cluster names already applied to the triples).
            It is read with the hippo loader; rows with a missing or mistyped field are refused, not skipped.
--passages (a jsonl with passage_id, text and optionally title) is needed for DET-REL, which reads sentences. Without it that cause
is reported as not_run, never as zero.

The report (contract in contracts.py) holds, per cause, candidates and nothing more. By default the listed candidates are a priority review list: per passage
the --top-k (default 3) best by the triage score (triage.py, rule triage_v1; exploratory); --all-candidates lists all. Counts are always complete.
  DET-REL     node pairs with no edge between them that one passage names in the same sentence, or that include the passage's title
              entity (detect.k5_candidates). A candidate is not a verified missing relation.
  D1-BURIED   names buried inside longer node names (dev_measures.py variant of rule D1): a node whose name holds another node's name as
              whole words. Exploratory; its precision on the input graph is not measured (precision_measured stays false). On a
              people-labeled sample (100 links at random from 489 dev-scope candidates of a HippoRAG 2 graph of MuSiQue) two people,
              each on their own, judged 0.798 and 0.643 of the links correct: human review required. Each listed link carries the sentence with
              the long name and a passage of the linked node. Do not read the count as a count of errors.
and graph statistics (counts, degree summary, isolated nodes, passage coverage).
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from . import contracts as C
from . import detect as D
from . import graph as G
from . import triage as T
from .audit import fold

BUILDERS = C.DIAG_BUILDERS
TOOL = "diagnose/3"
DEFAULT_MAX_CANDIDATES = 200
DEFAULT_TOP_K = T.DEFAULT_TOP_K

LIMITS = [
    "Candidates are not verified errors: no one has checked them against the source text.",
    "The precision of the D1-BURIED rule has not been measured on this graph. On a people-labeled sample (100 links drawn at random from 489 dev-scope candidates of a HippoRAG 2 graph of MuSiQue; not the precision of a whole graph), two people, each on their own, judged 0.798 [0.708, 0.865] and 0.643 [0.544, 0.731] of the links correct (Wilson 95% intervals; Cohen's kappa 0.514): human review required. The effect of applying only the correct links was not measured (docs/results-d1-precision-20261123.md).",
    "DET-REL precision is known only from a people-checked sample; this report does not contain one.",
    "No question was read: the report says nothing about which breaks matter for any question.",
    "The default list is a priority review list: each passage keeps its best-scoring candidates (triage rule %s, set by rule, exploratory). Candidates outside it are counted, not listed; --all-candidates lists every one. On a past dev graph this rule did not catch more of the known missing relations than a random order did (docs/results-det-triage-dev-20261122.md)." % T.RULE_VERSION,
]


D1_REVIEW = "Human review required (labeled-sample precision 0.64-0.80)"
D1_REVIEW_DETAIL = ("Precision has not been measured on this graph; 0.64-0.80 is the precision two people found on a 100-link sample of another "
                    "graph. Check the sentence and the node's passage before using a link.")

NOT_VALIDATED = ("This order has not been validated. The priority score was fixed by rule and on a past dev graph it was no better than a random order "
                 "at the review budgets measured; it will not be tuned further. Candidates outside the list are not known to be less important.")


class DiagnoseError(Exception):
    pass


def _read_jsonl_passages(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    text, title = {}, {}
    try:
        with open(path, encoding="utf-8") as f:
            for ln, line in enumerate(f, 1):
                if not line.strip():
                    continue
                r = json.loads(line)
                p = r.get("passage_id") if isinstance(r, dict) else None
                if not isinstance(p, str) or not p or not isinstance(r.get("text", ""), str):
                    raise DiagnoseError(f"passages file line {ln}: needs a passage_id and a text string")
                text[p] = r.get("text", "")
                title[p] = r.get("title", "") if isinstance(r.get("title", ""), str) else ""
    except (OSError, ValueError) as e:
        if isinstance(e, DiagnoseError):
            raise
        raise DiagnoseError(f"passages file could not be read: {type(e).__name__}")
    return text, title


def _check_kggen_rows(path: Path) -> None:
    try:
        with open(path, encoding="utf-8") as f:
            for ln, line in enumerate(f, 1):
                if not line.strip():
                    continue
                r = json.loads(line)
                ok = (isinstance(r, dict) and isinstance(r.get("passage_id"), str) and isinstance(r.get("entities"), list)
                      and isinstance(r.get("triples"), list)
                      and all(isinstance(t, list) and len(t) == 3 and all(isinstance(x, str) for x in t) for t in r["triples"]))
                if not ok:
                    raise DiagnoseError(f"kggen rows line {ln}: expected passage_id, entities (list), triples (list of [s, rel, o])")
    except (OSError, ValueError) as e:
        if isinstance(e, DiagnoseError):
            raise
        raise DiagnoseError(f"kggen file could not be read: {type(e).__name__}")


def load_graph(builder: str, graph: Path, passages: Path | None = None, openie: Path | None = None) -> G.Graph:
    if builder not in BUILDERS:
        raise DiagnoseError(f"unknown builder {builder}")
    try:
        if builder == "lightrag":
            return G.load_lightrag(graph, passages)
        if builder == "kggen":
            _check_kggen_rows(graph)
        return G.load_hippo(graph, openie, passages)
    except G.GraphLoadError as e:
        raise DiagnoseError(f"graph could not be read: {e}")


def _input_hash(builder: str, graph: Path) -> str:
    files = [graph] if graph.is_file() else sorted(p for p in graph.glob("*") if p.is_file() and (p.suffix in (".graphml", ".json")))
    h = []
    for p in files:
        h.append(f"{p.name}:{C.sha256_hex(p.read_bytes())}")
    return C.sha256_hex("\n".join(h))


def _pct(sorted_vals: list[int], q: float):
    if not sorted_vals:
        return None
    return float(sorted_vals[min(len(sorted_vals) - 1, int(q * len(sorted_vals)))])


def graph_stats(g: G.Graph) -> dict:
    deg = sorted(len(g.neighbors(n)) for n in g.nodes)
    iso = sum(1 for d in deg if d == 0)
    n = len(g.nodes)
    pt, pn = len(g.passages), sum(1 for p in g.passages if g.passage_nodes.get(p))
    return {
        "nodes": n, "edges": len(g.edges), "self_loops": sum(1 for e in g.edges if e.s == e.o),
        "isolated_nodes": iso, "isolated_share": (iso / n) if n else None,
        "passages_total": pt, "passages_with_nodes": pn, "passage_coverage": (pn / pt) if pt else None,
        "degree": {"min": deg[0] if deg else 0, "max": deg[-1] if deg else 0,
                   "mean": statistics.fmean(deg) if deg else None, "median": float(statistics.median(deg)) if deg else None,
                   "p90": _pct(deg, 0.90), "p99": _pct(deg, 0.99)},
    }


def d1_buried(g: G.Graph) -> list[tuple[str, str, str, int]]:
    """Variant of rule D1 as measured in docs/evidence/coverage-r6-20261122/dev_measures.py: for a node m whose name holds another node's name n
    as whole words (n differs from m's name, 3+ letters, a leading article dropped), (m, c, n, words) with c the node of that name that has the
    most passages. Node names only; other surface forms are not used."""
    by_name: dict[str, list[str]] = defaultdict(list)
    keys = {}
    for nid, n in g.nodes.items():
        k = re.sub(r"^(the|a|an) ", "", fold(n.name))
        keys[nid] = k
        if len(k) >= 3:
            by_name[k].append(nid)
    best = {k: sorted(ids, key=lambda i: (-len(g.nodes[i].passages), i))[0] for k, ids in by_name.items()}
    out = []
    for nid in sorted(g.nodes):
        words = keys[nid].split()
        if len(words) < 2:
            continue
        seen = set()
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                if (j - i) == len(words):
                    continue
                sub = " ".join(words[i:j])
                if sub in best and len(sub) >= 3 and sub not in seen:
                    seen.add(sub)
                    if best[sub] != nid:
                        out.append((nid, best[sub], sub, j - i))
    return out


def _cand(g, a, b, rule, passage=None, sentence=None, score=None):
    c = {"a_id": a, "a_name": g.nodes[a].name, "b_id": b, "b_name": g.nodes[b].name, "rule": rule}
    if score is not None:
        c["score"] = round(score, 4)
    if passage is not None:
        c["passage"] = passage
    if sentence is not None or passage is not None:
        c["sentence"] = sentence
    return c


def _d1_key(name: str) -> str:
    return re.sub(r"^(the|a|an) ", "", fold(name))


def d1_evidence(g: G.Graph, m: str, c: str, passage_text: dict[str, str] | None, passage_title: dict[str, str] | None) -> dict:
    """What a person needs to check one D1 link (host node m, constituent node c): the first passage of m (sorted ids) with a sentence
    that holds m's name, that sentence in full, and one passage of c, preferring one m does not have. Without a passages file only the
    passage ids are given and the texts are null. A host name that no sentence holds gives host_sentence null."""
    hp = sorted(g.nodes[m].passages)
    cp = sorted(g.nodes[c].passages)
    host_p, sent = (hp[0] if hp else None), None
    key = _d1_key(g.nodes[m].name)
    if passage_text and key:
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])")
        for p in hp:
            s = next((s for s in D.sentences(passage_text.get(p, "")) if pat.search(fold(s))), None)
            if s is not None:
                host_p, sent = p, s
                break
    other = [p for p in cp if p not in set(hp)] or cp
    node_p = other[0] if other else None
    have = bool(passage_text) and node_p is not None
    return {"host_passage": host_p, "host_sentence": sent, "node_passage": node_p,
            "node_passage_title": (passage_title or {}).get(node_p) if have else None,
            "node_passage_text": passage_text.get(node_p) if have else None}


def build_report(g: G.Graph, builder: str, input_sha: str, passage_text: dict[str, str] | None,
                 passage_title: dict[str, str] | None, max_candidates: int = DEFAULT_MAX_CANDIDATES,
                 top_k: int = DEFAULT_TOP_K, all_candidates: bool = False) -> dict:
    if max_candidates < 0:
        raise DiagnoseError("max candidates must not be negative")
    if top_k < 1:
        raise DiagnoseError("top k must be at least 1")
    listing = "all" if all_candidates else "priority_top_k"
    params = {"max_candidates": max_candidates, "passages_given": bool(passage_text), "d1_variant": "names_only_v1", "tool": TOOL,
              "listing": listing, "top_k": top_k, "triage_rule": T.RULE_VERSION}
    if passage_text:
        k5 = D.k5_candidates(g, passage_text, passage_title)
        k5 = sorted(k5, key=lambda c: (c["passage"], c["x"], c["y"]))
        k5_scores = T.score_k5(g, passage_text, k5)
        keys = [(c["passage"], c["x"], c["y"]) for c in k5]
        if all_candidates:
            prio = len(k5)
            listed = list(range(len(k5)))     # the pre-triage order: (passage, x, y)
        else:
            kept = T.per_passage_top_k([c["passage"] for c in k5], k5_scores, keys, top_k)
            prio = len(kept)
            listed = sorted(kept, key=lambda i: (-k5_scores[i], keys[i]))
        if not all_candidates:
            listed = listed[:max_candidates]
        by_rule: dict[str, int] = defaultdict(int)
        for c in k5:
            by_rule[c["rule"]] += 1
        rel = {"cause_id": "DET-REL", "title": "Possible missing relation between two nodes named together",
               "status": "candidates_unverified", "precision_measured": False, "count": len(k5),
               "counts_by_rule": dict(sorted(by_rule.items())), "shown": len(listed),
               "listing": listing, "priority_count": prio,
               "note": "Pairs with no edge anywhere in the graph that one passage names in the same sentence, or that include the passage title entity. Not verified as missing relations. " + ("Listed in the original order; the score is shown for reference." if all_candidates else "Listed best score first; the score is a review priority, not a probability."),
               "candidates": [_cand(g, k5[i]["x"], k5[i]["y"], k5[i]["rule"], k5[i]["passage"], k5[i]["sentence"], k5_scores[i]) for i in listed]}
    else:
        rel = {"cause_id": "DET-REL", "title": "Possible missing relation between two nodes named together",
               "status": "not_run", "precision_measured": False, "count": None, "counts_by_rule": {}, "shown": 0,
               "listing": listing, "priority_count": None,
               "note": "Not run: this detector reads passage sentences and no --passages file was given.", "candidates": []}
    links = d1_buried(g)
    by_len = {"constituent_one_word": sum(1 for x in links if x[3] == 1), "constituent_two_or_more_words": sum(1 for x in links if x[3] >= 2)}
    d1_scores = T.score_d1(g, links)
    if all_candidates:
        pick = list(range(len(links)))     # the pre-triage order: the order d1_buried returns
        d1_prio = len(links)
    else:
        pick = sorted(T.d1_top_k(g, links, d1_scores, top_k), key=lambda i: (-d1_scores[i], links[i][0], links[i][1], links[i][2]))
        d1_prio = len(pick)
        pick = pick[:max_candidates]
    shown = [links[i] for i in pick]
    d1 = {"cause_id": "D1-BURIED", "title": "Names buried inside longer node names",
          "status": "exploratory_precision_unlabeled", "precision_measured": False, "count": len(links), "counts_by_rule": by_len,
          "shown": len(shown),
          "listing": listing, "priority_count": d1_prio,
          "note": "Exploratory. A node name holds another node's name as whole words. Precision has not been measured on this graph. On a people-labeled sample of a HippoRAG 2 graph of MuSiQue (100 links at random from 489 dev-scope candidates; not a whole-graph precision) two people, each on their own, judged 0.798 and 0.643 of the links correct: human review required; the effect of applying only the correct links was not measured. One-word names are often generic words (seen on a past graph), so check the two-or-more-word count first. " + ("Listed in the original order; the score is shown for reference." if all_candidates else "Listed best score first; a link is in the priority list when it is among the top-scoring links of at least one passage of its host node."),
          "review": D1_REVIEW, "review_detail": D1_REVIEW_DETAIL,
          "candidates": [dict(_cand(g, m, c, f"inside_name:{sub}", score=d1_scores[i]), evidence=d1_evidence(g, m, c, passage_text, passage_title))
                         for i, (m, c, sub, _) in zip(pick, shown)]}
    body = {"builder": builder, "input_sha256": input_sha, "params": params}
    return {"schema": C.SCHEMA_DIAGNOSE, "run_id": C.sha256_hex(C.canon(body)), "builder": builder, "input_sha256": input_sha,
            "params": params, "limits": list(LIMITS), "stats": graph_stats(g), "causes": [rel, d1]}


def summary_text(rep: dict) -> str:
    s = rep["stats"]
    lines = [f"hopmend diagnose  builder={rep['builder']}  run={rep['run_id'][:12]}",
             f"graph: {s['nodes']} nodes, {s['edges']} edges, {s['isolated_nodes']} isolated, "
             f"passage coverage {s['passages_with_nodes']}/{s['passages_total']}, "
             f"degree median {s['degree']['median']} max {s['degree']['max']}"]
    for c in rep["causes"]:
        if c["count"] is None:
            n = "not run"
        elif c.get("listing") == "priority_top_k":
            n = f"{c['count']} candidates, priority list {c['priority_count']} ({c['shown']} listed)"
        else:
            n = f"{c['count']} candidates ({c['shown']} listed)"
        lines.append(f"- {c['cause_id']}: {n}  [{c['status']}]")
    if any(c.get("listing") == "priority_top_k" for c in rep["causes"]):
        lines.append("Notice: " + NOT_VALIDATED)
    lines.append("Limits:")
    lines += [f"  * {x}" for x in rep["limits"]]
    return "\n".join(lines) + "\n"


def _mark_html(text: str, names: list[str]) -> str:
    """Escape text and wrap each case-insensitive whole-word occurrence of a name (punctuation between words allowed) in <mark>."""
    from html import escape as e
    spans = []
    for nm in names:
        words = [w for w in re.split(r"[^0-9A-Za-z]+", nm or "") if w]
        if not words:
            continue
        pat = re.compile(r"(?<![0-9A-Za-z])" + r"[^0-9A-Za-z]{1,3}".join(map(re.escape, words)) + r"(?![0-9A-Za-z])", re.I)
        spans += [(m.start(), m.end()) for m in pat.finditer(text)]
    out, at = [], 0
    for s, t in sorted(spans):
        if s < at:
            continue
        out += [e(text[at:s]), "<mark>", e(text[s:t]), "</mark>"]
        at = t
    out.append(e(text[at:]))
    return "".join(out)


def _evidence_html(x: dict, cause: dict) -> str:
    from html import escape as e
    ev = x["evidence"]
    badge = f"<span class=\"badge\">{e(cause.get('review') or D1_REVIEW)}</span> " if cause.get("review") else ""
    if ev.get("host_sentence"):
        host = f"Sentence with <b>{e(x['a_name'])}</b> (passage <code>{e(ev['host_passage'])}</code>): {_mark_html(ev['host_sentence'], [x['a_name']])}"
    elif ev.get("host_passage"):
        host = f"Passage of <b>{e(x['a_name'])}</b>: <code>{e(ev['host_passage'])}</code> (no sentence text: no passages file, or no sentence holds the name)"
    else:
        host = f"No passage recorded for <b>{e(x['a_name'])}</b>."
    if ev.get("node_passage_text"):
        title = f" {e(ev['node_passage_title'])}" if ev.get("node_passage_title") else ""
        node = f"Node <b>{e(x['b_name'])}</b> in passage <code>{e(ev['node_passage'])}</code>{title}: {_mark_html(ev['node_passage_text'], [x['b_name']])}"
    elif ev.get("node_passage"):
        node = f"Node <b>{e(x['b_name'])}</b>: passage <code>{e(ev['node_passage'])}</code> (no passage text)"
    else:
        node = f"No passage recorded for node <b>{e(x['b_name'])}</b>."
    detail = f" {e(cause['review_detail'])}" if cause.get("review_detail") else ""
    return f"<p>{badge}{detail}</p><p>{host}</p><p>{node}</p>"


def html_report(rep: dict) -> str:
    """A self-contained HTML page (inline style, no script, no external asset, no network) with the same limits and notice as the screen."""
    from html import escape as e
    parts = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
             "<title>HopMend diagnose report</title><style>body{font:15px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:60rem;padding:0 1rem}",
             "table{border-collapse:collapse;width:100%}td,th{border:1px solid #888;padding:.25rem .5rem;text-align:left}",
             ".notice{border:2px solid #b45309;padding:.5rem 1rem;margin:1rem 0}.badge{border:1px solid #b45309;color:#92400e;border-radius:999px;",
             "padding:0 .5rem;font-size:.85em;font-weight:600}tr.ev td{font-size:.9em;background:#f7f7f5}mark{background:#fde68a}</style></head><body>",
             f"<h1>Diagnosis without answers</h1><p>Builder <code>{e(rep['builder'])}</code>, report <code>{e(rep['run_id'][:12])}</code>. No question and no answer was read.</p>"]
    if any(c.get("listing") == "priority_top_k" for c in rep["causes"]):
        parts.append(f"<div class=\"notice\" role=\"note\"><b>Not validated.</b> {e(NOT_VALIDATED)}</div>")
    parts.append("<h2>Limits</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in rep["limits"]) + "</ul>")
    st = rep["stats"]
    parts.append(f"<h2>Graph statistics</h2><p>{st['nodes']} nodes, {st['edges']} edges, {st['isolated_nodes']} isolated, passages with a node {st['passages_with_nodes']} of {st['passages_total']}.</p>")
    for c in rep["causes"]:
        n = "not run" if c["count"] is None else f"{c['count']} candidates, {c['shown']} listed"
        parts.append(f"<h2><code>{e(c['cause_id'])}</code> {e(c['title'])}</h2><p>{e(c['status'])}; {n}. Precision has not been measured; a candidate is not a verified error.</p><p>{e(c['note'])}</p>")
        if c["candidates"]:
            parts.append("<table><thead><tr><th>A</th><th>B</th><th>Rule</th><th>Passage</th><th>Score</th></tr></thead><tbody>")
            for x in c["candidates"]:
                sc = "n/a" if x.get("score") is None else f"{x['score']:.2f}"
                parts.append(f"<tr><td>{e(x['a_name'])}</td><td>{e(x['b_name'])}</td><td>{e(x['rule'])}</td><td>{e(x.get('passage') or 'none')}</td><td>{sc}</td></tr>")
                if x.get("evidence") is not None:
                    parts.append(f"<tr class=\"ev\"><td colspan=\"5\">{_evidence_html(x, c)}</td></tr>")
            parts.append("</tbody></table>")
    parts.append("</body></html>\n")
    return "".join(parts)


def convert_v1(rep: dict) -> dict:
    """A /1 report (candidates in the detector's original order, capped by max_candidates, no score) read as /2. The list keeps its meaning: it is
    marked original_order, not a priority list; no score is invented and the notice about the priority order is not added."""
    out = copy.deepcopy(rep)
    out["schema"] = C.SCHEMA_DIAGNOSE
    out["params"] = {**out["params"], "converted_from": C.SCHEMA_DIAGNOSE_V1}
    for c in out["causes"]:
        c["listing"] = "original_order"
        c["priority_count"] = None
    return out


def load_report(path) -> dict:
    """Read and validate a diagnose-report.json (the server refuses to start on a report that does not match the contract). A /1 report is
    validated against the /1 contract and converted by convert_v1."""
    try:
        rep = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(rep, dict) and rep.get("schema") == C.SCHEMA_DIAGNOSE_V1:
            C.validate(rep, C.SCHEMAS[C.SCHEMA_DIAGNOSE_V1])
            rep = convert_v1(rep)
        C.validate(rep, C.SCHEMAS[C.SCHEMA_DIAGNOSE])
    except C.ContractError as e:
        raise DiagnoseError(f"diagnose report does not match the contract: {e.code}")
    except (OSError, ValueError) as e:
        raise DiagnoseError(f"diagnose report could not be read: {type(e).__name__}")
    return rep


def run(a) -> int:
    graph = Path(a.graph)
    if not graph.exists():
        print("refusing to run: the graph path does not exist", file=sys.stderr)
        return 2
    try:
        text = title = None
        passages = Path(a.passages) if a.passages else None
        if passages:
            text, title = _read_jsonl_passages(passages)
        g = load_graph(a.builder, graph, passages, Path(a.openie) if a.openie else None)
        rep = build_report(g, a.builder, _input_hash(a.builder, graph), text, title, a.max_candidates, a.top_k, a.all_candidates)
        C.validate(rep, C.SCHEMAS[C.SCHEMA_DIAGNOSE])
    except (DiagnoseError, C.ContractError) as e:
        print(f"refusing to run: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(summary_text(rep))
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "diagnose-report.json").write_text(json.dumps(rep, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "diagnose-summary.txt").write_text(summary_text(rep), encoding="utf-8")
        (out / "diagnose-report.html").write_text(html_report(rep), encoding="utf-8")
    return 0


def add_arguments(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--graph", required=True, help="graph path: a LightRAG directory, or a jsonl file (hippo, kggen)")
    ap.add_argument("--builder", required=True, choices=BUILDERS)
    ap.add_argument("--passages", help="passages jsonl (passage_id, text, optional title); needed for DET-REL")
    ap.add_argument("--openie", help="hippo only: the official OpenIE file with original surfaces")
    ap.add_argument("--out", help="directory for diagnose-report.json, diagnose-summary.txt and diagnose-report.html")
    ap.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES, help="candidates listed per cause (counts are always complete)")
    ap.add_argument("--top-k", type=int, default=DEFAULT_TOP_K, help="priority list: candidates kept per passage by triage score (default %(default)s)")
    ap.add_argument("--all-candidates", action="store_true", help="list every candidate in the original (pre-triage) order instead of the priority review list; ignores --max-candidates")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hopmend diagnose", description=__doc__.split("\n\n")[0])
    add_arguments(ap)
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
