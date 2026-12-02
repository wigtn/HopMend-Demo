"""Gold hops and chains for the HopMend judgment sets (prereg addendum 8, "hop과 사슬"). $0.

A chain is one question. Each hop says: in these support passages, gold entity A leads to gold entity B.
Bridges join two hops that share an entity (B of the left hop is A of the right hop).

Judgment A (MuSiQue): hop i comes from sub-question i and its single support passage; B is answer i.
  - A is the answer of every hop the sub-question refers to (#k). A sub-question with two references gives one
    hop per reference (ids h3a, h3b).
  - A sub-question without a reference does not name its start entity in MuSiQue. Rule fixed on dev before P1
    sampling: (1) "X >> relation" gives A = X; (2) otherwise the longest question entity from HippoRAG's question
    NER (run-hippo/qner.jsonl) that occurs in the sub-question; (3) otherwise A is undefined.
Judgment B (2Wiki): hops are the original evidence triples (subject, relation, object) joined by question id
  (RE-227 option a). The hop passage is the support passage whose title names the subject; if none does, the
  hop uses all support passages and is flagged. Comparison questions have no chain and are excluded from
  connectivity; questions whose support passages the LightRAG build never processed are excluded (90 questions).

Every chain carries a status; excluded chains stay in the output with their reason (never silently dropped).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REF = re.compile(r"#(\d+)")
PAREN = re.compile(r"\s*\([^)]*\)\s*$")


def rd(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def norm(s: str | None) -> str:
    """Comparison key for entity strings: casefold, drop a trailing parenthetical, collapse spaces."""
    s = PAREN.sub("", (s or "")).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", s).split())


def musique_start_entity(subq: str, qner: list[str]) -> tuple[str | None, str | None]:
    if ">>" in subq:
        a = subq.split(">>")[0].strip()
        return (a or None), ("gtgt" if a else None)
    low = subq.casefold()
    found = [e for e in qner if e and e.casefold() in low]
    if found:
        return max(found, key=len), "qner"
    return None, None


def musique_chains(root: Path, split: str | None = None) -> list[dict]:
    m = Path(root) / "musique"
    qner = {r["qid"]: r["entities"] for r in rd(m / "run-hippo" / "qner.jsonl")}
    out = []
    for q in rd(m / "questions.jsonl"):
        if split and q["split"] != split:
            continue
        hops, bridges, ids_of = [], [], {}
        for i, h in enumerate(q["chain"], 1):
            refs = list(dict.fromkeys(int(k) for k in REF.findall(h["q"])))
            base = {"b": h["answer"], "passages": [h["support"]], "subq": h["q"], "index": i}
            if refs:
                ids = [f"h{i}"] if len(refs) == 1 else [f"h{i}{chr(97 + j)}" for j in range(len(refs))]
                for hid, k in zip(ids, refs):
                    if not 1 <= k < i:
                        hops.append({"id": hid, "a": None, "a_source": f"bad_ref#{k}", **base})
                        continue
                    hops.append({"id": hid, "a": q["chain"][k - 1]["answer"], "a_source": f"ref#{k}", **base})
                    for left in ids_of.get(k, []):
                        bridges.append({"left": left, "right": hid, "entity": q["chain"][k - 1]["answer"]})
            else:
                ids = [f"h{i}"]
                a, src = musique_start_entity(h["q"], qner.get(q["qid"], []))
                hops.append({"id": ids[0], "a": a, "a_source": src, **base})
            ids_of[i] = ids
        undefined = [h["id"] for h in hops if not h["a"]]
        out.append({"qid": q["qid"], "dataset": "musique", "split": q["split"], "type": q["type"],
                    "question": q["question"], "answer": q["answer"], "hops": hops, "bridges": bridges,
                    "answer_passages": [q["chain"][-1]["support"]], "support": q["support"],
                    "status": "excluded" if undefined else "ok",
                    "excluded_reason": "start_entity_undefined" if undefined else None,
                    "undefined_hops": undefined})
    return out


def load_dev2_qids(path: Path | str | None) -> set[str] | None:
    """Question ids of the second 2Wiki development set (PRG-12, docs/prg12-2wiki-hippo-20261128.md), or None."""
    if not path:
        return None
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    qids = doc["dev2_qids"]
    if len(set(qids)) != len(qids) or len(qids) != doc["counts"]["moved_to_dev2"]:
        raise ValueError("the dev2 list is not consistent with its own counts")
    return set(qids)


def twowiki_chains(root: Path, evidences_path: Path, manifest_path: Path | None = None,
                   split: str | None = None, dev2_qids: set[str] | None = None) -> list[dict]:
    """``dev2_qids``: questions moved from final to a second development set. Their split is reported as "dev2", so that
    ``split="dev2"`` selects them and ``split="final"`` leaves them out. Every id must be a final question of the file."""
    w = Path(root) / "2wiki"
    titles = {p["passage_id"]: p.get("title", "") for p in rd(w / "passages.jsonl")}
    ev = {r["qid"]: r for r in rd(evidences_path)}
    unprocessed = set()
    if manifest_path:
        man = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        unprocessed = set(man["judgment_b"]["support_coverage"]["questions_with_unprocessed_support_qids"])
    out = []
    questions = rd(w / "questions.jsonl")
    if dev2_qids is not None:
        final = {q["qid"] for q in questions if q["split"] == "final"}
        if not dev2_qids <= final:
            raise ValueError("a dev2 question id is not a final question of this file")
        questions = [{**q, "split": "dev2"} if q["qid"] in dev2_qids else q for q in questions]
    for q in questions:
        if split and q["split"] != split:
            continue
        e = ev.get(q["qid"])
        by_title = {}
        for pid in q["support"]:
            by_title.setdefault(norm(titles.get(pid, "")), []).append(pid)
        hops, flags = [], []
        for i, (s, r, o) in enumerate((e or {}).get("evidences", []), 1):
            pids = by_title.get(norm(s))
            if not pids:   # evidence names are often variants of the title (Siemowit IV / Siemowit IV, Duke of Masovia)
                st = set(norm(s).split())
                score = {pid: len(st & set(norm(titles.get(pid, "")).split())) / max(1, len(st | set(norm(titles.get(pid, "")).split())))
                         for pid in q["support"]}
                best = max(score.values(), default=0)
                pids = sorted(pid for pid, v in score.items() if v == best) if best > 0 else []
                flags.append(f"h{i}:title_overlap" if pids else f"h{i}:passage_fallback")
                pids = pids or list(q["support"])
            hops.append({"id": f"h{i}", "a": s, "b": o, "rel": r, "passages": pids, "a_source": "evidence", "index": i})
        if q["type"] in ("compositional", "inference"):
            # built as a linear chain: the object of hop i is the subject of hop i+1, even when the two
            # evidence names differ (Marie of Burgundy / Mary of Burgundy, Duchess of Cleves)
            pairs = list(zip(hops, hops[1:]))
        else:
            pairs = [(x, y) for x in hops for y in hops if x is not y and norm(x["b"]) and norm(x["b"]) == norm(y["a"])]
        bridges = [{"left": x["id"], "right": y["id"], "entity": x["b"]} for x, y in pairs]
        for x, y in pairs:
            if norm(x["b"]) != norm(y["a"]):
                y.setdefault("a_aliases", []).append(x["b"])
                x.setdefault("b_aliases", []).append(y["a"])
                flags.append(f"{y['id']}:bridge_name_variant")
        ans = norm(q["answer"])
        ans_hops = [h for h in hops if norm(h["b"]) == ans]
        if q["type"] in ("compositional", "inference") and ans_hops:
            answer_passages = sorted({p for h in ans_hops for p in h["passages"]})
        else:
            answer_passages = list(q["support"])
        if e is None:
            status, reason = "excluded", "no_evidences"
        elif q["qid"] in unprocessed:
            status, reason = "excluded", "support_not_processed"
        elif q["type"] == "comparison":
            status, reason = "excluded", "comparison"
        else:
            status, reason = "ok", None
        out.append({"qid": q["qid"], "dataset": "2wiki", "split": q["split"], "type": q["type"],
                    "question": q["question"], "answer": q["answer"], "hops": hops, "bridges": bridges,
                    "answer_passages": answer_passages, "support": q["support"], "status": status,
                    "excluded_reason": reason, "flags": flags})
    return out


def summary(chains: list[dict]) -> dict:
    from collections import Counter
    ok = [c for c in chains if c["status"] == "ok"]
    return {"chains": len(chains), "ok": len(ok),
            "excluded": dict(Counter(c["excluded_reason"] for c in chains if c["status"] != "ok")),
            "hops_in_ok_chains": sum(len(c["hops"]) for c in ok),
            "bridges_in_ok_chains": sum(len(c["bridges"]) for c in ok),
            "a_source": dict(Counter(h["a_source"] for c in chains for h in c["hops"])),
            "flags": dict(Counter(f.split(":")[1] for c in chains for f in c.get("flags", []))),
            "ok_chains_without_bridge": sum(1 for c in ok if not c["bridges"])}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Build gold chains and print a summary (dev by default).")
    ap.add_argument("data_root", help="data/loop/t6-v3-official")
    ap.add_argument("--split", default="dev")
    ap.add_argument("--evidences", default="docs/evidence/hopmend-chains-20261103/2wiki-evidences.jsonl")
    ap.add_argument("--manifest", default="docs/evidence/t6-v3-official-20261103/manifest.json")
    ap.add_argument("--out", help="write chains as jsonl under this directory")
    a = ap.parse_args()
    split = None if a.split == "all" else a.split
    res = {"musique": musique_chains(a.data_root, split),
           "2wiki": twowiki_chains(a.data_root, a.evidences, a.manifest, split)}
    if a.out:
        Path(a.out).mkdir(parents=True, exist_ok=True)
        for k, v in res.items():
            with open(Path(a.out) / f"chains-{k}-{a.split}.jsonl", "w", encoding="utf-8") as f:
                for c in v:
                    f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(json.dumps({k: summary(v) for k, v in res.items()}, ensure_ascii=False, indent=1))
