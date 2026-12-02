"""`/api/hopmend/*` (spec 4.7) over a RepairService, plus a standalone localhost app that also serves demo/dist. $0."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import json
import logging

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .repair_service import RepairService, ServiceError


log = logging.getLogger("hopmend")

# Public error texts are fixed per code: no local file name, request string or internal detail reaches the answer. The service's
# own (more detailed) messages stay on the server side.
BAD_REQUEST_TEXTS = {"the body repeats a member name", "the body uses a JSON constant that is not standard JSON", "the body is nested too deeply",
                     "the body is not valid UTF-8 JSON", "the body does not match the request format", "the body is nested too deeply",
                     "arrays are limited to 100 items", "M0 applies one proposal per request"}
PUBLIC_MESSAGES = {
    "BAD_REQUEST": "the request is not valid", "READ_ONLY": "this server is read-only", "NOT_FOUND": "not found",
    "STALE_PREVIEW": "the state changed since the preview; request a new preview", "TAMPERED_PREVIEW": "the preview does not match the request",
    "NO_OP": "that change is already in place", "BAD_TRANSITION": "that change cannot be applied in the current state",
    "PROPOSAL_CONFLICT": "that proposal conflicts with the current state", "PARTIAL_EVENT": "those edits cannot be reverted separately",
    "REVERT_CONFLICT": "a later change prevents that revert", "RUN_MISMATCH": "the request belongs to another run",
    "IDEMPOTENCY_CONFLICT": "the idempotency key was used with a different request",
    "LOCK_TIMEOUT": "another process holds the write lock; try again", "WRITE_DISABLED": "writes are refused until the service restarts",
    "RECOVERY_FAILED": "the stored events could not be read", "RESULT_UNCERTAIN": "the outcome of the write is not confirmed; restart the service",
    "IO_ERROR": "the server could not read or write its storage", "INTERNAL": "internal error", "TOO_LARGE": "the request body is too large",
    "METHOD_NOT_ALLOWED": "method not allowed",
}


def route_name(request) -> str:
    """The route template (never the requested path), so no request string reaches the log."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"
MAX_BODY_BYTES = 65536
MAX_ARRAY = 100
MAX_DEPTH = 8


class BodyError(ValueError):
    pass


def _dedup(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise BodyError("the body repeats a member name")      # the name itself is not copied into the answer
        d[k] = v
    return d


def _bad_const(name):
    raise BodyError("the body uses a JSON constant that is not standard JSON")


def _limits(x, depth=1):
    if depth > MAX_DEPTH:
        raise BodyError("the body is nested too deeply")
    if isinstance(x, list):
        if len(x) > MAX_ARRAY:
            raise BodyError(f"arrays are limited to {MAX_ARRAY} items")
        for v in x:
            _limits(v, depth + 1)
    elif isinstance(x, dict):
        for v in x.values():
            _limits(v, depth + 1)


def parse_body(data: bytes, model):
    """Strict body parsing before model validation: size cap, UTF-8, no repeated member names, no NaN, depth and array caps."""
    if len(data) > MAX_BODY_BYTES:
        raise ServiceError("TOO_LARGE", f"the body is limited to {MAX_BODY_BYTES} bytes")
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=_dedup, parse_constant=_bad_const)
        _limits(obj)
    except BodyError as e:
        raise ServiceError("BAD_REQUEST", str(e))
    except RecursionError:
        raise ServiceError("BAD_REQUEST", "the body is nested too deeply")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ServiceError("BAD_REQUEST", "the body is not valid UTF-8 JSON")
    try:
        return model.model_validate(obj)
    except Exception:  # pydantic ValidationError: field names and values of the request are not copied into the answer
        raise ServiceError("BAD_REQUEST", "the body does not match the request format")


class PreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_ids: list[str] = Field(min_length=1)


class CommitBody(PreviewBody):
    preview_hash: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1, max_length=128)
    actor: str = Field(default="operator", min_length=1, max_length=64)


class RevertPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1)
    edit_ids: list[str] | None = None


class RevertCommitBody(RevertPreviewBody):
    preview_hash: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1, max_length=128)
    actor: str = Field(default="operator", min_length=1, max_length=64)


def _csv(v: str | None) -> set[str] | None:
    return {x for x in v.split(",") if x} if v else None


def chain_summary(svc: RepairService, row: dict, snap: dict | None = None) -> dict:
    """One chain from one State snapshot: connection, causes, reach, hops and end nodes are all live."""
    live = svc.chain_view(row["qid"])
    return {"qid": row["qid"], "question": row["question"], "split": row["split"], "status": row["status"],
            "connected": live["connected"], "need": live["need"], "primary": live["primary"], "reach": live["reach"],
            "reach_basis": live["reach_basis"],
            "hops": [{**{k: h[k] for k in ("hop_id", "a", "b", "a_status", "b_status", "passage_ids")}, **lh}
                     for h, lh in zip(row["hops"], live["hops"])],
            "bridges": live["bridges"],
            "baseline": {"connected": row["connected"], "need": row["need"], "primary": row["primary"]}}


def proposal_view(svc: RepairService, p: dict) -> dict:
    out = {k: p[k] for k in ("proposal_id", "kind", "targets", "evidence", "fact", "merge", "gate", "generator")}
    out["status"] = svc.proposal_status(p["proposal_id"])
    return out


def router(svc: RepairService) -> APIRouter:
    r = APIRouter(prefix="/api/hopmend")
    s = svc.sample

    # Every read response is assembled while holding the service lock, which every write also holds for its whole duration, so one
    # response is computed from one State: list, detail, sub-graph, proposal status, paths, hash and revision all agree.
    def stamp() -> dict:
        snap = svc.snapshot()
        return {"current_state_hash": snap["current_state_hash"], "revision": len(snap["events"])}

    @r.get("/state")
    def state() -> dict[str, Any]:
        m = s.manifest
        with svc.lock:
            snap = svc.snapshot()
            # `writable` means: the server was started in write mode and no uncertain write has disabled it. It does not prove that
            # the next write will pass its entry recovery; `health.last_write_recovery_failed` says that the last one did not.
            return {"run_id": s.run_id, "sample": m["sample"], "synthetic": m["synthetic"], "source": m["source"],
                    "read_only": svc.read_only, "writable": (not svc.read_only) and not snap["write_disabled"],
                    "write_disabled": snap["write_disabled"], "base_state_hash": m["base_state_hash"],
                    "current_state_hash": snap["current_state_hash"], "revision": len(snap["events"]),
                    "health": {"last_write_recovery_failed": snap["last_recovery_failed"]},
                    "adapter_version": m["adapter_version"], "counts": {"chains": len(s.chains), "proposals": len(s.proposals)},
                    "has_research_summary": s.summary is not None, "judgment_scope": m.get("judgment_scope"), "applied_events": snap["events"],
                    "proposal_status_values": ["PROPOSED", "APPLIED", "PARTIALLY_REVERTED", "REVERTED"]}

    @r.get("/research-summary")
    def research_summary():
        return s.summary or {"metrics": []}

    @r.get("/chains")
    def chains(cause: str | None = Query(None), reach: str | None = Query(None), status: str | None = Query(None),
               q: str | None = Query(None)):
        want_c, want_r, want_s = _csv(cause), _csv(reach), _csv(status)
        with svc.lock:
            rows = [chain_summary(svc, row) for row in s.chains]
            st = stamp()
        def keep(c):
            if want_c and not (want_c & set(c["need"])):
                return False
            if want_r and not any(c["reach"].get(k) for k in want_r):
                return False
            if want_s:
                st = "excluded" if c["status"] == "excluded" else ("connected" if c["connected"] else "broken")
                if st not in want_s:
                    return False
            return not q or q.lower() in (c["question"] + c["qid"]).lower()
        rows = [c for c in rows if keep(c)]
        broken = [c for c in rows if c["status"] == "ok" and not c["connected"]]
        cause_counts: dict[str, int] = {}
        for c in broken:
            for t in c["need"]:
                cause_counts[t] = cause_counts.get(t, 0) + 1
        reach_counts = {k: sum(1 for c in rows if c["reach"].get(k)) for k in ("FORWARD", "BOTH", "PASSAGE", "SEARCH")}
        return {"summary": {"total": len(rows), "broken": len(broken), "cause_counts": cause_counts,
                            "reach_counts": reach_counts, "reach_basis": "computed"}, "chains": rows, **st}

    @r.get("/chains/{qid}")
    def chain(qid: str):
        row = next((x for x in s.chains if x["qid"] == qid), None)
        if row is None:
            raise ServiceError("NOT_FOUND", "chain")
        with svc.lock:
            sub = svc.subgraph(qid)
            props = [proposal_view(svc, p) for p in s.proposals if any(t["qid"] == qid for t in p["targets"])]
            return {"chain": chain_summary(svc, row), "subgraph": sub, "proposals": props, **stamp()}

    @r.get("/proposals")
    def proposals(kind: str | None = Query(None), gate: str | None = Query(None)):
        want_k, want_g = _csv(kind), _csv(gate)
        with svc.lock:
            out = [proposal_view(svc, p) for p in s.proposals
                   if (not want_k or p["kind"] in want_k) and (not want_g or p["gate"]["status"] in want_g)]
            return {"proposals": out, **stamp()}

    @r.post("/repairs/preview")
    async def preview(request: Request):
        body = parse_body(await request.body(), PreviewBody)
        return svc.preview(body.proposal_ids)

    @r.post("/repairs/commit")
    async def commit(request: Request):
        body = parse_body(await request.body(), CommitBody)
        return svc.commit(body.proposal_ids, body.preview_hash, body.idempotency_key, body.actor)

    @r.post("/repairs/revert/preview")
    async def revert_preview(request: Request):
        body = parse_body(await request.body(), RevertPreviewBody)
        return svc.revert_preview(body.event_id, body.edit_ids)

    @r.post("/repairs/revert/commit")
    async def revert_commit(request: Request):
        body = parse_body(await request.body(), RevertCommitBody)
        return svc.revert_commit(body.event_id, body.edit_ids, body.preview_hash, body.idempotency_key, body.actor)

    @r.get("/events")
    def events():
        with svc.lock:
            return {"events": svc.snapshot()["events"], **stamp()}

    @r.get("/export")
    def export():
        """The applied repairs as one document (repair_export): what a user takes back to their own pipeline. Read-only."""
        from .repair_export import build
        with svc.lock:
            return build(svc)

    @r.get("/paths/{qid}")
    def paths(qid: str, event: str | None = Query(None)):
        with svc.lock:
            live = svc.chain_view(qid)
            out = {"qid": qid, "now": live, **stamp()}
            if event:
                ev = next((e for e in svc.snapshot()["events"] if e["event_id"] == event), None)
                if ev is None:
                    raise ServiceError("NOT_FOUND", "event")
                out["event"] = {"event_id": event, "before": (ev["paths_before"] or {}).get(qid),
                                "after": (ev["paths_after"] or {}).get(qid)}
            return out

    return r


def _err(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def create_app(svc: RepairService, *, static_dir: Path | None = None, diagnose_report: dict | None = None) -> FastAPI:
    app = FastAPI(title="hopmend", docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError) -> JSONResponse:
        log.info("refused %s %s: %s", request.method, route_name(request), exc.code)     # route template and code only
        # BAD_REQUEST texts come from the parser's own fixed phrases; every other code uses its fixed public text
        msg = exc.message if exc.code == "BAD_REQUEST" and exc.message in BAD_REQUEST_TEXTS else PUBLIC_MESSAGES.get(exc.code, "request refused")
        return _err(exc.code, msg, exc.http)

    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _err("BAD_REQUEST", "the request parameters are not valid", 400)

    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return _err(code, "no such endpoint" if exc.status_code == 404 else "method not allowed" if exc.status_code == 405 else "request refused", exc.status_code)

    @app.exception_handler(OSError)
    async def io_error(request: Request, exc: OSError) -> JSONResponse:
        log.error("storage error on %s %s: %s", request.method, route_name(request), type(exc).__name__)  # no body, no paths
        return _err("IO_ERROR", "the server could not read or write its storage", 500)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("unexpected error on %s %s: %s", request.method, route_name(request), type(exc).__name__)
        return _err("INTERNAL", "internal error", 500)

    app.include_router(router(svc))

    @app.get("/api/diagnose")
    async def diagnose_report_route() -> Any:
        if diagnose_report is None:
            return _err("NOT_FOUND", "no diagnose report was loaded", 404)
        return JSONResponse(content=diagnose_report)

    if static_dir is not None:
        root = Path(static_dir).resolve()
        if not (root / "index.html").is_file():
            raise RuntimeError(f"missing built UI: {root / 'index.html'} not found (cd demo && npm ci && npm run build)")
        if (root / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

        @app.get("/{path:path}")
        async def spa(path: str) -> Any:
            if path.startswith("api/"):
                return _err("NOT_FOUND", "no such endpoint", 404)
            cand = root / path
            if path and cand.is_file() and root in cand.resolve().parents:
                return FileResponse(cand)
            return FileResponse(root / "index.html")
    return app
