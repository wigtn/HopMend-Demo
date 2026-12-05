# Changelog

## Unreleased

### Changed

- **`hopmend analyze`/UI now use the same membership rule and scorer v2 as the audit CLI; no change to reported results.**
  - Membership. A node belongs to the passages the graph loader read for it. For LightRAG that is the node's `file_path`, with a
    truncated list completed from `kv_store_entity_chunks.json`. Before, the screen side (`hopmend analyze`, the repair service, the
    sample export) rebuilt membership from the ends of the relations in each passage. That missed a LightRAG node that a passage names
    but no relation from that passage touches, so the scorer called that end "entity not extracted". It also counted a node that is
    listed in a passage only through a relation.
  - The graph view gains two optional node fields: `relation_only_passage_ids` (passages a node is listed in only for a relation's
    mentions; not counted as membership) and `type` (the loader's entity type; the scorer's person rule reads it). Samples written
    before this change load unchanged and count every listed passage. After a merge or a relink, a passage belongs to the node that the
    node's name mention in it is assigned to now.
  - Scorer. The screen side scores through the same entry point as the audit CLI (`audit.Judge`) with scorer v2
    (`audit.WORKBENCH_SCORER`). Passages with no extraction get K10 there too. The reported HippoRAG 2 results are scorer v1. On the
    shipped HippoRAG 2 samples v1 and v2 give the same verdicts; v2 rows only add the `scorer_version` field. On the 83-chain
    HippoRAG 2 development sub-graph used for the cost table, one chain's causes differ: v2 aligns a name variant ("Matthew Webb" with
    the node "matthew leslie webb") that v1 marks K0. The chain stays broken.
  - LightRAG truncation marks. `...truncated...(KEEP Old)`, `(FIFO)`, `(KEEP n/N)` and `(FIFO n/N)` are recognised. Any other token
    holding `...truncated...` is dropped with a warning (`counts.unknown_truncation_marks`) and is never read as a passage id.
- `state_adapter.state_from_graph` builds its node index once. It used to search the node list for every relation, which took more
  than ten minutes on a 90,000-node graph. The result is unchanged.

### Equivalence evidence

| Check | Result |
|---|---|
| MuSiQue LightRAG build of the reported results, dev (100 chains) | rows of the screen side and the audit CLI identical, 100/100 |
| Same build, final (900 chains, 784 scorable) | rows identical 900/900; rows SHA-256 `a68bcf94…` on both sides, equal to the committed rows; 229 connected, 555 broken |
| Same build, the 101 development hops that people checked | the screen-side scorer reproduces, hop by hop, the scorer judgments the people were compared with; agreement stays 88/101 and the scorer-side link recall 413/434 |
| Shipped MuSiQue HippoRAG 2 development sample | exported again with this code: `chains.jsonl`, `graph-view.json` and `mapping.json` byte-identical to `samples/musique-dev/sample` |
| A separate 47-chain LightRAG graph over a software documentation corpus (unreviewed silver chains, used only to check that both paths give identical rows) | rows identical chain by chain; 10 connected, 37 broken (the old screen path gave 9 and 38) |

Cost (same machine as the paper's Table 2, same measurement sample, two runs each, alternating, other processes running): time to the
first verdict 6.9 and 7.2 s (5def600: 7.9 and 7.1 s); apply p50/p95 701/782 and 677/743 ms (701/803 and 653/721 ms); revert 648/702 and
629/676 ms (657/735 and 606/679 ms); restart check of 154 events 4.9 and 4.7 s (5.1 and 5.4 s); peak memory 163.4 and 164.0 MiB (158.9 and
159.7 MiB). All runs return to the base state after every revert.

The tests are in `tests/test_hopmend_path_parity.py`. The checks on real data run when the data is present (see the module docstring).
