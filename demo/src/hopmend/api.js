// Client of /api/hopmend/* (spec 4.7). Errors arrive as {"error": {"code", "message"}} and become ApiError.
import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(code, message, status) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

const BASE = "/api/hopmend";

async function request(path, options = {}, base = BASE) {
  let res;
  try {
    res = await fetch(`${base}${path}`, { headers: { "Content-Type": "application/json" }, ...options });
  } catch (e) {
    throw new ApiError("NETWORK", e && e.message ? e.message : "the server could not be reached", 0);
  }
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const err = body && body.error ? body.error : { code: `HTTP_${res.status}`, message: res.statusText || "request failed" };
    throw new ApiError(err.code, err.message, res.status);
  }
  return body;
}

const qs = (params) => {
  const s = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    const val = Array.isArray(v) ? v.join(",") : v;
    if (val !== undefined && val !== null && val !== "") s.set(k, String(val));
  });
  const str = s.toString();
  return str ? `?${str}` : "";
};

const post = (path, body) => request(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  state: () => request("/state"),
  // no-answer mode report (hopmend diagnose), served at /api/diagnose; 404 NOT_FOUND when the server was started without one
  diagnose: () => request("", {}, "/api/diagnose"),
  researchSummary: () => request("/research-summary"),
  // cause / reach / status are arrays: OR inside one of them, AND across them (the server applies the rule)
  chains: (filters) => request(`/chains${qs(filters)}`),
  chain: (qid) => request(`/chains/${encodeURIComponent(qid)}`),
  proposals: (filters) => request(`/proposals${qs(filters)}`),
  events: () => request("/events"),
  // every applied repair as one document, reverted ones flagged (the workbench never writes to the user's graph files)
  exportRepairs: () => request("/export"),
  paths: (qid, event) => request(`/paths/${encodeURIComponent(qid)}${qs({ event })}`),
  // M0: exactly one proposal per request (the server answers 400 for more)
  preview: (proposalId) => post("/repairs/preview", { proposal_ids: [proposalId] }),
  commit: (proposalId, previewHash, idempotencyKey) =>
    post("/repairs/commit", { proposal_ids: [proposalId], preview_hash: previewHash, idempotency_key: idempotencyKey, actor: "operator" }),
  revertPreview: (eventId, editIds) => post("/repairs/revert/preview", { event_id: eventId, edit_ids: editIds }),
  revertCommit: (eventId, editIds, previewHash, idempotencyKey) =>
    post("/repairs/revert/commit", {
      event_id: eventId,
      edit_ids: editIds,
      preview_hash: previewHash,
      idempotency_key: idempotencyKey,
      actor: "operator",
    }),
};

// One key per approved preview: a retry of the same request replays the stored response instead of applying twice.
export function newIdempotencyKey() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") return globalThis.crypto.randomUUID();
  const b = new Uint8Array(16);
  globalThis.crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

// { data, error, loading, reload }. reload() resolves to { ok: true, data } or { ok: false, error }.
// A reload keeps the previous data on screen while the new one loads, and also
// when it fails (error is then set next to the old data).
export function useLoad(fn, deps) {
  const [st, setSt] = useState({ data: null, error: null, loading: true });
  const seq = useRef(0);
  const run = useCallback(() => {
    const mine = ++seq.current;
    setSt((s) => ({ ...s, loading: true }));
    return fn().then(
      (data) => {
        if (mine === seq.current) setSt({ data, error: null, loading: false });
        return { ok: true, data };
      },
      (error) => {
        if (mine === seq.current) setSt((s) => ({ data: s.data, error, loading: false })); // keep what was on screen
        return { ok: false, error }; // a failed read is reported as such, never as an empty answer
      },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    run();
    return () => {
      seq.current += 1;
    };
  }, [run]);
  return { ...st, reload: run };
}

// Which server state a read response describes. The hash alone is not enough: an application followed by a full
// revert returns to the same hash while the revision and the proposal statuses have moved on.
export const stampOf = (x) => (x && x.revision !== undefined && x.revision !== null ? `${x.revision}|${x.current_state_hash}` : null);

// Keeps the reads of one page in step with GET /state. Returns true while any of them describes another state
// than /state does (the page then says "updating").
export function useInStep(loads, state, askState, paused) {
  const want = stampOf(state);
  const stamps = loads.map((l) => stampOf(l.data));
  const key = `${stamps.join(",")}/${want}/${paused ? 1 : 0}`;
  useEffect(() => {
    if (paused || !want) return;
    let ask = false;
    loads.forEach((l, i) => {
      if (!l.data || !stamps[i] || stamps[i] === want) return;
      if (l.data.revision > state.revision) ask = true; // the page already saw a newer state than /state did
      else {
        l.reload();
        if (l.data.revision === state.revision) ask = true;
      }
    });
    if (ask) askState();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return Boolean(want) && loads.some((l, i) => l.data && stamps[i] && stamps[i] !== want);
}
