# HopMend contract specs

The `*.schema.json` files hold `{"$id", "format_note", "spec"}`. The `spec` is the format of `edgeprobation.hopmend.contracts`
(`type`, `required`, `optional`, `nullable`, `values`, `items`, `rules`). **It is not JSON Schema.** A validator that does not interpret
`rules` does not check the contract completely: for the sample manifest it would accept a dev sample with no `judgment_scope`, a dev
sample with `full-graph`, and a synthetic fixture with `exported-subgraph`.

## `rules`

A list on an object spec. Each rule has `code`, `when`, `field`, `require` and may add `allow_absent` and `why`. Nothing else is allowed.

- `when`: a non-empty map of field name to value. Every field in it must be a required field of the spec. The rule applies when the object has all those values.
- `field`: a field of the spec. `require`: the list of values it may take when the rule applies.
- `allow_absent` (default false): whether the field may be missing when the rule applies.
- On a violation the validator raises `code`. Form violations (wrong type, value outside the enum, null) are `SCHEMA` and are found before rules are read; a legal value on the wrong combination is the rule's `code` (`BAD_MANIFEST` for the manifest).

A spec with a malformed rule (a missing or unknown key, a wrong type, a `when` field that is not required) is rejected, not skipped.
