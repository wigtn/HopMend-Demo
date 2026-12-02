"""Stable data contracts, hashes, and failure semantics for all four commands."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

TOOL_VERSION = "edgeprobation-g1-phase1/0.1.0"

EXIT_OK = 0
EXIT_GATE_FAIL = 10
EXIT_SEMANTIC = 64
EXIT_DATA = 65
EXIT_MISSING = 66
EXIT_ADAPTER = 69
EXIT_INVARIANT = 70
EXIT_EXISTS = 73
EXIT_IO = 74
EXIT_EXTERNAL = 75
EXIT_CONFIG = 78


@dataclass(slots=True)
class EpError(Exception):
    """An expected CLI failure carrying the canonical exit code."""

    code: int
    message: str
    details: dict[str, Any] | None = None

    def __str__(self) -> str:
        return self.message


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise EpError(EXIT_IO, f"cannot hash {path}: {exc}") from exc
    return digest.hexdigest()


def record_count(path: Path) -> int:
    if path.suffix == ".jsonl" or path.suffix == ".txt":
        with path.open("r", encoding="utf-8") as handle:
            return sum(1 for line in handle if line.strip())
    return 1


def artifact(path: Path, *, schema_version: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "record_count": record_count(path),
    }
    if schema_version is not None:
        row["schema_version"] = schema_version
    return row


def git_commit(repo: Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise EpError(EXIT_CONFIG, f"cannot resolve git commit for {repo}") from exc


def current_code_commit(repo: Path) -> str:
    try:
        return git_commit(repo)
    except EpError:
        return "UNCOMMITTED_WORKTREE"


def code_source_snapshot(repo: Path) -> str:
    """Hash the executable phase-1 source independently of git cleanliness.

    Phase-1 files may be intentionally uncommitted while the spike is reviewed.  A
    bare HEAD is therefore not enough provenance: it can name a commit that contains
    none of the code that produced the manifest.  Restrict the snapshot to packaging,
    runtime, and acceptance-test source so adding a report does not change it.
    """

    candidates = [repo / "pyproject.toml"]
    for directory in (repo / "src", repo / "tests"):
        if directory.is_dir():
            candidates.extend(sorted(directory.rglob("*.py")))
    rows = []
    for path in sorted({path.resolve() for path in candidates if path.is_file()}):
        try:
            relative = path.relative_to(repo.resolve()).as_posix()
        except ValueError as exc:
            raise EpError(EXIT_CONFIG, f"code source escaped repository: {path}") from exc
        rows.append({"path": relative, "sha256": sha256_file(path)})
    if not rows:
        raise EpError(EXIT_CONFIG, f"no executable source found under {repo}")
    return sha256_text(canonical_json(rows))


def prepare_new_dir(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.exists():
        raise EpError(EXIT_EXISTS, f"output already exists: {resolved}")
    try:
        resolved.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise EpError(EXIT_IO, f"cannot create output directory {resolved}: {exc}") from exc
    return resolved


def write_new_text(path: Path, text: str) -> None:
    if path.exists():
        raise EpError(EXIT_EXISTS, f"refusing to overwrite {path}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise EpError(EXIT_EXISTS, f"refusing to overwrite {path}") from exc
    except OSError as exc:
        raise EpError(EXIT_IO, f"cannot write {path}: {exc}") from exc


def write_new_json(path: Path, value: Any) -> None:
    write_new_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def write_new_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    if path.exists():
        raise EpError(EXIT_EXISTS, f"refusing to overwrite {path}")
    count = 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(canonical_json(row) + "\n")
                count += 1
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise EpError(EXIT_EXISTS, f"refusing to overwrite {path}") from exc
    except OSError as exc:
        raise EpError(EXIT_IO, f"cannot write {path}: {exc}") from exc
    return count


def read_json(path: Path) -> Any:
    if not path.exists():
        raise EpError(EXIT_MISSING, f"missing required input: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EpError(EXIT_DATA, f"invalid JSON input {path}: {exc}") from exc


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise EpError(EXIT_MISSING, f"missing required input: {path}")
    rows: list[dict[str, Any]] = []
    line_no = 0
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("row is not a JSON object")
                rows.append(row)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise EpError(EXIT_DATA, f"invalid JSONL input {path}:{line_no}: {exc}") from exc
    return rows


def iter_jsonl_with_lines(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                if line.strip():
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("row is not an object")
                    yield line_no, row
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise EpError(EXIT_DATA, f"invalid JSONL input {path}: {exc}") from exc


def stable_entity_id(label: str) -> str:
    return "urn:edgeprobation:entity:" + sha256_text(label.strip().casefold())[:32]


def assertion_identity(row: dict[str, Any]) -> str:
    source = row.get("source") or {}
    object_key = row.get("object_id") if row.get("object_kind") == "entity" else row.get("object_value")
    identity = {
        "page_id": source.get("page_id"),
        "subject_id": row.get("subject_id"),
        "predicate_iri": row.get("predicate_iri"),
        "object_kind": row.get("object_kind"),
        "object": object_key,
        "datatype_iri": row.get("datatype_iri"),
        "qualifiers": row.get("qualifiers") or {},
    }
    return sha256_text(canonical_json(identity))


def validate_assertions(rows: Iterable[dict[str, Any]]) -> None:
    seen: set[str] = set()
    allowed_kinds = {"entity", "literal"}
    for ordinal, row in enumerate(rows, 1):
        required = {
            "assertion_id",
            "subject_id",
            "subject_label",
            "predicate_iri",
            "predicate_label",
            "object_kind",
            "source",
        }
        missing = sorted(required - row.keys())
        if missing:
            raise EpError(EXIT_DATA, f"assertion {ordinal} missing fields {missing}")
        if row["object_kind"] not in allowed_kinds:
            raise EpError(EXIT_DATA, f"assertion {ordinal} invalid object_kind")
        expected = assertion_identity(row)
        if row["assertion_id"] != expected:
            raise EpError(EXIT_DATA, f"assertion {ordinal} identity hash mismatch")
        if expected in seen:
            raise EpError(EXIT_DATA, f"duplicate assertion identity at row {ordinal}: {expected}")
        seen.add(expected)
        confidence = row.get("extractor_self_confidence")
        if confidence is not None and (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 <= float(confidence) <= 1
        ):
            raise EpError(EXIT_DATA, f"assertion {ordinal} invalid extractor confidence")


def validate_evidence(assertions: list[dict[str, Any]], links: list[dict[str, Any]]) -> None:
    assertion_ids = {row["assertion_id"] for row in assertions}
    link_ids: set[str] = set()
    for row in links:
        assertion_id = row.get("assertion_id")
        if assertion_id not in assertion_ids:
            raise EpError(EXIT_DATA, f"orphan evidence link: {assertion_id}")
        if assertion_id in link_ids:
            raise EpError(EXIT_DATA, f"duplicate evidence link: {assertion_id}")
        link_ids.add(assertion_id)
        if row.get("has_span"):
            text = row.get("text")
            start = row.get("char_start")
            end = row.get("char_end")
            if not isinstance(text, str) or not isinstance(start, int) or not isinstance(end, int):
                raise EpError(EXIT_DATA, f"malformed evidence span: {assertion_id}")
            if start < 0 or end < start or end - start != len(text):
                raise EpError(EXIT_DATA, f"evidence offset mismatch: {assertion_id}")
            if row.get("span_sha256") != sha256_text(text):
                raise EpError(EXIT_DATA, f"evidence hash mismatch: {assertion_id}")
    if link_ids != assertion_ids:
        missing = sorted(assertion_ids - link_ids)
        raise EpError(EXIT_DATA, f"assertions without evidence links: {missing[:5]}")


def require_valid_manifest(path: Path, expected_command: str | None = None) -> dict[str, Any]:
    manifest = read_json(path)
    if not isinstance(manifest, dict):
        raise EpError(EXIT_DATA, f"manifest is not an object: {path}")
    required = {"schema_version", "command", "valid", "status", "outputs", "config_sha256"}
    missing = sorted(required - manifest.keys())
    if missing:
        raise EpError(EXIT_DATA, f"manifest missing fields {missing}: {path}")
    if expected_command and manifest.get("command") != expected_command:
        raise EpError(EXIT_DATA, f"expected {expected_command} manifest, got {manifest.get('command')}")
    if manifest.get("valid") is not True or manifest.get("status") != "success":
        raise EpError(EXIT_DATA, f"manifest is not valid success: {path}")
    for row in manifest.get("outputs", []):
        output = Path(row.get("path", ""))
        expected_hash = row.get("sha256")
        if not output.exists() or not expected_hash or sha256_file(output) != expected_hash:
            raise EpError(EXIT_DATA, f"manifest output missing/hash mismatch: {output}")
    return manifest


def base_manifest(
    *,
    command: str,
    run_id: str,
    started_at: str,
    duration_seconds: float,
    config_sha256: str,
    inputs: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
    valid: bool = True,
    publishable: bool = True,
    non_publishable_reasons: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "schema_version": "ep-manifest/v1",
        "command": command,
        "run_id": run_id,
        "tool_version": TOOL_VERSION,
        "code_commit": current_code_commit(Path(__file__).resolve().parents[2]),
        "code_source_snapshot_sha256": code_source_snapshot(
            Path(__file__).resolve().parents[2]
        ),
        "started_at": started_at,
        "finished_at": utc_now(),
        "duration_seconds": round(duration_seconds, 6),
        "exit_code": 0,
        "status": "success",
        "valid": valid,
        "publishable": publishable,
        "non_publishable_reasons": non_publishable_reasons or [],
        "config_sha256": config_sha256,
        "inputs": inputs,
        "outputs": outputs,
        "paid_calls_planned": 0,
        "paid_calls_actual": 0,
        "actual_cost_usd": 0.0,
        "invariants": [],
    }
    if details:
        manifest.update(details)
    return manifest
