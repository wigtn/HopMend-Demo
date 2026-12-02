// Fixed display text of the enums in the HopMend contracts. Unknown codes are shown as the raw code, never hidden.

export const CAUSES = ["K5", "K4", "K1u", "K1a", "K0", "K2"];

// short is the display name (the manuscript's name of the cause); long is the one-line description.
export const CAUSE_TEXT = {
  K5: { short: "Missing relation", long: "Both ends of the hop are in the graph, but no edge states the relation between them." },
  K4: { short: "Mention boundary error", long: "An end of the hop only exists inside a longer node name." },
  K1u: { short: "Partial alignment", long: "An end of the hop only overlaps a node name; it is not aligned to a node." },
  K1a: { short: "Entity not extracted", long: "An end of the hop is named in the passage but has no node. Outside the repair scope." },
  K0: { short: "Data defect", long: "An end of the hop does not occur in the passage text (data or string-rule limit)." },
  K2: { short: "Entity split", long: "Two hops meet at the same entity, but the graph holds it as two separate nodes." },
  K10: { short: "Passage not extracted", long: "The hop passage has no extraction at all." },
};

// Causes HopMend does not repair.
export const OUT_OF_SCOPE_CAUSES = ["K1a", "K0", "K10"];

export const REACH_MODES = ["FORWARD", "BOTH", "PASSAGE", "SEARCH"];

export const REACH_NAME = {
  FORWARD: "Follow relations forward",
  BOTH: "Follow relations either way",
  PASSAGE: "Read the hop passages",
  SEARCH: "Search by name",
};

// The same four ways of reading, as they read inside a sentence ("Still answerable by: ...").
export const REACH_PHRASE = {
  FORWARD: "following relations forward",
  BOTH: "following relations either way",
  PASSAGE: "reading the hop passages",
  SEARCH: "searching by name",
};

export const REACH_TEXT = {
  FORWARD: "Every hop has a directed edge and every bridge reuses a node.",
  BOTH: "Every hop has an edge in either direction and every bridge reuses a node.",
  PASSAGE: "No edge needed: both ends of each hop are aligned in the hop passage.",
  SEARCH: "No edge or shared node needed: every hop end can be found by name.",
};

export const REACH_BASIS_TEXT = {
  computed: { short: "Recomputed on the current graph", long: "Recomputed by this server on the current graph state." },
  static: { short: "From the break report, not recomputed", long: "Read from the break report; not recomputed after repairs." },
};

// Readers this screen does not compute on the sample (spec 7).
export const NOT_COMPUTED_READERS = ["PPR retrieval", "Path-following agent", "QA success"];

export const ENDPOINT_NAME = {
  ALIGNED: "Has a node",
  EMBEDDED: "Only inside a longer node name",
  PARTIAL: "Only part of a node name",
  ABSENT: "No node",
  K0: "Name not in the passage",
};

export const ENDPOINT_TEXT = {
  ALIGNED: "A graph node is aligned to this entity.",
  EMBEDDED: "No aligned node; a longer node name contains the entity name.",
  PARTIAL: "No aligned node; a node name is only a part of the entity name.",
  ABSENT: "No node, although the entity name occurs in the passage.",
  K0: "The entity name does not occur in the passage text.",
};

export const BRIDGE_TEXT = {
  shared: "Both hops use the same node for this entity.",
  K2: "The two hops use different nodes for this entity (split entity).",
  undetermined: "Not determined: a hop next to this bridge is broken, so the server does not decide it.",
};

export const P3_TEXT = {
  unknown: "not yet labeled",
  not_evaluated: "not evaluated",
  failed: "precision gate failed",
  passed: "precision gate passed",
};

export const GATE_NAME = {
  HUMAN_ONLY: "Needs your approval",
  AUTO_ELIGIBLE: "Needs your approval (eligible in its labeled scope)",
};

export const GATE_TEXT = {
  HUMAN_ONLY: "An operator must approve each application. Automatic application is off.",
  AUTO_ELIGIBLE: "Marked eligible inside its labeled scope, but automatic application is off here: each application still needs a separate operator approval.",
};

export const PROPOSAL_STATUS_TEXT = { PROPOSED: "proposed", APPLIED: "applied", PARTIALLY_REVERTED: "partly reverted", REVERTED: "reverted" };

// Why a proposal that is not PROPOSED cannot be applied (the server answers 409 BAD_TRANSITION).
export const NOT_APPLICABLE_TEXT = {
  APPLIED: "Already applied. To undo it, revert its event.",
  PARTIALLY_REVERTED: "Some of its edits are reverted and the rest are still in the graph. It cannot be applied again; revert the remaining edits from its event.",
  REVERTED: "Reverted. Applying a reverted proposal again is not supported.",
};

// What the graph behind the chains is. These are fixed sentences: nothing here prints the raw value the server sent.
export const SCOPE_TEXT = {
  "exported-subgraph": "Judged again on the exported subgraph, which is smaller than the graph the chains came from: chain judgments, causes and reach here can differ from a full-graph run.",
  "full-graph": "Judged on the full graph.",
};

export const SCOPE_UNKNOWN_TEXT = "Which graph the chains on this screen were judged on cannot be confirmed: the server reported no known judgment scope for this sample.";

// What to say about the graph the chains were judged on. A synthetic fixture on the full graph needs no note; a sample that is not
// a synthetic fixture must report exported-subgraph, and anything else (missing, null, unknown value) is shown as unconfirmed.
export function scopeNotice(state) {
  if (!state || !state.sample) return null;
  const scope = state.judgment_scope;
  if (scope === "exported-subgraph") return { kind: "subgraph", text: SCOPE_TEXT[scope] };
  if (state.source === "user-sample" && scope === "full-graph") return { kind: "full", text: "Judged on the graph you gave." };
  if (state.synthetic === true && (scope === undefined || scope === null || scope === "full-graph")) return null;
  return { kind: "unknown", text: SCOPE_UNKNOWN_TEXT };
}

export const KIND_TEXT = { R1_MERGE: "Merge two nodes", R2_ADD: "Add a relation" };
// The same kinds as something that was done (History).
export const KIND_DONE_TEXT = { R1_MERGE: "Merged two nodes", R2_ADD: "Added a relation" };

export const METRIC_TEXT = {
  p1_hop_cause_match: "Scorer agreement with people on hop causes",
  p1_flag_match: "Scorer agreement with people on one cause",
  p1_gold_link_recovery: "Gold links recovered by the scorer",
  p2_cause_share: "Share of broken chains that need this cause",
  k5_hop_coverage: "Missing-relation hops covered by the proposal generator",
  chain_recovery: "Chains connected by the proposed repairs",
  p3_precision: "Precision of a repair kind, per annotator",
};

export const METRIC_STATUS_TEXT = {
  unknown: "unknown",
  not_evaluated: "not evaluated",
  fixed: "fixed",
  conditional: "conditional",
  failed: "failed",
  passed: "passed",
};

export const BASIS_TEXT = {
  registered_rule: "registered rule",
  sensitivity: "sensitivity",
  additional_analysis: "additional analysis",
  reference_only: "reference only",
};

export const CAVEAT_TEXT = {
  P1_ADJUDICATOR_DELEGATED: { short: "Adjudication delegated", long: "The adjudication step of P1 was delegated. The value is conditional, not an unconditional pass." },
  P1_NEW_UNSURE: { short: "Unsure labels", long: "Unsure labels change the count. The unsure-excluded and unsure-counted values are reported side by side." },
  S2_PRE_DETECTOR_PROPOSALS: { short: "Pre-detector proposals", long: "The proposals come from the s2 generator and predate the current detector." },
  K2_REFERENCE_ONLY: { short: "K2 reference only", long: "The K2 figure is a reference value and has not been verified." },
  R1_NOT_EVALUATED: { short: "R1 not evaluated", long: "Merge repairs (R1) have not been evaluated." },
  B_EXCLUDED: { short: "Judgment B excluded", long: "Judgment set B is not included in this figure." },
  A_ONLY_ADDITIONAL: { short: "Judgment A, additional", long: "Judgment set A only, reported as an additional analysis." },
  SUBSET_ONLY: { short: "Subset only", long: "Computed on a subset, not on the full set." },
};

// What the operator can do about each refusal (spec 4.7 error table).
export const ERROR_GUIDE = {
  BAD_REQUEST: "The request was not accepted. Reload the page and try again.",
  READ_ONLY: "This server is read-only. Restart it with --operator-out <dir> to apply or revert repairs.",
  NOT_FOUND: "The item no longer exists on the server. Reload the list.",
  STALE_PREVIEW: "The graph changed after this preview was made. Request a new preview, check it, then approve again.",
  TAMPERED_PREVIEW: "The preview hash does not match the sealed preview. Request a new preview.",
  NO_OP: "This change is already in the graph, so there is nothing to apply.",
  BAD_TRANSITION: "This step is not allowed from the current state: the proposal or edit was already applied or reverted. Applying a reverted proposal again is not supported.",
  PROPOSAL_CONFLICT: "This proposal touches a mention or edge that another change already uses. Apply the proposals one at a time.",
  PARTIAL_EVENT: "This edit cannot be reverted alone because it shares changed rows with other edits of the same event. Revert the whole event instead.",
  REVERT_CONFLICT: "A later change touched the same rows. Revert the later event first, then this one.",
  RUN_MISMATCH: "The proposal belongs to a different run than the one this server loaded.",
  IDEMPOTENCY_CONFLICT: "The same request key was already used for a different request. Request a new preview and approve again.",
  LOCK_TIMEOUT: "Another change is being written and did not finish in time. Nothing was applied. Wait a moment and try again.",
  WRITE_DISABLED: "Writes are disabled after an uncertain write. Reload the state and check the events, then restart the service.",
  RECOVERY_FAILED: "The server could not restore its recorded events. Stop using this run and check the operator output directory.",
  RESULT_UNCERTAIN: "The server could not confirm that the write finished. The event may already be on disk. Do not repeat the action: reload the state and check the events, then restart the service.",
  IO_ERROR: "The server could not read or write its files. Nothing was changed. Check the operator output directory, then retry.",
  INTERNAL: "The server hit an unexpected error. Reload to see the current state before trying again.",
  TOO_LARGE: "The request was larger than the server accepts.",
  METHOD_NOT_ALLOWED: "This address does not accept that kind of request.",
  NETWORK: "The server could not be reached. Check that it is still running, then retry.",
};

export function errorGuide(error) {
  if (!error) return "";
  return ERROR_GUIDE[error.code] || "The server refused the request.";
}

export const short = (hash, n = 10) => (hash ? String(hash).slice(0, n) : "");

export function chainState(chain) {
  if (chain.status === "excluded") return "excluded";
  return chain.connected ? "connected" : "broken";
}

// Why nothing can be applied or reverted right now, from GET /state; null when writing is possible.
export function writeBlock(state) {
  if (!state) return { code: "UNKNOWN", text: "The server state is not known yet." };
  if (state.write_disabled) return { code: "WRITE_DISABLED", text: "Writes are disabled after an uncertain write. Reload the state and check the events, then restart the service." };
  if (state.writable === false || state.read_only) return { code: "READ_ONLY", text: "This server is read-only: repairs can be previewed but not applied or reverted. Restart it with --operator-out <dir>." };
  return null;
}

// What one application did to one chain, read from the sealed preview's paths_before / paths_after.
export const RESULT_CLASS_TEXT = {
  full: "full recovery: the chain goes from broken to connected",
  partial: "partial improvement: fewer breaks on the path, the chain stays broken",
  none: "no change in connection",
  unknown: "not known for this chain",
};

// What remains broken on one chain after a previewed or applied repair, from its paths_after row: the hops that still
// have no relation (with their causes) and the places where two hops meet at a split entity. Empty when connected.
export function remainingBreaks(after) {
  if (!after || after.connected) return [];
  const hops = after.hops || [];
  const no = (id) => hops.findIndex((h) => h.hop_id === id) + 1;
  const names = (tags) => (tags || []).map(causeInSentence).join(", ");
  return [
    ...hops.map((h, i) => ({ h, n: i + 1 })).filter((x) => !x.h.fact).map((x) => `hop ${x.n} (${names(x.h.tags) || "no relation"})`),
    ...(after.bridges || []).filter((b) => b.state === "K2").map((b) => `hops ${no(b.left)} and ${no(b.right)} (${causeInSentence("K2")})`),
  ];
}

// One sentence for a repair that leaves the chain broken; "" when the chain is connected after it or the row is unknown.
export function staysBrokenText(after) {
  if (!after || after.connected) return "";
  const left = remainingBreaks(after);
  return left.length ? `This repair does not connect the chain. Still broken after it: ${left.join("; ")}.` : "This repair does not connect the chain: it stays broken.";
}

// About screen, when the sample carries no research summary rows.
export const RESEARCH_POINTER = "Research results are in the paper (Table 1) and are not computed by this screen.";

// Plain-words meaning of the working words of the screens (the Gloss popups and the table on About). The words
// themselves are not renamed: the manuscript and the usability tasks use them.
export const GLOSS_ORDER = ["chain", "hop", "relation", "node", "passage", "candidate"];
export const GLOSS = {
  chain: "The facts that answer one question, in order. Each fact is one hop.",
  hop: "One fact in the chain: a relation between two entities, stated in one passage.",
  relation: 'An edge of the graph: how two entities are linked, for example "lies on".',
  node: "An entity as the graph stores it. A hop needs a node at both ends.",
  passage: "The source text the graph was built from.",
  candidate: "A place the detector marks for review. It is not a verified error.",
};

// Display text of one code. kind: cause | reach | endpoint | repair | gate | status. A code that is not in the tables is
// shown as the raw code (known: false), never hidden.
const TERM_TABLES = {
  cause: (c) => (CAUSE_TEXT[c] ? { name: CAUSE_TEXT[c].short, long: CAUSE_TEXT[c].long } : null),
  reach: (c) => (REACH_NAME[c] ? { name: REACH_NAME[c], long: REACH_TEXT[c] } : null),
  endpoint: (c) => (ENDPOINT_NAME[c] ? { name: ENDPOINT_NAME[c], long: ENDPOINT_TEXT[c] } : null),
  repair: (c) => (KIND_TEXT[c] ? { name: KIND_TEXT[c], long: "" } : null),
  gate: (c) => (GATE_NAME[c] ? { name: GATE_NAME[c], long: GATE_TEXT[c] } : null),
  status: (c) => (PROPOSAL_STATUS_TEXT[c] ? { name: PROPOSAL_STATUS_TEXT[c], long: "" } : null),
};

export function termText(kind, code) {
  const hit = TERM_TABLES[kind] ? TERM_TABLES[kind](code) : null;
  return hit ? { ...hit, known: true } : { name: String(code), long: "", known: false };
}

const lowerFirst = (s) => (s ? s.charAt(0).toLowerCase() + s.slice(1) : s);
// A cause name as it reads inside a sentence.
export const causeInSentence = (code) => (CAUSE_TEXT[code] ? lowerFirst(CAUSE_TEXT[code].short) : String(code));

// The words on a broken hop, in the hop row and on the graph line. A hop with an end that only exists inside a longer node name
// is named by that cause; every other broken hop (a missing relation, or no cause tag) reads "no relation".
export const brokenHopText = (tags) => ((tags || []).includes("K4") ? causeInSentence("K4") : "no relation");

// Ways of reading that still get through a chain, as one sentence (the fourth line of a chain card).
export function reachSentence(chain) {
  const on = REACH_MODES.filter((m) => chain.reach && chain.reach[m]);
  if (on.length === 0) return "Not answerable by any of the four ways of reading checked here.";
  return `Still answerable by: ${on.map((m) => REACH_PHRASE[m]).join(", ")}`;
}

// The current state of a chain as sentence parts: strings and { cause } items (drawn as a cause name). Everything here
// is read from the chain row the server sent; nothing about the state before repairs is said (that is baselineParts).
export function verdictParts(chain) {
  if (chain.status === "excluded") return ["Excluded from scoring."];
  const base = chain.baseline;
  if (chain.connected) return [base && !base.connected ? "Connected by a repair." : "Every hop has a relation in the graph."];
  const hops = chain.hops || [];
  const broken = hops.map((h, i) => ({ h, n: i + 1 })).filter((x) => !x.h.fact);
  const splits = (chain.bridges || []).filter((b) => b.state === "K2");
  const causes = (list) => list.flatMap((c, i) => (i ? [", ", { cause: c }] : [{ cause: c }]));
  if (broken.length === 1 && splits.length === 0) {
    const { h, n } = broken[0];
    const tag = h.tags[0];
    if (!tag) return [`Hop ${n} has no relation between ${h.a} and ${h.b}.`];
    if (tag === "K5") return [`Hop ${n} has no relation between ${h.a} and ${h.b} (`, { cause: tag }, ")."];
    const end = h.a_status !== "ALIGNED" ? h.a : h.b_status !== "ALIGNED" ? h.b : h.a;
    return [`Hop ${n} is broken at ${end}: `, { cause: tag }, "."];
  }
  if (broken.length === 0 && splits.length === 1) {
    const b = splits[0];
    const n = hops.findIndex((h) => h.hop_id === b.left) + 1;
    return [`Hops ${n} and ${n + 1} meet at ${b.entity}, but the graph holds it as two nodes (`, { cause: "K2" }, ")."];
  }
  const k = broken.length + splits.length;
  if (k === 0) return chain.need.length ? ["The chain is not connected: ", ...causes(chain.need), "."] : ["The chain is not connected in the graph."];
  return chain.need.length ? [`${k} breaks on the path: `, ...causes(chain.need), "."] : [`${k} breaks on the path.`];
}

// The state before any repair, as sentence parts; shown only when it differs from the current state.
export function baselineParts(chain) {
  const base = chain.baseline;
  if (!base) return [];
  const need = base.need || [];
  const head = `Before repairs: ${base.connected ? "connected" : "broken"}`;
  if (!need.length) return [`${head}.`];
  return [`${head} (`, ...need.flatMap((c, i) => (i ? [", ", { cause: c }] : [{ cause: c }])), ")."];
}

// verdictParts as plain text (aria labels, tests of the wording).
export function verdictText(chain) {
  return verdictParts(chain).map((p) => (typeof p === "string" ? p : causeInSentence(p.cause))).join("");
}

// About screen: where the cause scorer was compared with people. Fixed text copied from Table 1 of the manuscript
// (paper/hopmend-draft-20261124.md); it is the same for every sample and nothing here is computed.
export const SCORER_CHECK = {
  title: "Where the cause scorer was checked against people",
  lead: "Two annotators, working separately, picked the node for each hop end on development chains. The causes the scorer assigned were compared with the causes computed from their reconciled choices.",
  fixed: "These values are from the paper (Table 1), not from the sample loaded here; the table is the same for every sample.",
  columns: ["Dataset and graph builder", "Scorer version", "Agreement with two annotators", "Under the sensitivity count", "Result"],
  rows: [
    { build: "MuSiQue, HippoRAG 2 (authors' graph)", scorer: "v1", agreement: "85/99 = 0.859", sensitivity: "85/101 = 0.842 (below 0.85)", result: "passed", verdict: "passed (registered rule)" },
    { build: "MuSiQue, LightRAG", scorer: "v2", agreement: "88/101 = 0.871", sensitivity: "86/101 = 0.851", result: "passed", verdict: "passed (registered rule)" },
    { build: "MuSiQue, LlamaIndex", scorer: "v2", agreement: "76/102 = 0.745", sensitivity: "76/102 = 0.745 (same)", result: "not-passed", verdict: "not passed" },
    { build: "2WikiMultihopQA, LightRAG", scorer: "v1", agreement: "77/100 = 0.77", sensitivity: "none", result: "not-passed", verdict: "not passed" },
    { build: "2WikiMultihopQA, HippoRAG 2 (our extraction)", scorer: "v2", agreement: "89/102 = 0.873", sensitivity: "none", result: "passed", verdict: "passed (registered rule)" },
  ],
  note: "The threshold is 0.85 and was registered before the annotations were collected. Cause shares are reported only for builds that passed. On the 2WikiMultihopQA HippoRAG 2 build the scorer marks more breaks than people did (3 of 7 missing-relation hops and 3 of 10 mention-boundary hops were confirmed), so its cause shares are given only in the paper's appendix, with that caveat.",
};
