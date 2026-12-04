"""FR-02 cause auditor for the HopMend judgment sets (prereg addenda 7 and 8). Gold is read only here. $0.

Input: gold chains (chains.py) and one graph (graph.py, FR-01). For every hop, each gold endpoint gets a status
in the hop's passages, by string rules only (people decide the same thing in P1 by picking nodes):
  ALIGNED     a node from these passages names the entity (normalized equality with a form or the name,
              the system's own node key, or a person-style surname: the last word of a 2-4 word name without digits)
  EMBEDDED    no aligned node; a longer node name contains the entity name as whole words
  PARTIAL     none of the above; a node name is a proper part of the entity name (K1u: overlaps, not aligned)
  ABSENT      none of the above, but the entity name occurs in the passage text (K1a)
  K0          the entity name does not occur in the passage text (data or string-rule limit)
A hop is connected (FACT) when an edge joins an aligned A node and an aligned B node anywhere in the graph
(direction ignored). For MuSiQue a two-step path through a node of the same support passage also counts;
the direct-only value is kept as a sensitivity field. A broken hop gets K5 when both ends are aligned, else the
causes of its ends (EMBEDDED -> K4, PARTIAL -> K1u, ABSENT -> K1a, K0), plus K10 when the hop passage has no
extraction. A bridge is shared when the right hop's connecting A nodes meet the left hop's connecting B nodes,
K2 when they do not, undetermined when either side is broken. One denominator: chains not connected.

Versions. `v1` is the scorer fixed at commit 281eebf for the P1/P2 results; its output is unchanged. `v2` (2026-11-22, first author's decision after
the two-wiki GT-SCR mismatch analysis, `docs/analysis-p1-2wiki-scorer-fit-20261122.md`) adds five alignment rules that v1 does not have:
  R1a  a node named "<gold>, <qualifier>" (a comma-set disambiguator) is aligned
  R2   gold-name variants: honorific dropped, a quoted nickname dropped or used as the given name, day-month-year order changed
  R3   the one-word part before a comma (4+ letters) is a gold name too
  R4   the text locator ignores particles (STOP words) when it decides K0 versus K1a
  R5   a longer node name that starts and ends with the first and last word of a gold name of 2+ words (a middle name inserted) is aligned
The broader "node name starts with the gold name" rule (R1b) is not part of v2: it turns entities that people label as embedded in a longer
name (CA-EMB, K4) into aligned ones. v2 rows and reports carry `scorer_version: "v2"`; v1 rows and reports have no such field.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

STOP = {"the", "a", "an", "of", "and", "in", "on", "at", "to", "for", "by", "de", "la", "le", "von", "van"}
PRIMARY_ORDER = ["K10", "K0", "K1a", "K1u", "K4", "K5", "K2"]   # fixed order for the primary cause (FR-02)
EP2CAUSE = {"EMBEDDED": "K4", "PARTIAL": "K1u", "ABSENT": "K1a", "K0": "K0"}


ORG_SUFFIX = {"f c", "fc", "football club", "club", "inc", "ltd", "company", "co"}
SCORER_VERSIONS = ("v1", "v2")
HONORIFICS = ("countess palatine", "countess", "margravine", "princess", "prince", "duchess", "duke", "count", "queen", "king", "lady", "sir", "dame",
              "dr", "saint", "st", "baroness", "baron", "lord", "empress", "emperor")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")


def fold(s: str | None) -> str:
    """Casefold, strip accents, drop a trailing "(...)" and a leading article, non-alphanumerics to spaces."""
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s or "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    s = " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())
    return re.sub(r"^(the|a|an) ", "", s)


def hippo_key(s: str | None) -> str:
    """HippoRAG text_processing (lowercase, non-alphanumerics to spaces), whitespace collapsed."""
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split())


def contains_words(hay: str, needle: str) -> bool:
    return bool(needle) and f" {needle} " in f" {hay} " and hay != needle


class Auditor:
    def __init__(self, graph, passages: dict[str, str], dataset: str, failed_passages: set[str] | None = None, version: str = "v1"):
        if version not in SCORER_VERSIONS:
            raise ValueError(f"unknown scorer version {version!r}")
        self.version = version
        self.g, self.text, self.dataset = graph, passages, dataset
        self.failed = set(failed_passages or ())
        self._names: dict[str, set[str]] = {}

    def node_names(self, nid: str) -> set[str]:
        """Folded names of a node: its display name, all its surface forms, and its id key."""
        if nid not in self._names:
            n = self.g.nodes[nid]
            names = {fold(n.name)} | {fold(f) for f in (n.forms or ())}
            key = nid[2:] if nid.startswith("h:") else nid
            names.add(fold(key))
            self._names[nid] = {x for x in names if x}
        return self._names[nid]

    def candidates(self, passages) -> set[str]:
        out = set()
        for p in passages:
            out |= set(self.g.passage_nodes.get(p, ()))
        return out

    @staticmethod
    def _variants_v2(x: str) -> list[str]:
        """R2: the name itself, without quoted nicknames, with a nickname as given name, without a leading honorific, and a day-month-year date
        in month-day-year order."""
        out = [x]
        y = " ".join(re.sub(r'"[^"]*"', "", x).split())
        if y != x:
            out.append(y)
        m = re.match(r'^(\S+)\s+"([^"]+)"\s+(.*)$', x)
        if m:
            out.append(f"{m.group(2)} {m.group(3)}")
        f = fold(x)
        for h in HONORIFICS:
            if f.startswith(h + " "):
                out.append(f[len(h) + 1:])
        t = f.split()
        if len(t) == 3 and t[1] in MONTHS and t[0].isdigit():
            out.append(f"{t[1]} {t[0]} {t[2]}")
        return list(dict.fromkeys(out))

    def gold_names(self, names: list[str]) -> list[str]:
        """Folded gold names plus the part before a comma when it has two words or more
        ("Charles Somerset, 1st Earl of Worcester" -> "charles somerset"). v2 (R2, R3) adds name variants and a one-word part before a comma."""
        if self.version == "v2":
            out = []
            for x in [v for n in names for v in self._variants_v2(n)]:
                parts = [x] + ([x.split(",")[0]] if "," in (x or "") else [])
                for v in parts:
                    f = fold(v)
                    if f and f not in out and (v is x or len(f.split()) >= 2 or len(f) >= 4):
                        out.append(f)
            return out
        out = []
        for x in names:
            for v in (x, x.split(",")[0] if "," in (x or "") else None):
                f = fold(v)
                if f and f not in out and (v is x or len(f.split()) >= 2):
                    out.append(f)
        return out

    def endpoint(self, names: list[str], passages) -> tuple[str, set[str], str | None]:
        """(status, nodes, how). nodes are the aligned nodes for ALIGNED, else the overlapping nodes."""
        st, nodes, how = self._endpoint_v1(names, passages)
        if self.version == "v1":
            return st, nodes, how
        golds = self.gold_names(names)
        if st != "ALIGNED":
            cand, extra = self.candidates(passages), set()
            for n in cand:
                raw = self.g.nodes[n].name
                for nm in self.node_names(n):
                    for gname in golds:
                        if "," in raw and fold(raw.split(",")[0]) == gname:                                           # R1a
                            extra.add(n)
                        gt, nt = gname.split(), nm.split()
                        if len(gt) >= 2 and len(nt) > len(gt) and nt[0] == gt[0] and nt[-1] == gt[-1]:               # R5
                            extra.add(n)
            if extra:
                return "ALIGNED", extra, "name_variant"
            if st == "K0":                                                                                          # R4
                body = " ".join(fold(self.text.get(p, "")) for p in passages).split()
                bs = " " + " ".join(t for t in body if t not in STOP) + " "
                if any(" " + " ".join(t for t in g.split() if t not in STOP) + " " in bs for g in golds):
                    return "ABSENT", set(), None
        return st, nodes, how

    def _endpoint_v1(self, names: list[str], passages) -> tuple[str, set[str], str | None]:
        golds = self.gold_names(names)
        keys = {hippo_key(x) for x in names}
        cand = self.candidates(passages)
        aligned = {n for n in cand if self.node_names(n) & set(golds) or (n.startswith("h:") and n[2:] in keys)}
        sur = set()   # like the P1 guide: every node that names the entity, including a surname node
        for gname in golds:
            w = gname.split()
            if 2 <= len(w) <= 4 and not re.search(r"\d", gname) and len(w[-1]) >= 4:
                sur |= {n for n in cand if w[-1] in self.node_names(n)} - aligned
            # a one-word name (Lovecraft, Elvis) and a person node whose first or last word it is
            if len(w) == 1 and len(gname) >= 4 and not gname.isdigit():
                sur |= {n for n in cand if (getattr(self.g.nodes[n], "type", None) or "").lower() == "person"
                        and any(2 <= len(nm.split()) <= 4 and gname in (nm.split()[0], nm.split()[-1])
                                for nm in self.node_names(n))} - aligned
            # an organisation name plus a club or company suffix (Nottingham Forest / Nottingham Forest F.C.)
            sur |= {n for n in cand if any(nm.startswith(gname + " ") and nm[len(gname) + 1:] in ORG_SUFFIX
                                           for nm in self.node_names(n))} - aligned
        if aligned or sur:
            return "ALIGNED", aligned | sur, "+".join(x for x, y in (("name", aligned), ("name_part", sur)) if y)
        emb = {n for n in cand if any(contains_words(nm, gname) for nm in self.node_names(n) for gname in golds)}
        if emb:
            return "EMBEDDED", emb, None
        part = {n for n in cand for nm in self.node_names(n) for gname in golds
                if nm and nm not in STOP and len(nm) >= 3 and contains_words(gname, nm)}
        if part:
            return "PARTIAL", part, None
        body = " " + " ".join(fold(self.text.get(p, "")) for p in passages) + " "
        if any(f" {gname} " in body for gname in golds):
            return "ABSENT", set(), None
        return "K0", set(), None

    def connect(self, sa: set[str], sb: set[str], passages) -> tuple[list, set[str], set[str], bool]:
        """Edges joining sa and sb; the A-side and B-side nodes they use; whether only a two-step path joins them."""
        direct = self.g.edges_between(sa, sb)
        if direct:
            used_a = {n for e in direct for n in (e.s, e.o) if n in sa}
            used_b = {n for e in direct for n in (e.s, e.o) if n in sb}
            return direct, used_a, used_b, False
        if self.dataset != "musique":
            return [], set(), set(), False
        mids = self.candidates(passages) - sa - sb
        used_a, used_b = set(), set()
        for m in mids:
            nb = self.g.neighbors(m)
            if nb & sa and nb & sb:
                used_a |= nb & sa
                used_b |= nb & sb
        return [], used_a, used_b, bool(used_a)

    def hop(self, h: dict) -> dict:
        P = h["passages"]
        a_names = [h["a"]] + h.get("a_aliases", [])
        b_names = [h["b"]] + h.get("b_aliases", [])
        sa_st, sa, a_how = self.endpoint(a_names, P)
        sb_st, sb, b_how = self.endpoint(b_names, P)
        row = {"id": h["id"], "a": h["a"], "b": h["b"], "a_status": sa_st, "b_status": sb_st,
               "a_nodes": sorted(sa), "b_nodes": sorted(sb), "a_how": a_how, "b_how": b_how,
               "passages": P, "fact": False, "fact_direct": False, "tags": []}
        if sa_st == "ALIGNED" and sb_st == "ALIGNED":
            edges, used_a, used_b, two = self.connect(sa, sb, P)
            row.update(fact=bool(edges) or two, fact_direct=bool(edges), two_step_only=two,
                       used_a=sorted(used_a), used_b=sorted(used_b))
        tags = set()
        if not row["fact"]:
            if set(P) & self.failed:
                tags.add("K10")
            if sa_st == "ALIGNED" and sb_st == "ALIGNED":
                tags.add("K5")
            for st in (sa_st, sb_st):
                if st != "ALIGNED":
                    tags.add(EP2CAUSE[st])
        row["tags"] = sorted(tags)
        return row

    def chain(self, c: dict, two_step: bool = True) -> dict:
        hops = {h["id"]: self.hop(h) for h in c["hops"] if h.get("a")}
        if not two_step:   # sensitivity: direct edges only
            for r in hops.values():
                if r.get("two_step_only"):
                    r["fact"] = False
                    r["tags"] = ["K5"]
        bridges = []
        for b in c["bridges"]:
            L, R = hops.get(b["left"]), hops.get(b["right"])
            if not L or not R or not L["fact"] or not R["fact"]:
                state = "undetermined"
            else:
                state = "shared" if set(L.get("used_b", ())) & set(R.get("used_a", ())) else "K2"
            bridges.append({**b, "state": state})
        need = set().union(*(set(r["tags"]) for r in hops.values())) if hops else set()
        if any(b["state"] == "K2" for b in bridges):
            need.add("K2")
        connected = c["status"] == "ok" and all(r["fact"] for r in hops.values()) and "K2" not in need
        primary = next((k for k in PRIMARY_ORDER if k in need), None)
        row = {"qid": c["qid"], "status": c["status"], "excluded_reason": c.get("excluded_reason"),
               "connected": connected if c["status"] == "ok" else None, "need": sorted(need),
               "primary": primary if c["status"] == "ok" and not connected else None,
               "hops": list(hops.values()), "bridges": bridges}
        if self.version != "v1":
            row["scorer_version"] = self.version
        return row

    def gold_link_recovery(self, chains: list[dict]) -> dict:
        """Share of gold entity name occurrences in hop passages that some node of that passage overlaps."""
        located = covered = unlocated = 0
        for c in chains:
            for h in c["hops"]:
                if not h.get("a"):
                    continue
                for name in (h["a"], h["b"]):
                    gname = fold(name)
                    hit = False
                    for p in h["passages"]:
                        body = f" {fold(self.text.get(p, ''))} "
                        if gname and f" {gname} " in body:
                            hit = True
                            located += 1
                            gw = set(gname.split()) - STOP
                            if any(gw & set(nm.split()) for n in self.g.passage_nodes.get(p, ()) for nm in self.node_names(n)):
                                covered += 1
                    unlocated += not hit
        return {"located": located, "covered": covered, "unlocated_endpoints": unlocated,
                "rate": round(covered / located, 4) if located else None}


def summarize(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["status"] == "ok"]
    nc = [r for r in ok if not r["connected"]]
    need = Counter(t for r in nc for t in r["need"])
    only = Counter(r["need"][0] for r in nc if len(r["need"]) == 1)
    hop_tags = Counter("+".join(h["tags"]) or "FACT" for r in ok for h in r["hops"])
    ends = Counter(h[k] for r in ok for h in r["hops"] for k in ("a_status", "b_status"))
    bridges = Counter(b["state"] for r in ok for b in r["bridges"])
    return {"chains": len(rows), "ok": len(ok), "connected": len(ok) - len(nc), "not_connected": len(nc),
            "share_of_not_connected_needing": {k: f"{v}/{len(nc)} = {v / len(nc):.0%}" for k, v in need.most_common()} if nc else {},
            "fixed_by_this_cause_alone": dict(only), "primary": dict(Counter(r["primary"] for r in nc)),
            "hop_labels": dict(hop_tags), "endpoint_status": dict(ends), "bridges": dict(bridges),
            "two_step_only_hops": sum(1 for r in ok for h in r["hops"] if h.get("two_step_only"))}


# The scorer the workbench runs (hopmend analyze, the repair service, the sample export). The reported LightRAG results are scorer v2
# (the reported HippoRAG 2 results are v1). On the shipped HippoRAG 2 samples v1 and v2 give the same verdicts (v2 rows only add the
# scorer_version field); on the 83-chain HippoRAG 2 development sub-graph of the cost measurement one chain's causes differ (v2 aligns
# a name variant that v1 marks K0; the chain stays broken).
WORKBENCH_SCORER = "v2"


def failed_passages(graph) -> set[str]:
    """Passages of the graph's passage universe with no node at all: their hops get K10."""
    return set(graph.passages) - set(graph.passage_nodes)


def chain_names(c: dict) -> set[str]:
    """The gold entity names of a chain's scorable hops (the names reach looks up)."""
    return {x for h in c["hops"] if h.get("a") for x in (h["a"], h["b"])}


class Judge:
    """The one scoring entry point shared by the audit CLI and the workbench (analyze, the repair service, the sample export):
    the cause auditor and reach on one graph. `chain(c)` is the scorer row of `c` with its reach under "reach", exactly the row the
    audit CLI writes to rows.jsonl. failed=None takes the passages with no node (failed_passages)."""

    def __init__(self, graph, passages: dict[str, str], dataset: str, version: str, two_step: bool = True, failed=None):
        self.graph, self.two_step = graph, two_step
        self.aud = Auditor(graph, passages, dataset, failed_passages(graph) if failed is None else set(failed), version)
        self._keys: set[str] | None = None

    def reach(self, row: dict, names: set[str]) -> dict:
        from .reach import chain_reach, global_alignment, global_name_keys
        if self._keys is None:
            self._keys = global_name_keys(self.aud)
        return chain_reach(self.graph, row, global_alignment(self.aud, names, self._keys))

    def row(self, c: dict) -> dict:
        """The scorer row of one chain, without reach."""
        return self.aud.chain(c, self.two_step)

    def chain(self, c: dict) -> dict:
        row = self.row(c)
        return {**row, "reach": self.reach(row, chain_names(c))}


def run(graph, chains: list[dict], passages: dict[str, str], dataset: str, failed=None, two_step=True, version: str = "v1",
        judge: Judge | None = None) -> dict:
    if judge is None:
        judge = Judge(graph, passages, dataset, version, two_step, set(failed or ()))
    aud = judge.aud
    rows = [judge.row(c) for c in chains]
    out = {"dataset": dataset, "system": getattr(graph, "system", None), "two_step": two_step,
           "summary": summarize(rows), "gold_link_recovery": aud.gold_link_recovery([c for c in chains if c["status"] == "ok"])}
    if version != "v1":
        out["scorer_version"] = version
    return {"report": out, "rows": rows}


def load_passage_text(path: Path) -> dict[str, str]:
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                p = json.loads(line)
                out[p["passage_id"]] = p.get("text", "")
    return out


def main(argv=None):
    import argparse
    from edgeprobation.hopmend import chains as CH
    from edgeprobation.hopmend import graph as G
    from edgeprobation.hopmend import reach as RE
    ap = argparse.ArgumentParser(description="Run the cause auditor (FR-02) and reach (FR-03) on one system.")
    ap.add_argument("data_root", help="data/loop/t6-v3-official")
    ap.add_argument("--system", choices=["hippo", "lightrag"], required=True)
    ap.add_argument("--graph", help="h2-*.jsonl for hippo (default h2-base.jsonl)")
    ap.add_argument("--openie", help="official OpenIE file for hippo (default musique/hippo-official/openie.jsonl); 'none' for a graph in the same row format that is not HippoRAG's own (no official surfaces are attached)")
    ap.add_argument("--dataset", choices=["musique", "2wiki"], help="default: musique for hippo, 2wiki for lightrag (a LightRAG build over MuSiQue needs musique)")
    ap.add_argument("--lightrag-dir", help="LightRAG working directory (default <data_root>/<dataset>/lightrag-official)")
    ap.add_argument("--split", default="dev")
    ap.add_argument("--allow-final", action="store_true", help="final numbers are P2 results; only after P1")
    ap.add_argument("--direct-only", action="store_true", help="sensitivity: no two-step paths")
    ap.add_argument("--scorer", choices=SCORER_VERSIONS, default="v1", help="v1 is the scorer of the registered P1/P2 results; v2 adds the 2026-11-22 alignment rules")
    ap.add_argument("--evidences", default="docs/evidence/hopmend-chains-20261103/2wiki-evidences.jsonl")
    ap.add_argument("--manifest", default="docs/evidence/t6-v3-official-20261103/manifest.json")
    ap.add_argument("--dev2-qids", help="2wiki only: the list of final questions moved to a second development set (PRG-12); they get split dev2")
    ap.add_argument("--out", help="directory for report.json and rows.jsonl")
    a = ap.parse_args(argv)
    if a.split == "dev2" and not a.dev2_qids:
        raise SystemExit("--split dev2 needs --dev2-qids")
    if a.split in ("final", "all") and not a.allow_final:
        raise SystemExit("final-split audit gives P2 numbers; pass --allow-final only after P1 is decided")
    root = Path(a.data_root)
    split = None if a.split == "all" else a.split
    ds = a.dataset or ("musique" if a.system == "hippo" else "2wiki")
    if a.dev2_qids and ds != "2wiki":
        raise SystemExit("--dev2-qids is for 2wiki")
    dev2 = CH.load_dev2_qids(a.dev2_qids)
    if a.system == "hippo" and ds == "2wiki":
        # a row-format graph over the 2Wiki passages (PRG-12). No default files: the graph and its surface file are named explicitly.
        # The LightRAG build's "support not processed" exclusion does not apply to this graph, so no manifest is passed.
        # The list is required on every split: without it the 100 moved questions would stay in final and be scored there.
        if not a.graph or not a.openie or dev2 is None:
            raise SystemExit("2wiki with the hippo row format needs --graph, --openie and --dev2-qids")
        if a.split not in ("dev2", "final", "all"):
            raise SystemExit("2wiki with the hippo row format is scored on split dev2, final or all")
        g = G.load_hippo(a.graph, None if a.openie == "none" else a.openie, root / "2wiki/passages.jsonl")
        ch = CH.twowiki_chains(root, a.evidences, None, split, dev2)
    elif a.system == "hippo":
        g = G.load_hippo(a.graph or root / "musique/run-hippo/h2-base.jsonl", (None if a.openie == "none" else a.openie or root / "musique/hippo-official/openie.jsonl"),
                         root / "musique/passages.jsonl")
        ch = CH.musique_chains(root, split)
    elif ds == "2wiki" and dev2 is not None:
        raise SystemExit("--dev2-qids is registered for the hippo row format only (PRG-12)")
    else:
        g = G.load_lightrag(a.lightrag_dir or root / ds / "lightrag-official", root / ds / "passages.jsonl")
        ch = CH.musique_chains(root, split) if ds == "musique" else CH.twowiki_chains(root, a.evidences, a.manifest, split)
    text = load_passage_text(root / ds / "passages.jsonl")
    failed = failed_passages(g)     # passages with no extraction at all (K10)
    judge = Judge(g, text, ds, a.scorer, two_step=not a.direct_only, failed=failed)
    res = run(g, ch, text, ds, failed, two_step=not a.direct_only, version=a.scorer, judge=judge)
    reach = [judge.reach(r, chain_names(c)) for r, c in zip(res["rows"], ch)]
    res["report"]["reach"] = RE.summarize(reach)
    res["report"]["split"] = a.split
    res["report"]["passages_without_extraction"] = len(failed)
    if a.out:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(res["report"], ensure_ascii=False, indent=1), encoding="utf-8")
        with open(out / "rows.jsonl", "w", encoding="utf-8") as f:
            for r, rc in zip(res["rows"], reach):
                f.write(json.dumps({**r, "reach": rc}, ensure_ascii=False) + "\n")
    print(json.dumps(res["report"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
