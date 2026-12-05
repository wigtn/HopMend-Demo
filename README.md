# HopMend

> **Paper version.** The measurements in the NAACL 2027 demo paper were taken at commit `5def600` (tag `naacl2027-submission-v2`). `main` adds later fixes that change no reported result: `hopmend analyze` and the chain screens now use the research scorer's membership rule and scorer v2, so causes on your own LightRAG graph match the audit used in the paper. See [CHANGELOG.md](CHANGELOG.md). To reproduce the paper's Table 2 environment: `git checkout naacl2027-submission-v2`.

```bash
git clone https://github.com/wigtn/HopMend-Demo.git
cd HopMend-Demo
pip install -e '.[demo]'                 # Python 3.11 or newer; no Node needed, the screens ship built in demo/dist
hopmend                                  # opens the MuSiQue development sample on http://127.0.0.1:8830/hopmend
```

With a new home folder, a new virtual environment, an empty pip cache and no Node on the PATH, install to first screen took 11.8 s
(Python 3.12, measured 2026-12-02).

HopMend is a workbench for a knowledge graph that an LLM built from documents. With gold multi-hop chains it shows at which hop a chain
breaks and for which cause, previews a proposed repair, applies it only after a person approves it, and reverts any applied repair on its own.
Without gold chains it lists places to review. It reads two graph forms: a LightRAG working directory, and a per-passage row file of extracted
entities and triples (the form of the HippoRAG 2 OpenIE output); a graph from another generator can be read after converting it to these rows.

What this package does on which data:

| | Shipped samples (MuSiQue development, synthetic) | Your own graph |
|---|---|---|
| Candidate list without gold chains (`hopmend diagnose`, Candidates screen) | yes | yes |
| Chain screens with gold chains (broken hop, cause, evidence) | yes | yes, with `hopmend analyze` and your gold chains |
| Preview, approval and revert of a repair | yes | yes, for proposals you supply (the package does not generate proposals) |
| Export of applied repairs to a file | yes | yes |
| Direct connection to a graph database | no | no |

See [Use your own graph](#use-your-own-graph).

This repository is the source of the demo: the diagnose command, the review screens, and the reversible state/transaction core they use.
Its only research data is one small sample: seven development questions of MuSiQue with the part of the published HippoRAG 2 graph in
their fourteen passages (`samples/musique-dev`, sources and licences in [ATTRIBUTION.md](samples/musique-dev/ATTRIBUTION.md)). It holds no
other question, no label file and no evaluation material (see [Limitations](#limitations)).

How the parts fit together (loaders, the cause scorer, `hopmend diagnose`, the repair transaction, the server and the screens) is described
in [docs/architecture.md](docs/architecture.md), with diagrams and the code behind every box.

## Install

Python 3.12 or 3.13 (the supported range of the CI; `pyproject.toml` allows 3.11 and up).

```bash
pip install -e '.[demo]'
```

Node is not needed: the screens ship built in `demo/dist`. Node is needed only to [rebuild the screens](#optional-rebuild-the-screens).

## Run the demo

```bash
hopmend                                  # serves the MuSiQue development sample on http://127.0.0.1:8830/hopmend
hopmend --synthetic                      # or: a small invented sample
```

The server binds to 127.0.0.1 only; no network and no model are used. Run `hopmend` from the repository folder: it opens
`samples/musique-dev/sample`, serves the screens from `demo/dist` and keeps approvals in a temporary folder that is removed when the server
stops. Started from another folder after `pip install -e`, it still finds the sample but not the screens; add `--static-dir <repository>/demo/dist`.
Every screen carries the banner "MuSiQue development sample: real data, development questions only".

What the MuSiQue development sample holds: seven chains (two connected, two broken by a missing relation, two by a mention boundary error,
one by both) and two proposed relations. One proposal is the output of the research relation generator; its card shows the precision that
two annotators measured for that generator (it did not reach the level for unattended use). The other was selected by an author from drafts made with
Claude Code and checked against the evidence passage; it is marked `author-written` and was not evaluated. The split of the study is by question, not by passage: one of the
fourteen passages (the second hop of `2hop__3131_3300`) is also a supporting passage of a question outside the development part. The verdicts are computed on
this small sub-graph: `2hop__63483_786853` is broken here and counted as connected on the full graph, where its first hop has a two-step path.
The other six chains, the two with a proposal among them, have the same verdict on both. The Candidates screen shows the output of
`hopmend diagnose` on the same sub-graph (`samples/musique-dev/diagnose-report.json`): candidates for review, not verified errors.

`--synthetic` builds a small invented sample in a temporary folder.
Without `demo/dist`, the API still runs and the screens are missing; pass `--static-dir <dir>` to point at another build.

## Optional: rebuild the screens

The files in `demo/dist` are the build of `demo/src` in the same commit. Rebuild them only after you change `demo/src` (Node 20.19 or newer
in the 20 line, or 22.12 or newer; this is the engine range of Vite 7.3.7 in `demo/package-lock.json`):

```bash
(cd demo && npm ci && npm run build)     # writes demo/dist
```

## Use your own graph

Two things work on your own graph.

- **With gold chains: `hopmend analyze`.** Give the graph, the passages and a file of gold chains (a question, and for each hop its start
  entity, its answer and its evidence passage). The command aligns every hop to the graph, marks the broken hops with a cause, and writes a
  sample that the workbench opens. If you also give a file of proposed repairs, each can be previewed, approved and reverted, and the applied
  repairs can be exported to a JSON file.
- **Without gold chains: `hopmend diagnose`.** It reads the graph and, optionally, the passages, and lists places a person should look at. It
  reads no question and no answer.

What to keep in mind:

- **The causes are unverified on your data.** The cause scorer was checked against two annotators on five graph builds and passed the
  registered rule on three (the About screen has the table). On any other graph its causes are a reading aid, not a measurement.
- **The package does not generate repair proposals.** There is no model call. `hopmend analyze` only checks the proposals you supply against
  your graph and passages.
- **The workbench never writes to your graph files.** An approved repair changes the state of the loaded sample and is recorded as an event.
  "Export applied repairs" on the History screen, or `hopmend export-repairs`, writes what was applied (added relations, merges, event and
  state hashes; reverted repairs are kept and flagged) to a JSON file that you take back to your own pipeline.
- **Graph databases.** There is no connector to Neo4j or any other graph database. Export the graph and convert it to the row file below.

### Try it on the invented example

```bash
hopmend example ./hm-example                      # writes an invented graph (row file and LightRAG directory), passages, gold chains, proposals
hopmend analyze --graph ./hm-example/rows.jsonl --builder hippo \
  --passages ./hm-example/passages.jsonl --chains ./hm-example/chains.json \
  --proposals ./hm-example/proposals.json --out ./hm-sample
hopmend --sample ./hm-sample --operator-out ./hm-operator        # then open http://127.0.0.1:8830/hopmend
hopmend export-repairs --sample ./hm-sample --operator-out ./hm-operator --out repairs.json
```

Run `hopmend export-repairs` after the server has been started once with that `--operator-out` directory: the server creates it, and the
command refuses a directory that does not exist. With nothing applied yet the file lists no repair.

For the LightRAG form use `--graph ./hm-example/lightrag --builder lightrag`. The example gives the same chains as the synthetic sample.

### Gold chains and proposals

Gold chains are a JSON array, an object `{"chains": [...]}`, or one object per line:

```json
{"id": "q1", "question": "Which lake does the river near Alma Vale flow into?", "hops": [
  {"start": "Alma Vale", "answer": "River Teth", "passages": ["p1"]},
  {"start": "River Teth", "answer": "Lake Orren", "passages": ["p2"]}]}
```

A chain is a line of hops: each hop starts at the answer of the hop before it. A chain that branches or joins is not read. Each end of a hop
has one name: a list of other names (aliases) is not read, and a field such as `aliases` is refused as an unknown field. If the two names differ, the hop must say so with
`"same_entity_as_previous_answer": true`. Every passage id must be in the passages file. A file with a missing field, an unknown field, a
duplicate id or an unknown passage is refused with a message that names the chain, the hop and the field, and nothing is written.

Proposals are optional. Two kinds are read: `add_relation` (subject, relation, object, an evidence passage with a text span that occurs in
it, and the chain and hop it is for) and `merge_nodes` (the node to keep and the node to drop). `hm-example/proposals.json` shows both.

### Prepare the input

**LightRAG.** Give the working directory. It must hold `graph_chunk_entity_relation.graphml`; `kv_store_entity_chunks.json` is used when
present. The loader takes the passage ids of a node or an edge from its `file_path` field, so insert each document with its own id as the
file path (for example `rag.insert(texts, ids=ids, file_paths=ids)`), and use the same ids in the passages file. LightRAG cuts a long
`file_path` list (75 entries by default) and marks the cut; the loader then takes the node's full list from `kv_store_entity_chunks.json`.
A node belongs to the passages that list names, whether or not a relation from that passage touches it, and `hopmend analyze` and the
chain screens judge chains with that rule and scorer v2, the scorer of the reported LightRAG results. If the file paths are not
the passage ids, candidates cannot be tied to your passages.

**Any other generator** (HippoRAG 2 OpenIE output, or a graph exported from a database). Write one JSON line per passage:

```json
{"passage_id": "p1", "entities": ["alma vale", "north quay"], "triples": [["alma vale", "born in", "north quay"]]}
```

`passage_id` must be unique. Names are expected in the normalized form (lower case, every character outside a-z, 0-9 and space replaced by a space); names that are not
are only counted in the load record and may fail to match. Use `--builder kggen` for a strict check of every row (a missing or mistyped field is refused), or
`--builder hippo` for the HippoRAG 2 form, where `entities` is optional and `--openie` adds the official file with the original surface forms.

**Passages** (optional, needed for the missing-relation detector): one JSON line per passage with `passage_id`, `text` and optionally `title`.
The ids must be the ones the graph uses.

### Make and open the candidate list

```bash
hopmend diagnose --graph <lightrag_workdir> --builder lightrag --passages passages.jsonl --out report-dir
hopmend diagnose --graph rows.jsonl --builder kggen --passages passages.jsonl --out report-dir
hopmend --synthetic --diagnose-report report-dir/diagnose-report.json     # then open http://127.0.0.1:8830/hopmend/diagnose
hopmend --sample ./hm-sample --operator-out ./hm-operator --diagnose-report report-dir/diagnose-report.json   # or next to your own sample
```

The server needs a sample to start. With `--synthetic` the report is opened next to the synthetic sample: the Candidates screen shows your
graph, while the Chains and History screens (and the "synthetic sample" banner) belong to the invented sample. With a sample made by
`hopmend analyze` from the same graph, all screens show your data. `report-dir/diagnose-report.html` shows the same
list without a server.

**The order of the list has not been validated.** It is a list of places to look at, not a list of errors; see the notice below and
[Limitations](#limitations).

## Diagnose a graph

```bash
hopmend diagnose --graph <path> --builder lightrag|hippo|kggen [--passages passages.jsonl] [--openie <file>] [--out report-dir] [--top-k 3] [--all-candidates]
```

| Builder | `--graph` is |
|---|---|
| `lightrag` | a LightRAG working directory (`graph_chunk_entity_relation.graphml` and the key-value store files) |
| `hippo` | a normalized HippoRAG 2 OpenIE jsonl, one row per passage (`passage_id`, `entities`, `triples`); `--openie` adds the official file with original surfaces |
| `kggen` | the same row file as `hippo`, read with a stricter row check (a row with a missing or mistyped field is refused). The name comes from a planned KGGen run that was not used; any generator's output converted to these rows can be read this way |

`--passages` is a jsonl with `passage_id`, `text` and optionally `title`. The missing-relation detector (DET-REL) reads sentences, so without it
that detector is reported as `not_run`, never as zero.

No question and no answer is read. The command is free of cost: no network, no model.

Outputs, written to `--out` when given:

- `diagnose-report.json` (schema `hopmend-diagnose-report/2`): per cause, a list of candidates, plus graph statistics (counts, degree summary, isolated nodes, passage coverage).
- `diagnose-summary.txt`: the same in plain text.
- `diagnose-report.html`: a self-contained page (no script, no external asset).

Causes reported:

- `DET-REL`: node pairs with no edge between them that one passage names in the same sentence, or that include the passage's title entity.
- `D1-BURIED`: a node whose name holds another node's name as whole words. Each listed link shows the sentence that holds the long name, a passage
  of the linked node and a "Human review required" badge.

To browse a report on the screens: `hopmend --synthetic --diagnose-report report-dir/diagnose-report.json`, then open `/hopmend/diagnose`.

**Notice: the list is a priority review list that has not been validated.** By default each passage keeps its `--top-k` best candidates by a
score fixed by rule (exploratory, not a probability). Counts stay complete; `--all-candidates` lists every candidate in the detector's own order.
Do not read a count as a number of errors.

## Tests

```bash
pip install -e '.[demo,dev]'            # the tests need the `dev` extra (the HTTP test client)
PYTHONPATH=src python -m unittest discover tests
```

## Limitations

- Candidates are not verified errors. A candidate says "a person should look here", nothing more.
- The precision of the D1-BURIED rule has not been measured on your graph. On a people-labeled sample (100 links drawn at random from 489
  dev-scope candidates of a HippoRAG 2 graph of MuSiQue), two people, each on their own, judged 0.798 [0.708, 0.865] and 0.643 [0.544, 0.731]
  of the links correct (Wilson 95% intervals; Cohen's kappa 0.514). By the interpretation rule the study set for this sample, that reads
  as "human review required": check every candidate. This is not the precision of a
  whole graph, and the effect of applying only the correct links was not measured.
- The DET-REL priority order was no better than a random order at the budgets that were measured. Use `--all-candidates` if you need every candidate.
- Repairs are limited to entity merges and added relations, and on your own graph they run only for proposals you supply (see [Use your own graph](#use-your-own-graph)). Facts that were never extracted are out of scope.
- The research behind this tool (decision rules, measurements, results) lives in a private repository and is not reproduced here. Nothing in this repository
  supports a claim about how much repair helps retrieval or question answering.
- The MuSiQue development sample is seven chains chosen to show each kind of screen; it is not a measurement. Its chains are judged on the
  small sub-graph shipped with it, which can differ from a judgement on the full graph. The synthetic sample is invented and says nothing about real graphs.
- Default paths and identifiers in the measurement code refer to the study's internal layout; the user-facing commands take explicit paths.

## Pre-registration reference

The decision rules of the study were written in dated additions to a registration document in the private repository. The rules for
the judgments the paper reports (additions 8 and 9, 2026-11-03 to 2026-11-05) were written before any final-split result, and after the
MuSiQue merge and re-extraction results from which the paper starts. The document was frozen on 2026-11-21, after the first final-split
result had been committed that day. Three later rules were merged after the freeze; the heading of each names the run it precedes.
These can be checked there by commit hash or tag:

| Item | Reference (private repository) |
|---|---|
| Pre-registration freeze | tag `prereg-frozen-20261121` (commit `2ea0d7a5d7220309a7996ba3e70d6781c0eeff2a`) |
| PRG-10 merge | commit `ff01b0c4114b88dd78b104db2f572a6ce2903e16` |
| PRG-09-2 addendum merge | commit `3652ad37cbece21fc9cc9cc63622c9b1bb1b440d` |
| PRG-09-2 second addendum merge | commit `ec8c5751121e070617db5a5db636aa7a5b913a61` |

These references are given so that the order of events can be audited on request. The registration document that held the rules at the
freeze is published as it was at that tag in [`docs/registration/`](docs/registration/) (byte-for-byte, with its sha256);
the other private files are not part of this repository.

## License

Apache License 2.0, see `LICENSE` and `NOTICE`. Data the tool may read keep the licenses of their sources.

## Citation

See `CITATION.cff`.
