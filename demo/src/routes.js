// Single route table of the demo. main.jsx picks the app to mount from it, and each app builds its nav from it.
// Plain JS on purpose (no JSX, no browser globals at import time) so tests/ui/routes_unit.mjs can import it in node.

export const V8_APP = "v8";
export const LOOP_APP = "loop";
export const HOPMEND_APP = "hopmend";

// Lazy loaders for the apps that are split out of the main bundle. The v8 demo lives in main.jsx itself and is the
// fallback for every path that no prefix below claims.
export const APP_LOADERS = {
  [LOOP_APP]: () => import("./loop/LoopApp.jsx"),
  [HOPMEND_APP]: () => import("./hopmend/HopmendApp.jsx"),
};

// prefix: first path segment, matched as a whole segment ("/loop" and "/loop/x" match, "/loops" does not).
// label: nav text; a route without a label is reachable but not listed in the nav (e.g. /edge/<id>).
export const ROUTES = [
  { prefix: "/loop", app: LOOP_APP, label: "Loop" },
  { prefix: "/graph", app: LOOP_APP, label: "Graph" },
  { prefix: "/review", app: LOOP_APP, label: "Review" },
  { prefix: "/corrections", app: LOOP_APP, label: "Corrections" },
  { prefix: "/edge", app: LOOP_APP },
  { prefix: "/hopmend", app: HOPMEND_APP, label: "HopMend" },
];

function pathnameOf(path) {
  return String(path || "").split(/[?#]/)[0];
}

// The route entry that claims this path (query and hash are ignored), or null.
export function matchRoute(path) {
  const pathname = pathnameOf(path);
  return ROUTES.find((r) => pathname === r.prefix || pathname.startsWith(`${r.prefix}/`)) || null;
}

// Which app handles this path. Unknown paths fall to the v8 demo.
export function appForPath(path) {
  return matchRoute(path)?.app || V8_APP;
}

// Nav entries of one app, in table order: [{ to, label }].
export function navFor(app) {
  return ROUTES.filter((r) => r.app === app && r.label).map((r) => ({ to: r.prefix, label: r.label }));
}

// Nav highlight rule of the loop shell, kept as it was: a plain prefix test on the path without its query.
export function isNavActive(path, to) {
  return pathnameOf(path).startsWith(to);
}
