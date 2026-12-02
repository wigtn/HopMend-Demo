"""FR-04 candidate detectors that use no gold (PRD r5 §3). $0, no LLM.

D-K2 (merge candidates, for repair R1): node pairs whose names say they may be the same thing, kept only if they
  pass identity rules. Name rules (precision first; a bare "one name contains the other" rule was too loose on dev,
  e.g. university of miami / university of miami law school):
    SAME_KEY      equal after folding (case, accents, articles, punctuation, a trailing qualifier)
    APPOSITION    a name equals the head part, or a title part, of a comma-separated name (2+ words):
                  John Wallop, Viscount Lymington; a regnal name alone (Henry II) needs a shared passage
    TITLE         equal after dropping leading titles (king, saint, sir, duke, president ...): King James II / James II
    SURNAME       a one-word name (4+ letters) is the last word of a 2-3 word name of a person node (letters
                  only, no function words) and the two nodes share a passage; only graphs with node types
    TITLE needs two words or more after the titles are dropped.
  Identity rules (any one rejects; PRD §2, from the wiki experiment): different trailing qualifiers
  ("(1932 film)" vs "(Unreleased Film)") or a qualifier on one side only, different generation markers (Jr / Sr / II / 1st ...), or numbers in
  one name that the other lacks.
D-K5 (relation candidates, for repair R2): node pairs with no edge between them anywhere in the graph that
    SENTENCE      are named in the same sentence of a passage they were both extracted from, or
    ANCHOR        include the passage's title entity (the anchor; Wikipedia passages refer to it by pronoun)
                  and another node extracted from that passage.
Both detectors are judged against the auditor's gold-based causes on dev (recall of K2 bridges and K5 hops) and,
for precision, by the P3 human labels.
"""
from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations

from edgeprobation.hopmend.audit import fold

QUAL = re.compile(r"\(([^)]*)\)\s*$")
GEN = {"jr", "sr", "junior", "senior", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x",
       "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "10th"}
SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def _quals(node) -> set[str]:
    out = set()
    for s in [node.name] + list(node.forms or ()):
        m = QUAL.search(s or "")
        if m:
            out.add(fold(m.group(1)))
    return out


def _names(node) -> set[str]:
    return {x for x in {fold(node.name)} | {fold(f) for f in (node.forms or ())} if x}


def identity_reject(a, b) -> str | None:
    qa, qb = _quals(a), _quals(b)
    if qa and qb and not (qa & qb):
        return "qualifier"
    if bool(qa) != bool(qb):          # Flash Gordon / Flash Gordon (disambiguation), X / X (1947 film)
        return "qualifier_one_side"
    ta = set(" ".join(_names(a)).split())
    tb = set(" ".join(_names(b)).split())
    if (ta & GEN) != (tb & GEN):
        return "generation"
    da = {t for t in ta if t.isdigit()}
    db = {t for t in tb if t.isdigit()}
    if da != db and (da or db):
        return "number"
    return None


TITLES = {"king", "queen", "saint", "st", "sir", "dame", "lord", "lady", "prince", "princess", "duke", "duchess",
          "count", "countess", "emperor", "empress", "pope", "president", "general", "dr", "mr", "mrs", "emir", "sultan",
          "earl", "viscount", "baron", "baroness", "marquess", "graf", "landgrave", "margrave", "archduke", "bishop"}
ORDINAL = re.compile(r"^\d+(st|nd|rd|th) ")
REGNAL = re.compile(r"^[a-z]+ (i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)$")
FUNCTION = {"of", "the", "in", "on", "at", "for", "and", "to", "from", "by", "with", "a", "an"}


def _strip_titles(nm: str) -> str:
    w = nm.split()
    while len(w) > 1 and w[0] in TITLES:
        w = w[1:]
    return " ".join(w)


def k2_candidates(g, max_block: int = 200) -> list[dict]:
    names = {nid: _names(n) for nid, n in g.nodes.items()}
    raw = {nid: [n.name] + list(n.forms or ()) for nid, n in g.nodes.items()}
    by_key, by_title, by_part, last = defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set)
    for nid, ns in names.items():
        for nm in ns:
            by_key[nm].add(nid)
            by_title[_strip_titles(nm)].add(nid)
            w = nm.split()
            if 2 <= len(w) <= 3 and all(t.isalpha() for t in w) and not (set(w) & FUNCTION) and len(w[-1]) >= 4:
                last[w[-1]].add(nid)
        for r in raw[nid]:
            parts = [fold(x) for x in (r or "").split(",")]
            if len(parts) > 1:
                # the head name, or a later part that is a title (6th Duke of Portland); not a place
                # qualifier such as "Pequannock Township, New Jersey" -> "new jersey"
                for k, part in enumerate(parts):
                    if len(part.split()) >= 2 and (k == 0 or ORDINAL.match(part) or part.split()[0] in TITLES):
                        by_part[part].add(nid)
    pairs = {}

    def add(ids_a, ids_b, rule):
        if len(ids_a) * len(ids_b) > max_block * max_block:
            return
        for x in ids_a:
            for y in ids_b:
                if x != y:
                    pairs.setdefault(tuple(sorted((x, y))), rule)

    for nm, ids in by_key.items():
        if len(ids) > 1:
            add(ids, ids, "SAME_KEY")
    for nm, ids in by_part.items():
        if nm in by_key:
            if REGNAL.match(nm):          # Henry II alone names many people: needs a shared passage
                for x in by_key[nm]:
                    for y in ids:
                        if x != y and g.nodes[x].passages & g.nodes[y].passages:
                            pairs.setdefault(tuple(sorted((x, y))), "APPOSITION")
            else:
                add(by_key[nm], ids, "APPOSITION")
    for nm, ids in by_title.items():
        if len(ids) > 1 and len(nm.split()) >= 2:      # lord north / the north is not a title variant
            add(ids, ids, "TITLE")
    for nm, ids in by_key.items():
        if len(nm.split()) == 1 and nm.isalpha() and len(nm) >= 4 and nm in last:
            for x in ids:
                for y in last[nm]:
                    # needs node types: HippoRAG phrase nodes have none (glass / reinforced glass)
                    if (g.nodes[y].type or "").lower() != "person":
                        continue
                    if x != y and g.nodes[x].passages & g.nodes[y].passages:
                        pairs.setdefault(tuple(sorted((x, y))), "SURNAME")
    return [{"x": x, "y": y, "rule": rule, "rejected": identity_reject(g.nodes[x], g.nodes[y])}
            for (x, y), rule in sorted(pairs.items())]


ABBR = re.compile(r"(?:\b(?:St|Mr|Mrs|Ms|Dr|Jr|Sr|No|Co|Inc|Ltd|Mt|vs|Gen|Col|Lt|Capt|Rev|Prof|Ft|Jan|Feb|Mar|Apr|Aug|Sept|Sep|Oct|Nov|Dec)"
                  r"|\b[A-Z]|\b(?:[A-Z]\.)+[A-Z])\.$")


def sentences(text: str) -> list[str]:
    out = []
    for seg in SENT.split(text or ""):
        if out and ABBR.search(out[-1]):
            out[-1] = out[-1] + " " + seg
        else:
            out.append(seg)
    return out


def k5_candidates(g, passage_text: dict[str, str], passage_title: dict[str, str] | None = None) -> list[dict]:
    out = []
    for p, nids in g.passage_nodes.items():
        text = passage_text.get(p, "")
        if not text or len(nids) < 2:
            continue
        sents = sentences(text)
        forms = g.passage_forms.get(p, {})
        where = {}
        for nid in nids:
            fs = [f for f in (forms.get(nid) or {g.nodes[nid].name}) if f and len(f) >= 2]
            hit = {i for i, s in enumerate(sents) for f in fs if f.casefold() in s.casefold()}
            if hit:
                where[nid] = hit
        title = fold((passage_title or {}).get(p, ""))
        anchors = {n for n in nids if title and title in _names(g.nodes[n])}
        seen = set()
        for x, y in combinations(sorted(nids), 2):
            if y in g.neighbors(x):
                continue
            both = where.get(x, set()) & where.get(y, set())
            rule = "SENTENCE" if both else ("ANCHOR" if {x, y} & anchors else None)
            if rule and (x, y) not in seen:
                seen.add((x, y))
                out.append({"passage": p, "sentence": min(both) if both else None, "x": x, "y": y, "rule": rule})
    return out


def recall_on_dev(rows: list[dict], k2: list[dict], k5: list[dict]) -> dict:
    """Recall of the detectors against the auditor's gold-based K2 bridges and K5 hops (dev)."""
    k2set = {(c["x"], c["y"]) for c in k2 if not c["rejected"]} | {(c["y"], c["x"]) for c in k2 if not c["rejected"]}
    k5set = {(c["x"], c["y"]) for c in k5} | {(c["y"], c["x"]) for c in k5}
    k5_hops = k5_hit = k2_br = k2_hit = 0
    for r in rows:
        if r.get("status") != "ok":
            continue
        hops = {h["id"]: h for h in r["hops"]}
        for h in r["hops"]:
            if h["tags"] == ["K5"]:
                k5_hops += 1
                k5_hit += any((a, b) in k5set for a in h["a_nodes"] for b in h["b_nodes"])
        for b in r["bridges"]:
            if b["state"] == "K2":
                k2_br += 1
                L, R = hops[b["left"]], hops[b["right"]]
                k2_hit += any((x, y) in k2set for x in L.get("used_b", ()) for y in R.get("used_a", ()))
    return {"k5_hops": k5_hops, "k5_found": k5_hit, "k2_bridges": k2_br, "k2_found": k2_hit}
