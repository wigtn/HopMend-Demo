# HopMend architecture

This page is the long form of the two architecture figures of the paper: the overall architecture and the two core modules (the repair transaction and the cause scorer). The diagrams below are written in Mermaid, so they are rebuilt from this text wherever the page is rendered. Every box names the code that implements it. Nothing is drawn that the code does not do, and what is implemented but was not evaluated is marked as such.

Paths are relative to the repository root. `hopmend/` stands for `src/edgeprobation/hopmend/` and `loop/` for `src/edgeprobation/loop/`.

## 1. Overall architecture

```mermaid
flowchart TD
  subgraph IN["Input: output of a graph generator"]
    I1["HippoRAG 2 OpenIE row file"]
    I2["LightRAG working directory"]
  end
  I1 --> L["Loaders<br/>graph.load_hippo, graph.load_lightrag"]
  I2 --> L
  L --> G["Normalized graph view<br/>graph.Graph: nodes, edges, per-passage nodes and surface forms"]

  subgraph GOLD["(i) With gold chains: batch research pipeline"]
    C["Gold chains and hops<br/>chains.py"] --> A["Cause scorer<br/>audit.Auditor"]
    A --> R["Reach by navigation mode<br/>reach.py"]
    R --> X["Sample export<br/>(research repository only)"]
  end
  G --> A

  subgraph NOGOLD["(ii) Without gold: hopmend diagnose"]
    D1["Buried-name rule<br/>diagnose.d1_buried"] --> T["Review order, not validated<br/>triage.py"]
    D2["Missing-relation detector<br/>detect.k5_candidates"] --> T
    T --> REP["Candidate report: JSON, text, HTML<br/>diagnose.build_report"]
  end
  G --> D1
  G --> D2

  subgraph SYS["HopMend cache-mode server: 127.0.0.1, no network, no API key (serve.py, api.py)"]
    S["Sample: contract files<br/>contracts.load_sample"] --> ST["Graph state<br/>state_adapter, loop.state"]
    ST --> E["Chain verdicts recomputed on the current state<br/>repair_service.Evaluator"]
    S --> P["Proposals in the sample:<br/>add relation, merge (not evaluated)"]
    P --> PV["Sealed preview, preview_hash<br/>TX.preview"]
    PV --> OK["Operator approves each proposal;<br/>no automatic path"]
    OK --> TX["Transaction engine, atomic publish<br/>TX.commit, RepairService._publish"]
    TX --> EV["Event record with state hashes<br/>before and after: op-NNN/"]
    EV --> RV["Revert one event or one edit<br/>TX.commit_revert"]
    TX --> ST
    RV --> ST
    API["HTTP API on the loopback interface<br/>api.create_app"]
    E --> API
    PV <--> API
    TX <--> API
    RV <--> API
    API --> UI["Screens: chain list, chain (sub-graph, proposals),<br/>path view, event history, diagnose"]
  end
  X --> S
  SYN["Synthetic sample<br/>sample_fixture.build"] -.-> S
  REP --> UI

  OUT["Research measurement only, not part of the system:<br/>PPR retriever, path-following agent, BM25 baseline"]
  G -.-> OUT
```

The figure in the paper is a reduced version of this diagram. It carries no code names and leaves out or merges these boxes: the construction of gold chains and hops (the lane title stands for it), the HTTP API, the builder of the synthetic sample and the sample check, and the sub-graph and proposal parts of the chain screen. It draws the two candidate rules as one box, the graph state and the recomputed verdicts as one box, and the sample export as a label on an arrow. It adds one data box, the chain reports that the batch analysis writes.

### Components

| Component | Code | What it does |
|---|---|---|
| Loaders | `hopmend/graph.py`: `load_hippo`, `load_lightrag` | Read the output of a generator into one `Graph`. Two input forms are read (section 2). |
| Graph view | `hopmend/graph.py`: `Graph`, `Node`, `Edge` | Nodes with surface forms, edges with the passages that state them, and the nodes of each passage. |
| Gold chains and hops | `hopmend/chains.py`: `musique_chains`, `twowiki_chains` | Turn a multi-hop question with its supporting passages into a chain of hops (entity A, entity B, passages) and the bridges between hops. Needs a benchmark with gold chains; not part of the install package. |
| Cause scorer | `hopmend/audit.py`: `Auditor` | For every hop, the state of both ends and the causes of a break; for every chain, whether it is connected and its primary cause (section 4). Rule-based, no model. |
| Reach | `hopmend/reach.py`: `chain_reach` | Whether a chain can be followed under four navigation modes, from strict (directed edges) to lenient (the names can be found somewhere in the graph). |
| Sample export | research repository only | Writes a sample (contract files) from research output. This repository ships the synthetic sample builder and `hopmend analyze` (next row) instead. |
| `hopmend analyze` | `hopmend/analyze.py`: `build`; `hopmend/analyze_example.py`: `write` | Makes a sample from a user's own files: a graph in one of the two input forms, its passages, chains the user wrote down (question, ordered hops with start entity, answer entity and evidence passages) and, optionally, repairs the user wants to try. It reads only the named files, calls no model, proposes no repair and never writes to the graph files. The sample says `source: user-sample`, so the screens do not present it as a research sample or as the synthetic one. The cause scorer was checked against people on three of five graph builds; on a user's data its causes are unverified. `hopmend example <dir>` writes invented input for both graph forms. |
| Export of applied repairs | `hopmend/repair_export.py`: `build`; `GET /api/hopmend/export`; `hopmend export-repairs` | One JSON document with every applied repair (relation or merge, evidence passage, node ids of the source graph, state hashes) and a flag on the ones that were reverted. It is what a user takes back to their own pipeline, since the workbench keeps repairs in its operator directory only. |
| Sample and loader | `hopmend/contracts.py`: `load_sample`, `validate`; `hopmend/sample_fixture.py`: `build` | A sample is a folder of contract files with a manifest of hashes and counts. The loader opens only listed files, refuses symlinks and paths that leave the folder, checks hashes, schemas and cross references, and stops at the first problem. |
| Graph state | `hopmend/state_adapter.py`: `state_from_graph`; `loop/state.py`: `State` | The graph of the sample as an editable state: edges with a status, mentions assigned to nodes, and a state hash. |
| Verdicts on the current state | `hopmend/repair_service.py`: `Evaluator`; `hopmend/fixture_audit.py`: `AuditContext` | The screens do not show stored verdicts: each chain is scored again on the current state with the same `Auditor` and `chain_reach`, so a verdict follows every applied or reverted repair. |
| `hopmend diagnose` | `hopmend/diagnose.py`: `run`, `build_report` | Reads one graph with no questions and no answers and writes a candidate report. |
| Buried-name rule | `hopmend/diagnose.py`: `d1_buried`, `d1_evidence` | A node whose name holds another node's name as whole words. Each listed link carries the sentence with the long name and a passage of the linked node. |
| Missing-relation detector | `hopmend/detect.py`: `k5_candidates` | Node pairs with no edge between them that one passage names in the same sentence, or that include the title entity of the passage. Needs passage text. |
| Review order | `hopmend/triage.py`: `score_k5`, `score_d1`, `per_passage_top_k` | A rule-based score that keeps the top candidates per passage. The order has not been validated: on the data it was tried on, it kept no more known hops than random orders did. |
| Repair service | `hopmend/repair_service.py`: `RepairService` | Preview, commit and revert of proposals, the directory lock, durable publishing and fail-closed recovery (section 3). |
| Transaction core | `loop/transaction.py`: `preview`, `commit`, `preview_revert`, `commit_revert` | Validates, seals and inverts edits on a state held in memory. |
| Server and API | `hopmend/serve.py`, `hopmend/api.py` | One process bound to 127.0.0.1 with one worker. Without an operator directory the server is read-only. |
| Screens | `demo/src/hopmend/`: `ChainsList`, `ChainDetail`, `ChainGraph`, `HopPath`, `ProposalCard`, `EventsPage`, `DiagnosePage` | Chain list, chain page with the sub-graph and the proposals, path view, event history, diagnose. |

### Boundaries

- **Not part of the system.** The consumers used in the study to measure how much of the breakage is absorbed (a personalized PageRank retriever, a path-following agent, a BM25 baseline) are measurement code. The server does not import them. `hopmend/ppr.py` and `hopmend/bm25.py` in this tree only score rankings.
- **No proposal generator.** Proposals arrive inside a sample. The package contains no code that asks a model for a repair. With `hopmend analyze` the proposals are the ones the user wrote in a file.
- **No automatic application.** The service accepts only proposals whose gate says human-only, and it applies one proposal per request after an explicit operator action. The `actor` of an event is a string sent with the request; there is no sign-in.
- **Implemented, not evaluated.** The merge repair (relinking mentions to another node) runs through the same transaction path, but its precision was not measured.
- **Not in this repository.** The research sample export, the development samples and the list of private path fragments used by the sample check stay in the research repository. `hopmend analyze` is a separate path for a user's own files and carries none of the research selection rules. It therefore does not pass through the blinding of the study either: it scores whatever graph and chains it is given, and nothing in it tells held-out data from other data. In the study, held-out data was kept away from scoring by the research export and its checks, not by this command. Without that list the check still refuses samples that carry reference-answer or annotation fields by name.

## 2. Data formats

**Graph inputs** (`hopmend diagnose --builder ...`, and the loaders):

| Form | Shape |
|---|---|
| Per-passage row file (`hippo`, `kggen`) | JSON lines, one row per passage: `{"passage_id": ..., "entities": [...], "triples": [[subject, relation, object], ...]}` with normalized names. This is the form of the HippoRAG 2 OpenIE output; any generator's output converted to these rows can be read. `kggen` applies a stricter row check. |
| LightRAG working directory (`lightrag`) | `graph_chunk_entity_relation.graphml` and the key-value store files of a LightRAG run. |
| Passages (optional) | JSON lines with `passage_id`, `text` and optionally `title`. The missing-relation detector reads sentences, so without passages it is reported as `not_run`, never as zero. |

**Sample** (what the server loads): `manifest.json` (run id, hashes, counts, whether the sample is synthetic), `graph-view.json` (nodes, edges, passages), `chains.jsonl` (one chain report per line, with hops and bridges), `proposals.jsonl` (one repair proposal per line, with its edits, targets, evidence and gate), `mapping.json` (view edge to state edge) and optionally `research-summary.json`. The schemas are declared in `hopmend/contracts.py` and described in `docs/contracts/README.md`.

**Candidate report** (what `hopmend diagnose --out` writes): `diagnose-report.json` (per cause: status, count, the listed candidates with their evidence; graph statistics; the limits of the method), `diagnose-summary.txt` and `diagnose-report.html` (one self-contained page, no script).

**Event record** (what the repair service writes under the operator directory): one folder `op-NNN/` per event, numbered without gaps, holding `ledger.json` (the proposal, the edit ids, the state hashes before and after, the preview hash, the actor, the time, COMMIT or REVERT), `audit.jsonl` (the change rows the revert is computed from), `state/` (the full state after the event), `idempotency.json` and `complete.json` (the hash of every file of the event).

## 3. Core module: the repair transaction

A proposal has four states. They are not stored; they are computed from the event record (`RepairService.proposal_status`). A preview is sealed and returned to the caller, and is not stored either.

```mermaid
stateDiagram-v2
  [*] --> PROPOSED
  PROPOSED --> PROPOSED: preview (sealed, not stored)
  PROPOSED --> APPLIED: commit(preview_hash), operator action
  APPLIED --> PARTIALLY_REVERTED: revert_commit, some edits
  APPLIED --> REVERTED: revert_commit, all edits
  PARTIALLY_REVERTED --> REVERTED: revert_commit, remaining edits
  REVERTED --> [*]
```

The figure in the paper shows these states and six invariants without function names or refusal codes, and leaves out the retry rule, the one-proposal-per-request rule and the directory lock.

A proposal that was applied cannot be applied a second time, whether it is still applied, partly reverted or reverted (`BAD_TRANSITION`).

| Invariant | Where it is enforced | Refusal |
|---|---|---|
| A commit applies exactly what its preview sealed. The preview hash covers the state hash before, the edits, the state hash after and the impact snapshot. | `RepairService.commit` builds the preview again on the current state and compares hashes; `loop/transaction.py` `commit` | `STALE_PREVIEW` when the state or the proposal changed (ask for a new preview), `TAMPERED_PREVIEW` when the sealed content does not match |
| Edges outside the declared targets keep their hash. | `loop/transaction.py` `_check_non_targets` | `NON_TARGET_CHANGED` |
| An event is published atomically. | `RepairService._writer` holds a lock on the operator directory; `_publish` writes into a temporary folder, syncs every file and the folder, renames it to `op-NNN` and syncs the parent | `LOCK_TIMEOUT`, `RESULT_UNCERTAIN` |
| After a published event nothing is trusted from memory. | `RepairService._publish_and_reload` reads the state back from disk | further writes are refused if the reload fails |
| A restart verifies the whole record. | `RepairService._load_disk_checked`: numbering 1..n, the files and their hashes, the schema of each ledger, the run id and base state, and the chain of state hashes from event to event | `RECOVERY_FAILED`: the server does not start |
| A revert is computed from the recorded change rows, for a whole event or for some of its edits. | `loop/transaction.py` `_inverse`, `preview_revert`, `commit_revert` | `REVERT_CONFLICT` when a later edit changed the target, `PARTIAL_EVENT` when the chosen edits share a change row with others |
| A retried request does not apply twice. | `RepairService._idem_lookup`: an idempotency key with a fingerprint of the request body, stored inside the event | `IDEMPOTENCY_CONFLICT` |
| Only human-gated proposals are accepted, one per request. | `RepairService._check_proposal_shape`, `_plan` | `BAD_TRANSITION`, `BAD_REQUEST` |

The transaction core knows six operations. HopMend proposals use two of them: `ADD` (a relation is added as an edge) and `RELINK` (a mention moves to another existing node; a merge is a set of these).

## 4. Core module: the cause scorer

The scorer reads gold chains and one graph and decides by string rules only. For one hop:

```mermaid
flowchart TD
  E["State of each end A and B, first rule that holds (Auditor.endpoint)<br/>ALIGNED: a node of the hop passages names the entity<br/>EMBEDDED: the name is only inside a longer node name<br/>PARTIAL: only a node holding part of the name<br/>ABSENT: the name is in the passage text, no node<br/>not in text: the name is not in the passage text"]
  E --> B{"both ends ALIGNED?"}
  B -- no --> TAGS["each end that is not aligned gives a cause:<br/>EMBEDDED: mention boundary error (K4)<br/>PARTIAL: partial alignment (K1u)<br/>ABSENT: entity not extracted (K1a)<br/>not in text: data defect (K0)"]
  B -- yes --> ED{"edge between the aligned nodes?<br/>(direction ignored)"}
  ED -- yes --> OKH["hop connected"]
  ED -- no --> TW{"two-step path through one node<br/>of the same passage? (MuSiQue only)"}
  TW -- yes --> OKH
  TW -- no --> K5["missing relation (K5)"]
```

The figure in the paper gives the end states as a table and the two decisions as a flow; it leaves out the code values, the passage-extraction failure and the undetermined bridge, and states the conditions of the two-step path in its caption.

Then, for the chain (`Auditor.chain`):

- Two connected hops that meet at different nodes give an entity split (`K2`). If either hop is broken, the bridge is undetermined.
- A hop whose passage has no extraction at all also gets a passage-extraction failure (`K10`).
- A chain is connected when every hop is connected and no bridge is split. A broken chain carries the causes of all its hops and bridges, and one primary cause: the first of `K10`, `K0`, `K1a`, `K1u`, `K4`, `K5`, `K2` among them.

The scorer has two versions. `v1` is the registered one. `v2` adds five alignment rules for name variants (a comma-set qualifier, honorifics and nicknames, the part before a comma, particles in the text search, an inserted middle name) and marks its output with `scorer_version`. The codes in brackets are the values the code and the contract files use.

## 5. Where to look next

- Install and run: the top-level `README.md`.
- Contract files of a sample: `docs/contracts/README.md`.
- The dated table that maps every box and arrow of the paper's figures to functions, with the places where the paper's text had to be corrected, is kept in the research repository.
