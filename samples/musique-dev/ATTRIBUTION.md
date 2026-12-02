# Attribution for the MuSiQue development sample

The folder `sample/` holds seven development questions of MuSiQue with the part of a published graph that lives in their supporting
passages. It contains third-party material under the licences below. The HopMend code is under the Apache-2.0 licence; that licence does
not cover this material.

## What comes from where

| Material in `sample/` | Source | Licence stated by the source |
|---|---|---|
| Questions, question ids, supporting passage titles and texts (14 passages) | MuSiQue, https://github.com/StonyBrookNLP/musique | "MuSiQue is distributed under a CC BY 4.0 License." (repository README) |
| Entities and relations of the graph (154 nodes, 149 edges) | HippoRAG repository, https://github.com/OSU-NLP-Group/HippoRAG, file `outputs/musique/openie_results_ner_gpt-4o-mini.json`, read at commit `d5c8329` (the file entered the repository at `191f281122` and changed once at `0f0130522e`) | MIT (the licence of the repository; the repository states no separate licence for this file) |
| One proposed relation, `pr-17f0d98560ae` | Output of our research relation generator on this graph | ours, Apache-2.0 |
| One proposed relation, `pr-author-moby-grape` | Selected by an author from drafts made with Claude Code and checked against the evidence passage (generator name `author-written`, method `manual`). Its relation, "released albums on", is worded from the evidence span | ours, Apache-2.0 |
| Candidate list `diagnose-report.json` (beside `sample/`) | Output of `hopmend diagnose` on this sub-graph; its sentences and passage texts are from the fourteen passages above | texts as in the first row; the rest ours, Apache-2.0 |
| Break verdicts, causes and the layout of the files | Computed by HopMend on this sub-graph | ours, Apache-2.0 |

Citations:

- Harsh Trivedi, Niranjan Balasubramanian, Tushar Khot and Ashish Sabharwal. 2022. MuSiQue: Multihop Questions via Single-hop Question
  Composition. Transactions of the Association for Computational Linguistics, 10:539-554.
- Bernal Jiménez Gutiérrez, Yiheng Shu, Weijian Qi, Sizhe Zhou and Yu Su. 2025. From RAG to Memory: Non-Parametric Continual Learning for
  Large Language Models (HippoRAG 2). ICML 2025.

## What you should know before reusing it

- **Origin of the passages.** MuSiQue composes its questions from single-hop seed datasets whose passages come from Wikipedia. The MuSiQue
  README names the seed datasets and does not state the terms of the underlying passages separately. We redistribute the fourteen passages
  under the licence MuSiQue states and give this notice so that a reuser can check the terms of the original text.
- **Development questions only.** All seven questions are from the development part of our split of the 1,000 MuSiQue questions used in the
  study. No question, answer or result of the other 900 questions is here.
- **One passage is shared with the other part.** The split is by question, not by passage. The passage of the second hop of
  `2hop__3131_3300` is also a supporting passage of a question outside the development part. The other thirteen passages are not.
- **One chain is judged differently on the full graph.** The verdicts here are computed on the fourteen-passage sub-graph. `2hop__63483_786853`
  is broken here (no edge links the film and the actor) and is counted as connected on the full graph, where the scorer finds a two-step
  path for its first hop. The other six chains have the same verdict and causes on both; this includes the two chains that carry a proposal.
- **Changes we made.** The graph is cut to the fourteen passages and node names are normalised by our loader (lower case, punctuation removed). The texts of
  the passages and questions are unchanged.
- **The precision figures on the generated proposal** (two annotators, 150 items each) are those of the paper's Section 3 for the generator as a whole, not a
  judgement of this one proposal. The author-selected proposal was not evaluated.
- **The candidate list** (`diagnose-report.json`) was made with `hopmend diagnose --builder hippo` from the rows of the same fourteen passages. The
  bare `hopmend` command shows it on the Candidates screen. Three of its candidates quote the passage that is shared with the other part
  (see above). Its candidates are not verified errors, and its order has not been validated.
