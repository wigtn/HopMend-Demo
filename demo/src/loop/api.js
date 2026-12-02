export class ApiError extends Error {
  constructor(code, message, status) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

// label provenance (S9): the server records labels sent with this header as source "ui", others as "api"
const CLIENT_HEADER = { "X-Loop-Client": "ui" };

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...CLIENT_HEADER },
    ...options,
  });
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const detail = body && Array.isArray(body.detail) ? body.detail.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ") : null;
    const err = body && body.error ? body.error : { code: `HTTP_${res.status}`, message: detail || res.statusText || "request failed" };
    throw new ApiError(err.code, err.message, res.status);
  }
  return body;
}

const q = (params) => {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") s.set(k, String(v));
  });
  const str = s.toString();
  return str ? `?${str}` : "";
};

export const api = {
  state: () => request("/api/loop/state"),
  graph: (p) => request(`/api/loop/graph${q(p)}`),
  nodes: (round, text) => request(`/api/loop/nodes${q({ round, q: text })}`),
  conflicts: (round) => request(`/api/loop/conflicts${q({ round, sort: "impact_loop" })}`),
  card: (id, round) => request(`/api/loop/conflicts/${encodeURIComponent(id)}/card${q({ round })}`),
  corrections: () => request("/api/loop/corrections"),
  recheckFlags: (round) => request(`/api/loop/recheck-flags${q({ round })}`),
  reviewQueue: (round, limit) => request(`/api/loop/review-queue${q({ round, limit })}`),
  // review-queue actions (r7r D5): one DEPRECATE transaction per edge (preview -> commit), or an append-only KEEP note
  deprecatePreview: (edgeId) =>
    request("/api/loop/review-queue/deprecate/preview", { method: "POST", body: JSON.stringify({ edge_id: edgeId }) }),
  deprecateCommit: (edgeId, previewHash) =>
    request("/api/loop/review-queue/deprecate/commit", {
      method: "POST",
      body: JSON.stringify({ edge_id: edgeId, preview_hash: previewHash }),
    }),
  keepEdge: (edgeId, round, note) =>
    request("/api/loop/review-queue/keep", { method: "POST", body: JSON.stringify({ edge_id: edgeId, round, note: note || null }) }),
  edges: (round, text) => request(`/api/loop/edges${q({ round, q: text })}`),
  history: (id) => request(`/api/loop/edges/${encodeURIComponent(id)}/history`),
  // opts: {} = whole event; { edit_ids: [...] } = those edits only; { remaining: true } = edits not reverted yet
  revertPreview: (eventId, opts = {}) =>
    request("/api/loop/revert/preview", { method: "POST", body: JSON.stringify({ event_id: eventId, ...opts }) }),
  gate: (round) => request(`/api/loop/gate${q({ round })}`),
  gateLabel: (round, stratum, itemId, label) =>
    request("/api/loop/gate/label", { method: "POST", body: JSON.stringify({ round, stratum, item_id: itemId, label }) }),
  gateProgress: () => request("/api/loop/gate/progress"),
  gatePreview: (round) => request("/api/loop/gate/preview", { method: "POST", body: JSON.stringify({ round }) }),
  gateCommit: (round, previewHash) =>
    request("/api/loop/gate/commit", { method: "POST", body: JSON.stringify({ round, preview_hash: previewHash }) }),
  revertCommit: (eventId, previewHash, opts = {}) =>
    request("/api/loop/revert/commit", {
      method: "POST",
      body: JSON.stringify({ event_id: eventId, preview_hash: previewHash, ...opts }),
    }),
};
