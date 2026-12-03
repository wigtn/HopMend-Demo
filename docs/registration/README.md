# Registration, as frozen on 2026-11-21

The decision rules of the study were fixed in our private repository before any judgment run, and frozen at commit
`2ea0d7a5d7220309a7996ba3e70d6781c0eeff2a` under the tag `prereg-frozen-20261121` (commit date 2026-11-21 16:27 +09:00).
This folder is a public copy of the registration document that holds those rules, as it was at that commit.

| File | What it fixes | sha256 at the tag |
|---|---|---|
| `prereg-structural-decision-diagnosis-20261026.md` | the registration: hop and chain definitions, cause scorer check, thresholds, sampling, consumers, repair gate and the later fixed additions up to the freeze (written in Korean) | `23ff437e554dff8f76330be59d066d218ec42c5c894cd5aaa59a53f54db04ed3` |

The file is byte-for-byte the file at the tag: the rules, thresholds and procedures are not edited. It was checked for private
information (names, personal paths, addresses) before publication and none was found, so nothing was removed. Paths inside it
name files of the private repository, which is not public; the annotation guide it points to is one of them and is not copied.

In the private repository the file is reproduced by `git show prereg-frozen-20261121:docs/prereg-structural-decision-diagnosis-20261026.md`. Two later additions were
merged after the freeze: the PRG-10 merge (commit `ff01b0c4114b88dd78b104db2f572a6ce2903e16`) and the PRG-09-2 addendum
(commit `3652ad37cbece21fc9cc9cc63622c9b1bb1b440d`). They are not part of this copy.
