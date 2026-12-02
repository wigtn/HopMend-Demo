# Details of three limitations of the HopMend paper

Appendix A of the paper ("Detailed limitations") lists its items by letter. For space, the appendix gives items (d), (g) and (k) in one
line each and points here; this file gives them in full, with the same letters.
Nothing here changes a value that the paper reports.

## (d) Results seen before the analysis scope was fixed

Some related results were seen before the analysis scope was fixed (the cause distribution, the workflow-query success count and recall
means from an earlier run), and statements about who had seen the results of the final set could not be checked independently.

For this reason the paper reports the absorption analysis of its Appendix B as a limited-status analysis, not a preregistered
confirmatory study.

## (g) A development sample is judged again on a smaller graph

A development sample is judged again on a smaller graph and can differ from the research scorer.

A sample holds only the part of the graph that lies in the supporting passages of its chains, and HopMend computes the chain verdicts on
that part. A hop that the research scorer counts as connected on the full graph, for example through a two-step path, can therefore be
broken in the sample. In the shipped MuSiQue development sample this is the case for one of the seven chains; the other six have the same
verdict and causes on both graphs (see `samples/musique-dev/ATTRIBUTION.md`, "One chain is judged differently on the full graph").

## (k) The buried-name precision sample

For the buried-name sample (Section 3 of the paper), the effect of applying only the correct links was not measured, and of the 21 items
on which the two annotators differed, 17 went the same way. We were told that one annotator judged part of the items elsewhere and entered
those judgments in the tool afterwards; they were not compared item by item, and we used the judgments as entered.
