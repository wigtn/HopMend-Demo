"""Reader (iv): passage BM25 without a graph (prereg addendum 8, FR-07 iv). $0.

Okapi BM25 with k1 = 1.2 and b = 0.75 (fixed in addendum 8). Fixed here, before any final-split run:
  - a passage is indexed as "title text"
  - tokens are lowercase runs of [a-z0-9] after casefolding (no stemming, no stopword list)
  - idf = ln((N - df + 0.5) / (df + 0.5) + 1); ties are broken by passage id so rankings are deterministic
Per question it records the top 10, support recall@2/@5 (the metric of PRD §1.2) and whether every answer
passage is in the top 5 (the primary success of readers (i) and (iv)).
BM25 does not read the graph, so its numbers must be identical across repair conditions (addendum 8, P5).
"""
from __future__ import annotations

import heapq
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

K1, B = 1.2, 0.75
TOKEN = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    return TOKEN.findall((text or "").casefold())


class BM25:
    def __init__(self, passages: dict[str, str], k1: float = K1, b: float = B):
        self.k1, self.b = k1, b
        self.ids = sorted(passages)
        self.len = {}
        self.post: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for pid in self.ids:
            tf = Counter(tokens(passages[pid]))
            self.len[pid] = sum(tf.values())
            for t, c in tf.items():
                self.post[t].append((pid, c))
        self.n = len(self.ids)
        self.avg = sum(self.len.values()) / self.n if self.n else 0.0
        self.idf = {t: math.log((self.n - len(p) + 0.5) / (len(p) + 0.5) + 1) for t, p in self.post.items()}

    def scores(self, query: str) -> dict[str, float]:
        s: dict[str, float] = defaultdict(float)
        for t in tokens(query):          # repeated query terms count again, as in the standard formula
            for pid, tf in self.post.get(t, ()):
                denom = tf + self.k1 * (1 - self.b + self.b * self.len[pid] / self.avg)
                s[pid] += self.idf[t] * tf * (self.k1 + 1) / denom
        return s

    def top(self, query: str, k: int = 10) -> list[str]:
        s = self.scores(query)
        return [pid for _, pid in heapq.nsmallest(k, ((-v, pid) for pid, v in s.items()))]


def evaluate(chains: list[dict], passages: dict[str, str], k: int = 10) -> tuple[list[dict], dict]:
    idx = BM25(passages)
    rows = []
    for c in chains:
        top = idx.top(c["question"], k)
        sup = set(c["support"])
        rows.append({"qid": c["qid"], "top": top,
                     "r2": len(sup & set(top[:2])) / len(sup) if sup else None,
                     "r5": len(sup & set(top[:5])) / len(sup) if sup else None,
                     "answer_in_top5": set(c["answer_passages"]) <= set(top[:5]) if c["answer_passages"] else None})
    defined = [r for r in rows if r["r5"] is not None]
    summ = {"questions": len(rows), "defined": len(defined),
            "recall@2": round(100 * sum(r["r2"] for r in defined) / len(defined), 2) if defined else None,
            "recall@5": round(100 * sum(r["r5"] for r in defined) / len(defined), 2) if defined else None,
            "answer_passages_in_top5": sum(1 for r in rows if r["answer_in_top5"]),
            "params": {"k1": K1, "b": B, "passages": len(passages)}}
    return rows, summ


def load_passages(path: Path) -> dict[str, str]:
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                p = json.loads(line)
                out[p["passage_id"]] = f"{p.get('title', '')} {p.get('text', '')}"
    return out


if __name__ == "__main__":
    import argparse
    from edgeprobation.hopmend import chains as CH
    ap = argparse.ArgumentParser(description="Run reader (iv) BM25 on one judgment set and split.")
    ap.add_argument("data_root")
    ap.add_argument("--dataset", choices=["musique", "2wiki"], required=True)
    ap.add_argument("--split", default="dev")
    ap.add_argument("--evidences", default="docs/evidence/hopmend-chains-20261103/2wiki-evidences.jsonl")
    ap.add_argument("--manifest", default="docs/evidence/t6-v3-official-20261103/manifest.json")
    ap.add_argument("--out", help="write per-question rows as jsonl")
    a = ap.parse_args()
    if a.split == "final":
        raise SystemExit("final-split runs go through the frozen run plan (RE-324), not this development CLI")
    ch = CH.musique_chains(a.data_root, a.split) if a.dataset == "musique" else \
        CH.twowiki_chains(a.data_root, a.evidences, a.manifest, a.split)
    rows, summ = evaluate(ch, load_passages(Path(a.data_root) / a.dataset / "passages.jsonl"))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    print(json.dumps({"dataset": a.dataset, "split": a.split, **summ}, indent=1))
