"""Reader (i) PPR search: score the rankings written by tools/hipporag2/run_h2_t6.py (prereg addenda 8 and 9-1). $0.

The runner reports support recall@2/@5 only. The primary success of reader (i) is the one reader (iv) BM25 uses
(bm25.evaluate): every answer passage of the chain (chains.py ``answer_passages``) is in the top 5. Rows carry the
same keys as BM25 rows, so the two readers are compared question by question.

Seed stability (addendum 9-1): two runs of one condition with different PYTHONHASHSEED are compared on the ranking
alone (no gold): same top-5 order, same top-5 set, same top-10 order.
"""
from __future__ import annotations

import json
from pathlib import Path


def read_rankings(run_dir: str | Path) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    with open(Path(run_dir) / "rankings.jsonl", encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            r = json.loads(line)
            if r["qid"] in rows:
                raise ValueError(f"rankings.jsonl:{n}: duplicate qid {r['qid']}")
            rows[r["qid"]] = list(r["top"])
    return rows


def score(chains: list[dict], rankings: dict[str, list[str]]) -> tuple[list[dict], dict]:
    """Per-question rows in the BM25 row format. A chain without a ranking is listed as missing, never scored 0."""
    rows, missing = [], []
    for c in chains:
        top = rankings.get(c["qid"])
        if top is None:
            missing.append(c["qid"])
            continue
        sup = set(c["support"])
        rows.append({"qid": c["qid"], "top": top[:10], "chain_status": c["status"],
                     "r2": len(sup & set(top[:2])) / len(sup) if sup else None,
                     "r5": len(sup & set(top[:5])) / len(sup) if sup else None,
                     "answer_in_top5": set(c["answer_passages"]) <= set(top[:5]) if c["answer_passages"] else None})
    defined = [r for r in rows if r["r5"] is not None]
    success = [r for r in rows if r["answer_in_top5"] is not None]
    summ = {"questions": len(chains), "scored": len(rows), "missing_rankings": missing, "valid": not missing,
            "recall@2": round(100 * sum(r["r2"] for r in defined) / len(defined), 2) if defined else None,
            "recall@5": round(100 * sum(r["r5"] for r in defined) / len(defined), 2) if defined else None,
            "answer_passages_in_top5": sum(1 for r in success if r["answer_in_top5"]),
            "answer_defined": len(success)}
    return rows, summ


def stability(a: dict[str, list[str]], b: dict[str, list[str]], qids: list[str] | None = None) -> dict:
    """Ranking-only comparison of two runs (no gold is read)."""
    keys = sorted(set(a) & set(b)) if qids is None else [q for q in qids if q in a and q in b]
    diff5 = [q for q in keys if a[q][:5] != b[q][:5]]
    return {"questions": len(keys),
            "only_in_one_run": len((set(a) ^ set(b)) if qids is None else
                                   {q for q in qids if (q in a) != (q in b)}),
            "same_top5_order": len(keys) - len(diff5),
            "same_top5_set": sum(1 for q in keys if set(a[q][:5]) == set(b[q][:5])),
            "same_top10_order": sum(1 for q in keys if a[q][:10] == b[q][:10]),
            "top5_order_differs": diff5}


if __name__ == "__main__":
    import argparse
    from edgeprobation.hopmend import chains as CH
    ap = argparse.ArgumentParser(description="Score reader (i) PPR rankings on one judgment set (dev only).")
    ap.add_argument("data_root")
    ap.add_argument("run_dir", help="runner output directory with rankings.jsonl")
    ap.add_argument("--dataset", choices=["musique", "2wiki"], required=True)
    ap.add_argument("--split", default="dev")
    ap.add_argument("--compare", help="second run of the same condition (other hash seed): ranking stability")
    ap.add_argument("--evidences", default="docs/evidence/hopmend-chains-20261103/2wiki-evidences.jsonl")
    ap.add_argument("--manifest", default="docs/evidence/t6-v3-official-20261103/manifest.json")
    a = ap.parse_args()
    if a.split != "dev":
        raise SystemExit("final-split scoring goes through the frozen run plan (RE-324), not this development CLI")
    ch = CH.musique_chains(a.data_root, a.split) if a.dataset == "musique" else \
        CH.twowiki_chains(a.data_root, a.evidences, a.manifest, a.split)
    # judgment B leaves out the questions whose support passages LightRAG never processed (addendum 8); the
    # runner input (addendum 9-3) has no ranking for them, so they are counted here instead of scored as missing
    not_in_set = [c["qid"] for c in ch if c.get("excluded_reason") == "support_not_processed"]
    ch = [c for c in ch if c.get("excluded_reason") != "support_not_processed"]
    rk = read_rankings(a.run_dir)
    _, summ = score(ch, rk)
    out = {"dataset": a.dataset, "split": a.split, "not_in_judgment_set": len(not_in_set), **summ}
    if a.compare:
        st = stability(rk, read_rankings(a.compare), [c["qid"] for c in ch])
        _, summ2 = score(ch, read_rankings(a.compare))
        out["compare"] = {"run": a.compare, **{k: summ2[k] for k in ("recall@2", "recall@5", "answer_passages_in_top5")},
                          "stability": {k: v for k, v in st.items() if k != "top5_order_differs"}}
    print(json.dumps(out, indent=1))
