"""HopMend scaffold contracts (docs/spec-hopmend-scaffold-20261121.md section 4) and the sample loader. $0, no network.

The schemas are declarative dicts checked by a small validator (no jsonschema dependency). `export_schemas` writes them
to docs/contracts/*.schema.json and a test keeps the two in step. The loader opens only allow-listed files inside the
sample directory, rejects symlinks and paths that leave it, checks the manifest hashes and counts, the cross
references, the dev-only rule and the forbidden fields, and fails on the first problem (ContractError).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import unicodedata

from ..loop.state import StateError, extracted_edge_id, mention_id
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA_MANIFEST = "hopmend-sample-manifest/1"
SCHEMA_GRAPH = "hopmend-graph-view/1"
SCHEMA_CHAIN = "hopmend-break-report/1"
SCHEMA_PROPOSAL = "hopmend-repair-proposal/1"
SCHEMA_SUMMARY = "hopmend-research-summary/1"
SCHEMA_MAPPING = "hopmend-mapping/1"
SCHEMA_LEDGER = "hopmend-repair-ledger/1"
SCHEMA_EVENT_COMPLETE = "hopmend-event-complete/1"   # the completion marker the repair service writes after an event
SCHEMA_DIAGNOSE_V1 = "hopmend-diagnose-report/1"   # read-only: reports written before the priority list; load_report converts them
SCHEMA_DIAGNOSE = "hopmend-diagnose-report/2"   # /2: the default listing is the priority review list (per-passage top-k by triage score)

CONTRACT_FILES = {  # file name -> (unit, required)
    "graph-view.json": ("items", True),
    "chains.jsonl": ("rows", True),
    "proposals.jsonl": ("rows", True),
    "mapping.json": ("items", True),
    "research-summary.json": ("items", False),
}

# forbidden key stems, matched on the normalized key (NFKC, case-folded, letters and digits only): "Gold_Answer",
# "meta_gold_answer" and "ANSWER-KEY" all hit. `labeler_id` is allowed only inside gate.p3.per_labeler (see check_forbidden).
# These are generic field names, so they stay in every build: a sample that carries an answer or label field is refused.
FORBIDDEN_KEY_STEMS = ("answerkey", "gold", "scorerlabel", "adjudicat", "linemap", "labelbundle", "finalresult", "labeler",
                       "labels", "rawlabel")
# The path parts of the value check name private label, key and bundle paths of the research repository; they live in
# contracts_guard.py, which the public tree leaves out. Without it the value check has no parts and the key stems alone guard a sample.
try:
    from .contracts_guard import FORBIDDEN_PATH_PARTS
except ImportError:  # the public tree
    FORBIDDEN_PATH_PARTS = ()
PATH_GUARD_ACTIVE = bool(FORBIDDEN_PATH_PARTS)


class ContractError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# ---- declarative schemas -------------------------------------------------------------------------------------------
def S(*, req=None, opt=None):
    return {"type": "object", "required": req or {}, "optional": opt or {}}


STR = {"type": "string"}
INT = {"type": "integer"}
BOOL = {"type": "boolean"}
NUM_OR_NULL = {"type": "number", "nullable": True}
STR_OR_NULL = {"type": "string", "nullable": True}
BOOL_OR_NULL = {"type": "boolean", "nullable": True}


def ARR(item, min_items=0):
    return {"type": "array", "items": item, "min_items": min_items}


def ENUM(*vals, nullable=False):
    return {"type": "enum", "values": list(vals), "nullable": nullable}


METRIC_IDS = ("p1_hop_cause_match", "p1_flag_match", "p1_gold_link_recovery", "p2_cause_share", "k5_hop_coverage",
              "chain_recovery", "p3_precision")
SUBJECTS = ("ALL", "K5", "K4", "K1u", "K1a", "K0", "K2")
CAVEATS = ("P1_ADJUDICATOR_DELEGATED", "P1_NEW_UNSURE", "S2_PRE_DETECTOR_PROPOSALS", "K2_REFERENCE_ONLY", "R1_NOT_EVALUATED",
           "B_EXCLUDED", "A_ONLY_ADDITIONAL", "SUBSET_ONLY")
FLAT = {"type": "flat_object"}
CHAIN_VIEW = S(req={"qid": STR, "connected": BOOL,
                    "need": ARR(ENUM("K5", "K4", "K1u", "K1a", "K0", "K10", "K2")),
                    "primary": ENUM("K5", "K4", "K1u", "K1a", "K0", "K10", "K2", nullable=True),
                    "hops": ARR(S(req={"hop_id": STR, "fact": BOOL, "fact_forward": BOOL,
                                       "tags": ARR(ENUM("K5", "K4", "K1u", "K1a", "K0", "K10")),
                                       "a_status": ENUM("ALIGNED", "EMBEDDED", "PARTIAL", "ABSENT", "K0"),
                                       "b_status": ENUM("ALIGNED", "EMBEDDED", "PARTIAL", "ABSENT", "K0"),
                                       "a_nodes": ARR(STR), "b_nodes": ARR(STR)})),
                    "bridges": ARR(S(req={"left": STR, "right": STR, "entity": STR,
                                          "state": ENUM("shared", "K2", "undetermined")})),
                    "reach": S(req={"FORWARD": BOOL_OR_NULL, "BOTH": BOOL_OR_NULL, "PASSAGE": BOOL_OR_NULL, "SEARCH": BOOL_OR_NULL}),
                    "reach_basis": ENUM("computed", "static")})
PATHS = {"type": "map", "values": CHAIN_VIEW}  # object whose values are string/number/bool/null (loop edit payloads)

SCOPE = S(req={"sample_key_sha256": STR_OR_NULL, "repair_kind": ENUM("R1_MERGE", "R2_ADD", nullable=True), "analysis": ENUM("registered", "additional")})
EVID = S(req={"path": STR, "sha256": STR, "commit": STR}) | {"nullable": True}
HOP_STATUS = ENUM("ALIGNED", "EMBEDDED", "PARTIAL", "ABSENT", "K0")
TAGS = ENUM("K5", "K4", "K1u", "K1a", "K0", "K10")

INT_OR_NULL = {"type": "integer", "nullable": True}
DIAG_CAUSES = ("DET-REL", "D1-BURIED")
DIAG_BUILDERS = ("lightrag", "hippo", "kggen")
DIAG_EVIDENCE = S(req={"host_passage": STR_OR_NULL, "host_sentence": STR_OR_NULL, "node_passage": STR_OR_NULL,
                       "node_passage_title": STR_OR_NULL, "node_passage_text": STR_OR_NULL})
DIAG_CANDIDATE = S(req={"a_id": STR, "a_name": STR, "b_id": STR, "b_name": STR, "rule": STR},
                   opt={"passage": STR_OR_NULL, "sentence": INT_OR_NULL, "score": NUM_OR_NULL, "evidence": DIAG_EVIDENCE})
DIAG_DEGREE = S(req={"min": INT, "max": INT, "mean": NUM_OR_NULL, "median": NUM_OR_NULL, "p90": NUM_OR_NULL, "p99": NUM_OR_NULL})

SCHEMAS: dict[str, dict] = {
    SCHEMA_MANIFEST: S(req={
        "schema": ENUM(SCHEMA_MANIFEST), "run_id": STR, "source_graph_hash": STR, "adapter_version": STR,
        "base_state_hash": STR, "sample": BOOL, "synthetic": BOOL,
        "generators": ARR(S(req={"name": STR, "version": STR, "method": ENUM("s2_anchor_reread", "rule", "llm_reread", "synthetic", "user-supplied", "manual"),
                                  "input_sha256": STR, "params_sha256": STR, "generator_id": STR})),
        "source": ENUM("dev-sample", "synthetic-fixture", "research-output", "user-sample"),
        "provenance": S(req={"inputs": ARR(S(req={"path": STR, "sha256": STR})), "dev_qids_sha256": STR_OR_NULL,
                             "tool_commit": STR, "selection_seed": INT}),
        "files": {"type": "map", "values": S(req={"unit": ENUM("rows", "items"), "count": INT, "sha256": STR})},
    }, opt={"judgment_scope": ENUM("full-graph", "exported-subgraph")}) | {"rules": [
        # Combination rules live in the exported spec so that a consumer that only has the spec validates the same way as the loader.
        # A form violation (wrong type, value outside the enum, null) is SCHEMA; a legal value on the wrong source is BAD_MANIFEST.
        {"code": "BAD_MANIFEST", "when": {"source": "dev-sample"}, "field": "judgment_scope", "require": ["exported-subgraph"], "allow_absent": False,
         "why": "the chains of a dev sample are judged again on the exported subgraph"},
        {"code": "BAD_MANIFEST", "when": {"source": "synthetic-fixture"}, "field": "judgment_scope", "require": ["full-graph"], "allow_absent": True,
         "why": "a synthetic fixture is judged on its full graph"},
        {"code": "BAD_MANIFEST", "when": {"source": "user-sample"}, "field": "judgment_scope", "require": ["full-graph", "exported-subgraph"], "allow_absent": False,
         "why": "a sample made from a user's own files (hopmend analyze) says which graph its chains were judged on"},
    ]},
    SCHEMA_GRAPH: S(req={
        "schema": ENUM(SCHEMA_GRAPH), "run_id": STR,
        "nodes": ARR(S(req={"node_id": STR, "name": STR, "aliases": ARR(STR), "passage_ids": ARR(STR)},
                       opt={"relation_only_passage_ids": ARR(STR), "type": STR})),
        "edges": ARR(S(req={"edge_id": STR, "s": STR, "o": STR, "rel": STR, "passage_ids": ARR(STR),
                            "status": ENUM("MAIN", "PROBATION", "DEPRECATED")})),
        "passages": ARR(S(req={"passage_id": STR, "title": STR, "text": STR})),
    }),
    SCHEMA_CHAIN: S(req={
        "schema": ENUM(SCHEMA_CHAIN), "run_id": STR, "qid": STR, "question": STR, "split": ENUM("dev", "synthetic", "user"),
        "status": ENUM("ok", "excluded"), "excluded_reason": STR_OR_NULL, "connected": BOOL_OR_NULL,
        "need": ARR(ENUM("K5", "K4", "K1u", "K1a", "K0", "K10", "K2")), "primary": ENUM("K5", "K4", "K1u", "K1a", "K0", "K10", "K2", nullable=True),
        "hops": ARR(S(req={"hop_id": STR, "a": STR, "b": STR, "a_status": HOP_STATUS, "b_status": HOP_STATUS,
                           "a_nodes": ARR(STR), "b_nodes": ARR(STR), "passage_ids": ARR(STR), "fact": BOOL,
                           "tags": ARR(TAGS)})),
        "bridges": ARR(S(req={"left": STR, "right": STR, "entity": STR, "state": ENUM("shared", "K2", "undetermined")})),
        "reach": S(req={"FORWARD": BOOL_OR_NULL, "BOTH": BOOL_OR_NULL, "PASSAGE": BOOL_OR_NULL, "SEARCH": BOOL_OR_NULL}),
        "reach_basis": ENUM("computed", "static"),
    }),
    SCHEMA_PROPOSAL: S(req={
        "schema": ENUM(SCHEMA_PROPOSAL), "run_id": STR, "proposal_id": STR, "kind": ENUM("R1_MERGE", "R2_ADD"),
        "targets": ARR(S(req={"qid": STR, "hop_id": STR}), 1),
        "evidence": ARR(S(req={"passage_id": STR, "sentence_index": INT, "text_span": STR}), 1),
        "fact": S(req={"s_mention": STR, "rel": STR, "o_mention": STR}) | {"nullable": True},
        "merge": S(req={"keep_node_id": STR, "drop_node_id": STR, "mention_ids": ARR(STR, 1)}) | {"nullable": True},
        "edits": ARR(S(req={"op": ENUM("ADD", "RELINK")}, opt={"edge": FLAT, "mention_id": STR, "node_id": STR}), 1),
        "gate": S(req={"status": ENUM("HUMAN_ONLY", "AUTO_ELIGIBLE"),
                       "p3": S(req={"state": ENUM("unknown", "not_evaluated", "failed", "passed"), "source": STR, "generator_id": STR_OR_NULL,
                                    "scope": SCOPE, "evidence": EVID,
                                    "per_labeler": ARR(S(req={"labeler_id": STR, "n": INT, "correct": INT, "wrong": INT,
                                                              "unsure": INT, "wilson_lower": NUM_OR_NULL}))})}),
        "generator": S(req={"name": STR, "version": STR,
                            "method": ENUM("s2_anchor_reread", "rule", "llm_reread", "synthetic", "user-supplied", "manual"),
                            "input_sha256": STR, "params_sha256": STR, "generator_id": STR}),
        "applies_to": S(req={"run_id": STR, "base_state_hash": STR}),
    }),
    SCHEMA_SUMMARY: S(req={
        "schema": ENUM(SCHEMA_SUMMARY), "run_id": STR, "summary_revision": INT,
        "metrics": ARR(S(req={
            "metric_id": ENUM(*METRIC_IDS), "dataset": STR, "split": STR, "subject": ENUM(*SUBJECTS),
            "basis": ENUM("registered_rule", "sensitivity", "additional_analysis", "reference_only"),
            "variant": STR, "generator": S(req={"name": STR, "version": STR, "generator_id": STR}) | {"nullable": True},
            "numerator": NUM_OR_NULL, "denominator": NUM_OR_NULL, "value": NUM_OR_NULL, "version": STR,
            "status": ENUM("unknown", "not_evaluated", "fixed", "conditional", "failed", "passed"),
            "caveats": ARR(ENUM(*CAVEATS)), "scope": SCOPE, "evidence": EVID,
        })),
    }),
    SCHEMA_DIAGNOSE: S(req={
        "schema": ENUM(SCHEMA_DIAGNOSE), "run_id": STR, "builder": ENUM(*DIAG_BUILDERS), "input_sha256": STR,
        "params": FLAT, "limits": ARR(STR, min_items=1),
        "stats": S(req={"nodes": INT, "edges": INT, "self_loops": INT, "isolated_nodes": INT, "isolated_share": NUM_OR_NULL,
                        "passages_total": INT, "passages_with_nodes": INT, "passage_coverage": NUM_OR_NULL,
                        "degree": DIAG_DEGREE}),
        "causes": ARR(S(req={
            "cause_id": ENUM(*DIAG_CAUSES), "title": STR,
            "status": ENUM("candidates_unverified", "exploratory_precision_unlabeled", "not_run"),
            "precision_measured": BOOL, "count": INT_OR_NULL, "counts_by_rule": FLAT, "shown": INT,
            "note": STR, "candidates": ARR(DIAG_CANDIDATE)},
            opt={"listing": ENUM("priority_top_k", "all", "original_order"), "priority_count": INT_OR_NULL,
                 "review": STR, "review_detail": STR}), min_items=1),
    }),
    SCHEMA_DIAGNOSE_V1: S(req={
        "schema": ENUM(SCHEMA_DIAGNOSE_V1), "run_id": STR, "builder": ENUM(*DIAG_BUILDERS), "input_sha256": STR,
        "params": FLAT, "limits": ARR(STR, min_items=1),
        "stats": S(req={"nodes": INT, "edges": INT, "self_loops": INT, "isolated_nodes": INT, "isolated_share": NUM_OR_NULL,
                        "passages_total": INT, "passages_with_nodes": INT, "passage_coverage": NUM_OR_NULL,
                        "degree": DIAG_DEGREE}),
        "causes": ARR(S(req={
            "cause_id": ENUM(*DIAG_CAUSES), "title": STR,
            "status": ENUM("candidates_unverified", "exploratory_precision_unlabeled", "not_run"),
            "precision_measured": BOOL, "count": INT_OR_NULL, "counts_by_rule": FLAT, "shown": INT,
            "note": STR, "candidates": ARR(S(req={"a_id": STR, "a_name": STR, "b_id": STR, "b_name": STR, "rule": STR},
                                             opt={"passage": STR_OR_NULL, "sentence": INT_OR_NULL}))}), min_items=1),
    }),
    SCHEMA_MAPPING: S(req={
        "schema": ENUM(SCHEMA_MAPPING), "run_id": STR,
        "nodes": ARR(S(req={"source_id": STR, "view_id": STR, "state_node_id": STR})),
        "edges": ARR(S(req={"source_fact_id": STR, "view_edge_id": STR, "passage_id": STR, "state_edge_id": STR})),
    }),
    SCHEMA_LEDGER: S(req={
        "schema": ENUM(SCHEMA_LEDGER), "run_id": STR, "event_id": STR,
        "entries": ARR(S(req={"proposal_id": STR, "edit_ids": ARR(STR), "state_hash_before": STR, "state_hash_after": STR,
                              "preview_hash": STR, "actor": STR, "at": STR, "kind": ENUM("COMMIT", "REVERT"),
                              "reverts_event_id": STR_OR_NULL, "generator_id": STR_OR_NULL})),
        "paths_before": PATHS, "paths_after": PATHS,
    }),
}


def _type_name(v):
    return type(v).__name__


RULE_KEYS_REQUIRED = {"code", "when", "field", "require"}
RULE_KEYS_ALLOWED = RULE_KEYS_REQUIRED | {"allow_absent", "why"}


def check_rules(schema: dict) -> None:
    """Fail closed on a spec whose `rules` this evaluator cannot read exactly: a missing or unknown rule key, a wrong type, or a `when`
    field that is not a required field of the spec (a rule on an optional field would silently not apply when the field is absent)."""
    if "rules" not in schema:
        return
    rules = schema["rules"]                                  # judged by type, never by truth value: {}, "", None, False and 0 are all refused
    if not isinstance(rules, list):
        raise ContractError("SCHEMA", "spec: rules must be a list")
    required, optional = schema.get("required"), schema.get("optional")
    if not isinstance(required, dict) or not isinstance(optional, dict):
        raise ContractError("SCHEMA", "spec: required and optional must be objects when rules are given")
    for i, rule in enumerate(rules):
        where = f"spec rules[{i}]"
        if not isinstance(rule, dict) or not RULE_KEYS_REQUIRED <= set(rule) <= RULE_KEYS_ALLOWED:
            raise ContractError("SCHEMA", f"{where}: needs keys {sorted(RULE_KEYS_REQUIRED)} and may add only {sorted(RULE_KEYS_ALLOWED - RULE_KEYS_REQUIRED)}")
        if not (isinstance(rule["code"], str) and isinstance(rule["field"], str) and isinstance(rule["require"], list) and rule["require"]
                and isinstance(rule["when"], dict) and rule["when"] and isinstance(rule.get("allow_absent", False), bool)):
            raise ContractError("SCHEMA", f"{where}: a key has the wrong type")
        for k in rule["when"]:
            if k not in required:
                raise ContractError("SCHEMA", f"{where}: when field {k} is not a required field of the spec")
        if rule["field"] not in required and rule["field"] not in optional:
            raise ContractError("SCHEMA", f"{where}: field {rule['field']} is not a field of the spec")


def validate(obj: Any, schema: dict, path: str = "$") -> None:
    t = schema["type"]
    if obj is None:
        if schema.get("nullable") is True:
            return
        raise ContractError("SCHEMA", f"{path}: null not allowed")
    if t == "string":
        if not isinstance(obj, str):
            raise ContractError("SCHEMA", f"{path}: expected string, got {_type_name(obj)}")
    elif t == "integer":
        if isinstance(obj, bool) or not isinstance(obj, int):
            raise ContractError("SCHEMA", f"{path}: expected integer")
    elif t == "number":
        if isinstance(obj, bool) or not isinstance(obj, (int, float)):
            raise ContractError("SCHEMA", f"{path}: expected number")
    elif t == "boolean":
        if not isinstance(obj, bool):
            raise ContractError("SCHEMA", f"{path}: expected boolean")
    elif t == "enum":
        if obj not in schema["values"]:
            raise ContractError("SCHEMA", f"{path}: value not allowed (allowed: {schema['values']})")
    elif t == "array":
        if not isinstance(obj, list):
            raise ContractError("SCHEMA", f"{path}: expected array")
        if len(obj) < schema.get("min_items", 0):
            raise ContractError("SCHEMA", f"{path}: needs at least {schema['min_items']} items")
        for i, x in enumerate(obj):
            validate(x, schema["items"], f"{path}[{i}]")
    elif t == "map":
        if not isinstance(obj, dict):
            raise ContractError("SCHEMA", f"{path}: expected object")
        for k, v in obj.items():
            validate(v, schema["values"], f"{path}.{k}")
    elif t == "flat_object":
        if not isinstance(obj, dict) or any(isinstance(v, (dict, list)) for v in obj.values()):
            raise ContractError("SCHEMA", f"{path}: expected flat object")
    elif t == "object":
        if not isinstance(obj, dict):
            raise ContractError("SCHEMA", f"{path}: expected object")
        if not isinstance(schema.get("required"), dict) or not isinstance(schema.get("optional"), dict):
            raise ContractError("SCHEMA", f"{path}: spec: required and optional must be objects")
        if "rules" in schema:
            check_rules(schema)
        allowed = set(schema["required"]) | set(schema["optional"])
        extra = set(obj) - allowed
        if extra:
            raise ContractError("UNKNOWN_FIELD", f"{path}: unknown fields {sorted(extra)}")
        for k, sub in schema["required"].items():
            if k not in obj:
                raise ContractError("SCHEMA", f"{path}: missing required field {k}")
            validate(obj[k], sub, f"{path}.{k}")
        for k, sub in schema["optional"].items():
            if k in obj:
                validate(obj[k], sub, f"{path}.{k}")
        for rule in schema.get("rules", []):
            if all(obj.get(k) == v for k, v in rule["when"].items()):
                fld = rule["field"]
                if fld not in obj:
                    if not rule.get("allow_absent"):
                        raise ContractError(rule["code"], f"{path}: {fld} is required when {rule['when']}")
                elif obj[fld] not in rule["require"]:
                    raise ContractError(rule["code"], f"{path}.{fld}: must be one of {rule['require']} when {rule['when']}")
    else:  # pragma: no cover
        raise ContractError("SCHEMA", f"{path}: bad schema type {t}")


for _spec in SCHEMAS.values():
    check_rules(_spec)


FORMAT_NOTE = ("This is the HopMend contract spec format, not JSON Schema. A validator that does not interpret `rules` (combination rules "
               "between fields) does not check the contract completely; use edgeprobation.hopmend.contracts.validate or implement `rules` "
               "as written in docs/contracts/README.md.")


def export_schemas(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, schema in SCHEMAS.items():
        (out_dir / (name.replace("/", "-v") + ".schema.json")).write_text(
            json.dumps({"$id": name, "format_note": FORMAT_NOTE, "spec": schema}, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


# ---- hashing ---------------------------------------------------------------------------------------------------------
def canon(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(b: bytes | str) -> str:
    return hashlib.sha256(b.encode("utf-8") if isinstance(b, str) else b).hexdigest()


def source_graph_hash(inputs: list[dict]) -> str:
    return sha256_hex(canon(sorted(inputs, key=lambda x: x["path"])))


def compute_run_id(source_hash: str, adapter_version: str, selection_seed: int, tool_commit: str) -> str:
    return "hm-" + sha256_hex(canon({"source_graph_hash": source_hash, "adapter_version": adapter_version,
                                     "selection_seed": selection_seed, "tool_commit": tool_commit}))[:16]


def generator_id(gen: dict) -> str:
    """Identity of a proposal generator: the canonical hash of its whole descriptor (same name and version with different
    inputs or parameters is a different generator)."""
    return sha256_hex(canon({k: gen[k] for k in ("name", "version", "method", "input_sha256", "params_sha256")}))


def unevaluated_gate() -> dict:
    """The gate of a proposal whose precision nobody has evaluated: a person decides, and no precision result is attached."""
    return {"status": "HUMAN_ONLY", "p3": {"state": "unknown", "source": "none", "generator_id": None,
                                         "scope": {"sample_key_sha256": None, "repair_kind": None, "analysis": "additional"},
                                         "evidence": None, "per_labeler": []}}


HEX64 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")


# ---- forbidden information ---------------------------------------------------------------------------------------------
def _norm_key(k: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", k).casefold() if ch.isalnum())


def _walk(x, path="$"):
    if isinstance(x, dict):
        for k, v in x.items():
            yield f"{path}.{k}", k, None
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _walk(v, f"{path}[{i}]")
    elif isinstance(x, str):
        yield path, None, x


PER_LABELER_KEY = re.compile(r"\.gate\.p3\.per_labeler(\[\d+\]\.labeler_id)?$")


def check_forbidden(obj: Any, where: str) -> None:
    for path, key, val in _walk(obj):
        if key is not None:
            nk = _norm_key(key)
            if any(stem in nk for stem in FORBIDDEN_KEY_STEMS) and not PER_LABELER_KEY.search(path):
                raise ContractError("FORBIDDEN_FIELD", f"{where}{path}: field name matches a forbidden stem")
        if val is not None:
            low = unicodedata.normalize("NFKC", val).casefold()
            if any(part in low for part in FORBIDDEN_PATH_PARTS):
                raise ContractError("FORBIDDEN_VALUE", f"{where}{path}: value refers to a non-public path")


# ---- reading: one read per file ----------------------------------------------------------------------------------------
def _no_const(name):
    raise ContractError("BAD_JSON", f"non-standard JSON constant {name} is not accepted")


def _dedup(pairs, name, line=None):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ContractError("DUPLICATE_KEY", f"{name}{'' if line is None else f':{line}'}: repeated member name {k!r}")
        d[k] = v
    return d


_TEST_AFTER_ROOT_OPEN = None  # tests set a callable here to change the path right after the directory was opened


def _open_root(given) -> int:
    """Open the sample directory itself (no link followed) and keep the descriptor: every later open is relative to it, so
    replacing or renaming the path afterwards cannot redirect the reads."""
    if not (hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")):
        raise ContractError("UNSUPPORTED_PLATFORM", "this platform cannot open files without following links")
    try:
        fd = os.open(given, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        raise ContractError("BAD_PATH", f"{given} is not a plain directory ({e.strerror})")
    if _TEST_AFTER_ROOT_OPEN is not None:
        _TEST_AFTER_ROOT_OPEN()
    return fd


MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_JSONL_ROWS = 20000
MAX_NODES = 50000
MAX_PROPOSALS = 20000


def _read_bytes(root_fd: int, name: str) -> bytes:
    """Read `name` relative to the open directory without following links: open with O_NOFOLLOW and O_NONBLOCK (a FIFO cannot
    make the open wait), fstat the descriptor before using it (only regular files), read once with a size cap, and close the
    descriptor on every path. The same bytes are hashed and parsed, so nothing changes between the check and the use."""
    if "/" in name or "\\" in name or ".." in name or name.startswith("."):
        raise ContractError("BAD_PATH", f"unsafe file name {name!r}")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
    except FileNotFoundError:
        raise ContractError("MISSING_FILE", name)
    except OSError as e:
        raise ContractError("BAD_PATH", f"{name}: {e.strerror}")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ContractError("BAD_PATH", f"{name} is not a regular file")
        if st.st_size > MAX_FILE_BYTES:
            raise ContractError("TOO_LARGE", f"{name} is larger than {MAX_FILE_BYTES} bytes")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise ContractError("TOO_LARGE", f"{name} is larger than {MAX_FILE_BYTES} bytes")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _parse_json(data: bytes, name: str):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=lambda p: _dedup(p, name), parse_constant=_no_const)
    except UnicodeDecodeError:
        raise ContractError("BAD_JSON", f"{name}: not UTF-8")
    except json.JSONDecodeError as e:
        raise ContractError("BAD_JSON", f"{name}: {e}")


def _parse_jsonl(data: bytes, name: str) -> list[dict]:
    rows = []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ContractError("BAD_JSON", f"{name}: not UTF-8")
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if len(rows) >= MAX_JSONL_ROWS:
            raise ContractError("TOO_LARGE", f"{name} has more than {MAX_JSONL_ROWS} rows")
        try:
            rows.append(json.loads(line, object_pairs_hook=lambda p, i=i: _dedup(p, name, i), parse_constant=_no_const))
        except json.JSONDecodeError as e:
            raise ContractError("BAD_JSON", f"{name}:{i}: {e}")
    return rows


@dataclass
class Sample:
    root: Path
    manifest: dict
    graph: dict
    chains: list[dict]
    proposals: list[dict]
    mapping: dict
    summary: dict | None
    run_id: str = ""
    file_hashes: dict = field(default_factory=dict)
    state_hash: str = ""


def _unique(items, key, what):
    seen = set()
    for it in items:
        k = it[key]
        if k in seen:
            raise ContractError("DUPLICATE_ID", f"duplicate {what} {k!r}")
        seen.add(k)
    return seen


def _check_metric(m: dict, synthetic: bool) -> None:
    where = f"metric {m['metric_id']}/{m['subject']}"
    num, den, val = m["numerator"], m["denominator"], m["value"]
    for label, v in (("numerator", num), ("denominator", den), ("value", val)):
        if isinstance(v, float) and not math.isfinite(v):
            raise ContractError("SCHEMA", f"{where}: {label} is not finite")
    if m["status"] in ("unknown", "not_evaluated"):
        if num is not None or den is not None or val is not None:
            raise ContractError("SCHEMA", f"{where}: status {m['status']} carries no numbers (use the evaluated status for a real value)")
    else:
        if num is None or den is None or val is None:
            raise ContractError("SCHEMA", f"{where}: status {m['status']} needs numerator, denominator and value")
        if int(num) != num or int(den) != den or num < 0 or den <= 0:
            raise ContractError("SCHEMA", f"{where}: counts must be non-negative integers over a positive denominator")
        if num > den:
            raise ContractError("SCHEMA", f"{where}: numerator exceeds denominator")
        if not (0.0 <= val <= 1.0) or abs(val - num / den) > 1e-4:
            raise ContractError("SCHEMA", f"{where}: value must be the rate numerator / denominator in [0, 1] (counts live in numerator and denominator)")
        if m["evidence"] is None:
            raise ContractError("SCHEMA", f"{where}: status {m['status']} needs evidence")
    if m["evidence"] is not None:
        _check_evidence(m["evidence"], where, synthetic)


def _check_evidence(ev: dict, where: str, synthetic: bool) -> None:
    if not HEX64.match(ev["sha256"]):
        raise ContractError("SCHEMA", f"{where}: evidence sha256 must be 64 lowercase hex digits")
    if not (COMMIT.match(ev["commit"]) or (synthetic and ev["commit"] == "synthetic")):
        raise ContractError("SCHEMA", f"{where}: evidence commit must be a git commit hash")
    path = ev["path"]
    segs = path.split("/")
    if (not path.startswith("docs/") or "\\" in path or "" in segs or "." in segs or ".." in segs or path != unicodedata.normalize("NFC", path)):
        raise ContractError("SCHEMA", f"{where}: evidence path must be a canonical repository path under docs/ (no backslash, //, ./ or ..)")


def wilson_lower(k: int, n: int, z: float = 1.96):
    if n == 0:
        return None
    p = k / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


P3_THRESHOLD, P3_UNSURE_CAP, P3_MAX_ITEMS = 0.93, 0.10, 150


def _labeler_passes(lb: dict) -> bool:
    low = wilson_lower(lb["correct"], lb["correct"] + lb["wrong"])
    return low is not None and low >= P3_THRESHOLD and lb["unsure"] / lb["n"] <= P3_UNSURE_CAP


def _check_gate(p: dict, synthetic: bool) -> None:
    g = p["gate"]["p3"]
    where = f"proposal {p['proposal_id']} gate.p3"
    for lb in g["per_labeler"]:
        if min(lb["n"], lb["correct"], lb["wrong"], lb["unsure"]) < 0 or lb["n"] <= 0 or lb["n"] != lb["correct"] + lb["wrong"] + lb["unsure"]:
            raise ContractError("SCHEMA", f"{where}: labeler counts are inconsistent")
        calc = wilson_lower(lb["correct"], lb["correct"] + lb["wrong"])
        if (calc is None) != (lb["wilson_lower"] is None) or (calc is not None and abs(calc - lb["wilson_lower"]) > 1e-3):
            raise ContractError("SCHEMA", f"{where}: wilson_lower does not match the counts")
    if g["state"] in ("passed", "failed"):
        ids = [lb["labeler_id"] for lb in g["per_labeler"]]
        if len(ids) != 2 or len(set(ids)) != 2:
            raise ContractError("SCHEMA", f"{where}: state {g['state']} needs exactly two distinct labelers")
        ns = {lb["n"] for lb in g["per_labeler"]}
        if len(ns) != 1 or max(ns) > P3_MAX_ITEMS:
            raise ContractError("SCHEMA", f"{where}: both labelers must label the same number of items, at most {P3_MAX_ITEMS}")
        verdicts = [_labeler_passes(lb) for lb in g["per_labeler"]]
        if g["state"] == "passed" and not all(verdicts):
            raise ContractError("SCHEMA", f"{where}: passed, but a labeler does not meet the registered rule (lower bound >= 0.93, unsure <= 10%)")
        if g["state"] == "failed" and all(verdicts):
            raise ContractError("SCHEMA", f"{where}: failed, but both labelers meet the registered rule")
        if g["evidence"] is None:
            raise ContractError("SCHEMA", f"{where}: state {g['state']} needs evidence")
        if g["scope"]["repair_kind"] != p["kind"] or g["scope"]["sample_key_sha256"] is None:
            raise ContractError("SCHEMA", f"{where}: the result applies to another repair kind or an unnamed sample")
        if g["generator_id"] != p["generator"]["generator_id"]:
            raise ContractError("SCHEMA", f"{where}: the result belongs to another generator")
    else:
        if g["per_labeler"] or g["generator_id"] is not None:
            raise ContractError("SCHEMA", f"{where}: per_labeler and generator_id must be empty unless the state is passed or failed")
    if g["evidence"] is not None:
        _check_evidence(g["evidence"], where, synthetic)


def _check_edits(p: dict, st, tx, node_ids: set, passage_ids: set, chains: dict) -> None:
    """Structure of the edits, agreement with the proposal's fact or merge, and a real preview on the base State."""
    from .state_adapter import ADD_EDGE_FIELDS
    pid = p["proposal_id"]
    for ed in p["edits"]:
        if ed["op"] == "ADD":
            e = ed.get("edge")
            if e is None or set(ed) != {"op", "edge"}:
                raise ContractError("SCHEMA", f"proposal {pid}: ADD needs exactly an edge")
            extra = set(e) - ADD_EDGE_FIELDS
            if extra:
                raise ContractError("UNKNOWN_FIELD", f"proposal {pid}: ADD edge fields {sorted(extra)} are not loop-edge fields")
            for k in ("edge_id", "kind", "s_mention", "p_label", "passage_id"):
                if not e.get(k):
                    raise ContractError("SCHEMA", f"proposal {pid}: ADD edge lacks {k}")
            if e["kind"] != "EXTRACTED" or (e.get("o_mention") is None) == (e.get("o_literal") is None):
                raise ContractError("SCHEMA", f"proposal {pid}: ADD edge must be EXTRACTED with one object")
            if e["passage_id"] not in passage_ids:
                raise ContractError("MISSING_REF", f"proposal {pid}: ADD cites unknown passage {e['passage_id']}")
            if e["edge_id"] != extracted_edge_id(e["s_mention"], e["p_label"], e.get("o_mention") or str(e["o_literal"]), e["passage_id"]):
                raise ContractError("HASH_MISMATCH", f"proposal {pid}: ADD edge_id does not match its content")
        else:
            if set(ed) != {"op", "mention_id", "node_id"}:
                raise ContractError("SCHEMA", f"proposal {pid}: RELINK needs exactly mention_id and node_id")
            if ed["node_id"] not in node_ids:
                raise ContractError("MISSING_REF", f"proposal {pid}: RELINK to unknown node {ed['node_id']}")
    if p["kind"] == "R2_ADD":
        f = p["fact"]
        adds = [e["edge"] for e in p["edits"] if e["op"] == "ADD"]
        if len(adds) != len(p["edits"]) or len(adds) != 1:
            raise ContractError("SCHEMA", f"proposal {pid}: R2_ADD carries exactly one ADD edit")
        a = adds[0]
        if (a["s_mention"], a["p_label"], a.get("o_mention")) != (f["s_mention"], f["rel"], f["o_mention"]):
            raise ContractError("SCHEMA", f"proposal {pid}: fact differs from the ADD edge")
        if a["passage_id"] not in {ev["passage_id"] for ev in p["evidence"]}:
            raise ContractError("SCHEMA", f"proposal {pid}: evidence does not include the ADD edge's passage")
        cur = st.current_assignments()
        s_node = cur.get(mention_id(a["passage_id"], a["s_mention"]))
        o_node = cur.get(mention_id(a["passage_id"], a["o_mention"]))
        if s_node is None or o_node is None:
            raise ContractError("NOT_EXECUTABLE", f"proposal {pid}: an end of the added relation is not a mention in passage {a['passage_id']}")
        # Whether the relation joins the end nodes of a target hop is an effect, computed by the evaluator; a proposal that only
        # touches one end or goes through another node is valid input and its (possibly absent) effect is a normal result.
    else:
        m = p["merge"]
        rl = [e for e in p["edits"] if e["op"] == "RELINK"]
        if len(m["mention_ids"]) != len(set(m["mention_ids"])) or len({e["mention_id"] for e in rl}) != len(rl):
            raise ContractError("SCHEMA", f"proposal {pid}: a mention is listed or moved more than once")
        if len(rl) != len(p["edits"]) or sorted(e["mention_id"] for e in rl) != sorted(m["mention_ids"]):
            raise ContractError("SCHEMA", f"proposal {pid}: merge.mention_ids must equal the RELINK mentions")
        if any(e["node_id"] != m["keep_node_id"] for e in rl):
            raise ContractError("SCHEMA", f"proposal {pid}: every RELINK must move a mention to keep_node_id")
        cur = st.current_assignments()
        if any(cur.get(e["mention_id"]) != m["drop_node_id"] for e in rl):
            raise ContractError("SCHEMA", f"proposal {pid}: every merged mention must currently be on drop_node_id")
    try:
        tx.preview(st, p["edits"])
    except StateError as e:  # only what the core rejects; any other error is a bug and must surface as one
        raise ContractError("NOT_EXECUTABLE", f"proposal {pid}: the edits do not preview on the base State: {e}")


def load_sample(root: str | Path, *, allow_synthetic: bool = True) -> Sample:
    given = Path(root)
    root_fd = _open_root(given)
    try:
        return _load(given, root_fd, allow_synthetic)
    finally:
        os.close(root_fd)


def _load(given: Path, root_fd: int, allow_synthetic: bool = True) -> Sample:
    from ..loop import transaction as TX
    from .state_adapter import AdapterError, state_edge_ids, state_from_graph

    root = given
    names = set(os.listdir(root_fd))
    allowed = set(CONTRACT_FILES) | {"manifest.json", "README.md"}
    extra = names - allowed
    if extra:
        raise ContractError("UNLISTED_FILE", f"files not on the read allow-list: {sorted(extra)}")
    man = _parse_json(_read_bytes(root_fd, "manifest.json"), "manifest.json")
    check_forbidden(man, "manifest")
    validate(man, SCHEMAS[SCHEMA_MANIFEST])
    run_id = man["run_id"]
    if man["source"] == "research-output":
        raise ContractError("FORBIDDEN_SOURCE", "research-output inputs are not accepted by the dev-only loader")
    if man["source"] == "synthetic-fixture":
        if not (man["synthetic"] and man["sample"] and allow_synthetic):
            raise ContractError("FORBIDDEN_SOURCE", "a synthetic fixture needs synthetic=true, sample=true and allow_synthetic")
    elif man["synthetic"] or not man["sample"]:
        raise ContractError("BAD_MANIFEST", f"{man['source']} must have sample=true and synthetic=false")
    if man["source"] == "user-sample" and man["provenance"]["dev_qids_sha256"] is not None:
        raise ContractError("BAD_MANIFEST", "user-sample carries no dev question list (provenance.dev_qids_sha256 must be null)")
    sgh = source_graph_hash(man["provenance"]["inputs"])
    if sgh != man["source_graph_hash"]:
        raise ContractError("HASH_MISMATCH", "source_graph_hash does not match provenance.inputs")
    if compute_run_id(sgh, man["adapter_version"], man["provenance"]["selection_seed"], man["provenance"]["tool_commit"]) != run_id:
        raise ContractError("HASH_MISMATCH", "run_id does not match its definition")
    synthetic = man["synthetic"]

    loaded: dict[str, Any] = {}
    hashes = {}
    for name, (unit, required) in CONTRACT_FILES.items():
        listed = man["files"].get(name)
        if name not in names:
            if required:
                raise ContractError("MISSING_FILE", name)
            if listed:
                raise ContractError("MISSING_FILE", f"{name} is listed in the manifest")
            continue
        if not listed:
            raise ContractError("UNLISTED_FILE", f"{name} is not listed in the manifest")
        data = _read_bytes(root_fd, name)
        digest = sha256_hex(data)
        if digest != listed["sha256"]:
            raise ContractError("HASH_MISMATCH", f"{name}: sha256 differs from the manifest")
        doc = _parse_jsonl(data, name) if name.endswith(".jsonl") else _parse_json(data, name)
        if name == "graph-view.json":
            count = sum(len(doc.get(k, [])) for k in ("nodes", "edges", "passages")) if isinstance(doc, dict) else -1
        elif name == "mapping.json":
            count = sum(len(doc.get(k, [])) for k in ("nodes", "edges")) if isinstance(doc, dict) else -1
        elif name == "research-summary.json":
            count = len(doc.get("metrics", [])) if isinstance(doc, dict) else -1
        else:
            count = len(doc)
        if listed["unit"] != unit or listed["count"] != count:
            raise ContractError("COUNT_MISMATCH", f"{name}: manifest says {listed['count']} {listed['unit']}, file has {count} {unit}")
        check_forbidden(doc, name)
        loaded[name], hashes[name] = doc, digest
    extra_listed = set(man["files"]) - set(CONTRACT_FILES)
    if extra_listed:
        raise ContractError("UNLISTED_FILE", f"manifest lists unknown files {sorted(extra_listed)}")

    graph = loaded["graph-view.json"]
    validate(graph, SCHEMAS[SCHEMA_GRAPH])
    mapping = loaded["mapping.json"]
    validate(mapping, SCHEMAS[SCHEMA_MAPPING])
    for row in loaded["chains.jsonl"]:
        validate(row, SCHEMAS[SCHEMA_CHAIN])
    for row in loaded["proposals.jsonl"]:
        validate(row, SCHEMAS[SCHEMA_PROPOSAL])
    summary = loaded.get("research-summary.json")
    if summary is not None:
        validate(summary, SCHEMAS[SCHEMA_SUMMARY])

    for doc, what in [(graph, "graph-view"), (mapping, "mapping")] + [(r, "chain") for r in loaded["chains.jsonl"]] + \
            [(r, "proposal") for r in loaded["proposals.jsonl"]] + ([(summary, "research-summary")] if summary else []):
        if doc["run_id"] != run_id:
            raise ContractError("RUN_MISMATCH", f"{what} belongs to run {doc['run_id']!r}, manifest says {run_id!r}")

    if len(graph["nodes"]) > MAX_NODES or len(loaded["proposals.jsonl"]) > MAX_PROPOSALS:
        raise ContractError("TOO_LARGE", "too many nodes or proposals")
    node_ids = _unique(graph["nodes"], "node_id", "node")
    edge_ids = _unique(graph["edges"], "edge_id", "edge")
    passage_ids = _unique(graph["passages"], "passage_id", "passage")
    for n in graph["nodes"]:
        for pid in n["passage_ids"]:
            if pid not in passage_ids:
                raise ContractError("MISSING_REF", f"node {n['node_id']} cites unknown passage {pid}")
        # passages a node is listed in only for a relation's mentions; the scorer does not count them as membership
        rel_only = n.get("relation_only_passage_ids", [])
        if len(set(rel_only)) != len(rel_only) or not set(rel_only) <= set(n["passage_ids"]):
            raise ContractError("SCHEMA", f"node {n['node_id']}: relation_only_passage_ids must be distinct ids from its passage_ids")
    for e in graph["edges"]:
        for ref in (e["s"], e["o"]):
            if ref not in node_ids:
                raise ContractError("MISSING_REF", f"edge {e['edge_id']} cites unknown node {ref}")
        for pid in e["passage_ids"]:
            if pid not in passage_ids:
                raise ContractError("MISSING_REF", f"edge {e['edge_id']} cites unknown passage {pid}")
        if not e["passage_ids"]:
            raise ContractError("SCHEMA", f"edge {e['edge_id']} needs at least one passage")

    # the State: built by the canonical adapter and compared with the declared hashes and the mapping
    try:
        st = state_from_graph(graph)
    except AdapterError as e:
        raise ContractError("NOT_EXECUTABLE", f"the graph-view does not convert to a loop State: {e}")
    state_hash = st.state_hash()
    if state_hash != man["base_state_hash"]:
        raise ContractError("HASH_MISMATCH", "base_state_hash does not match the State built from graph-view.json")
    mnodes = [n["view_id"] for n in mapping["nodes"]]
    if len(set(mnodes)) != len(mnodes) or set(mnodes) != node_ids:
        raise ContractError("MISSING_REF", "mapping must list every view node exactly once")
    for n in mapping["nodes"]:
        if n["state_node_id"] not in st.nodes or n["state_node_id"] != n["view_id"]:
            raise ContractError("MISSING_REF", f"mapping node {n['view_id']} does not match a State node")
    want = {(e["edge_id"], pid): eid for e in graph["edges"] for pid, eid in state_edge_ids(graph, e).items()}
    got = [((e["view_edge_id"], e["passage_id"]), e["state_edge_id"]) for e in mapping["edges"]]
    if len({k for k, _ in got}) != len(got) or len({v for _, v in got}) != len(got):
        raise ContractError("DUPLICATE_ID", "mapping lists an edge row or a State edge more than once")
    if dict(got) != want:
        raise ContractError("MISSING_REF", "mapping edges must be exactly one row per (view edge, passage) with the State edge id")
    for eid in want.values():
        if eid not in st.edges:
            raise ContractError("MISSING_REF", f"mapping names a State edge that does not exist: {eid[:12]}")

    # generator registry: one place for generator identities; proposals, gates and metrics must agree with it
    registry = {}
    for g in man["generators"]:
        if not (HEX64.match(g["input_sha256"]) and HEX64.match(g["params_sha256"]) and HEX64.match(g["generator_id"])):
            raise ContractError("SCHEMA", "generator hashes must be 64 lowercase hex digits")
        if g["generator_id"] != generator_id(g) or g["generator_id"] in registry:
            raise ContractError("HASH_MISMATCH", "a generator descriptor does not match its id, or the id repeats")
        if (g["method"] == "user-supplied") != (man["source"] == "user-sample"):
            raise ContractError("NOT_DEV", f"generator {g['name']} has method {g['method']!r} in a {man['source']} run; method user-supplied and source user-sample go together")
        registry[g["generator_id"]] = g

    qids = _unique(loaded["chains.jsonl"], "qid", "chain")
    hops_of = {}
    for r in loaded["chains.jsonl"]:
        if r["split"] == "synthetic" and man["source"] != "synthetic-fixture":
            raise ContractError("NOT_DEV", f"chain {r['qid']} is synthetic in a non-synthetic run")
        if (r["split"] == "user") != (man["source"] == "user-sample"):
            raise ContractError("NOT_DEV", f"chain {r['qid']} has split {r['split']!r} in a {man['source']} run; split user and source user-sample go together")
        if r["split"] != "dev" and man["source"] == "dev-sample":
            raise ContractError("NOT_DEV", f"chain {r['qid']} has split {r['split']!r}; only dev rows are accepted")
        hid = _unique(r["hops"], "hop_id", f"hop in {r['qid']}")
        hops_of[r["qid"]] = hid
        for h in r["hops"]:
            for ref in h["a_nodes"] + h["b_nodes"]:
                if ref not in node_ids:
                    raise ContractError("MISSING_REF", f"hop {r['qid']}/{h['hop_id']} cites unknown node {ref}")
            for pid in h["passage_ids"]:
                if pid not in passage_ids:
                    raise ContractError("MISSING_REF", f"hop {r['qid']}/{h['hop_id']} cites unknown passage {pid}")
        for b in r["bridges"]:
            if b["left"] not in hid or b["right"] not in hid:
                raise ContractError("MISSING_REF", f"bridge in {r['qid']} cites unknown hop")
    if man["provenance"]["dev_qids_sha256"] is not None:
        if sha256_hex(canon(sorted(qids))) != man["provenance"]["dev_qids_sha256"]:
            raise ContractError("HASH_MISMATCH", "dev qid list differs from provenance.dev_qids_sha256")
    elif man["source"] == "dev-sample":
        raise ContractError("BAD_MANIFEST", "dev-sample needs provenance.dev_qids_sha256")
    # NOTE: the dev qid hash is only a self-consistency check. That the qids are dev is established by the trusted
    # exporter (W2), whose attestation binds the sample hash; this loader does not claim more.
    _unique(loaded["proposals.jsonl"], "proposal_id", "proposal")
    for p in loaded["proposals.jsonl"]:
        if p["applies_to"]["run_id"] != run_id:
            raise ContractError("RUN_MISMATCH", f"proposal {p['proposal_id']} applies to another run")
        if p["applies_to"]["base_state_hash"] != man["base_state_hash"]:
            raise ContractError("HASH_MISMATCH", f"proposal {p['proposal_id']} applies to another base State")
        if registry.get(p["generator"]["generator_id"]) != p["generator"]:
            raise ContractError("HASH_MISMATCH", f"proposal {p['proposal_id']}: the generator is not the registered descriptor of that id")
        if p["gate"]["status"] != "HUMAN_ONLY":
            raise ContractError("GATE", f"proposal {p['proposal_id']}: only HUMAN_ONLY is accepted (spec section 2)")
        if p["kind"] == "R2_ADD" and (p["fact"] is None or p["merge"] is not None):
            raise ContractError("SCHEMA", f"proposal {p['proposal_id']}: R2_ADD needs fact and no merge")
        if p["kind"] == "R1_MERGE" and (p["merge"] is None or p["fact"] is not None):
            raise ContractError("SCHEMA", f"proposal {p['proposal_id']}: R1_MERGE needs merge and no fact")
        for t in p["targets"]:
            if t["qid"] not in qids or t["hop_id"] not in hops_of[t["qid"]]:
                raise ContractError("MISSING_REF", f"proposal {p['proposal_id']} targets unknown chain/hop {t}")
        for ev in p["evidence"]:
            if ev["passage_id"] not in passage_ids:
                raise ContractError("MISSING_REF", f"proposal {p['proposal_id']} cites unknown passage {ev['passage_id']}")
        if p["kind"] == "R1_MERGE":
            for nid in (p["merge"]["keep_node_id"], p["merge"]["drop_node_id"]):
                if nid not in node_ids:
                    raise ContractError("MISSING_REF", f"proposal {p['proposal_id']} merges unknown node {nid}")
        _check_gate(p, synthetic)
        _check_edits(p, st, TX, node_ids, passage_ids, {r['qid']: r for r in loaded['chains.jsonl']})
    if summary is not None:
        seen_keys = set()
        for m in summary["metrics"]:
            gen = m["generator"]
            if gen is not None:
                reg = registry.get(gen["generator_id"])
                if reg is None or (reg["name"], reg["version"]) != (gen["name"], gen["version"]):
                    raise ContractError("HASH_MISMATCH", f"metric {m['metric_id']}: the generator is not in the manifest registry")
            k = (m["metric_id"], m["dataset"], m["split"], m["subject"], m["basis"], m["variant"],
                 gen["generator_id"] if gen else None)
            if k in seen_keys:
                raise ContractError("DUPLICATE_ID", f"duplicate metric key {k}")
            seen_keys.add(k)
            _check_metric(m, synthetic)
    return Sample(root, man, graph, loaded["chains.jsonl"], loaded["proposals.jsonl"], mapping, summary, run_id, hashes, state_hash)
