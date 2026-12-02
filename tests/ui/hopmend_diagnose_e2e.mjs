// Browser e2e of the no-answer-mode screen (/hopmend/diagnose) on a synthetic fictional graph ($0, no network, no models).
//
//   (cd demo && npm ci && npx playwright install chromium && npm run build)
//   node tests/ui/hopmend_diagnose_e2e.mjs      # from the repository root
//
// Builds the report with `hopmend diagnose` (tests/ui/make_diagnose_fixture.py), starts the server twice on 127.0.0.1 (--synthetic, once with
// --diagnose-report and once without) and checks in the browser: the stated limits, the per-cause sections with their status, counts and
// "precision not measured" lines, the candidate lists, the graph statistics, the empty state when no report is loaded, both themes;
// then the screen spec checks (docs/spec-hopmend-screens-20261129.md AC-7, AC-8, AC-10): tabs, the unvalidated-order sentence above the
// list, the human-review badge, no sideways scroll, and a 120-candidate report (tests/ui/make_many_candidates_fixture.py) drawn 50 at a time.
// Fails on any page error, console error or failed API call that the scenario did not ask for, and on any request to another host.
// Env: EP_PYTHON, EP_CHROME, EP_PLAYWRIGHT_MODULE (same meaning as hopmend_e2e.mjs).

import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..", "..");
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.EP_PLAYWRIGHT_MODULE || path.join(ROOT, "demo/node_modules/playwright"));
const PY = process.env.EP_PYTHON || (fs.existsSync(path.join(ROOT, ".venv/bin/python")) ? path.join(ROOT, ".venv/bin/python") : "python3");
const ENV = { ...process.env, PYTHONPATH: path.join(ROOT, "src"), PYTHONDONTWRITEBYTECODE: "1" };

let CHECKS = 0;
function check(cond, msg) {
  if (!cond) throw new Error(msg);
  CHECKS += 1;
  console.error(`[diagnose-e2e]   ok ${String(CHECKS).padStart(3, "0")}  ${msg}`);
}
const step = (m) => console.error(`[diagnose-e2e] ${m}`);

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function startServer(extra) {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const proc = spawn(PY, ["-m", "edgeprobation.hopmend.serve", "--synthetic", "--port", String(port), ...extra], { env: ENV, stdio: ["ignore", "inherit", "inherit"] });
  const until = Date.now() + 30000;
  while (Date.now() < until) {
    if (proc.exitCode !== null) throw new Error(`server exited with ${proc.exitCode}`);
    try {
      if ((await fetch(`${base}/api/hopmend/state`)).ok) return { base, proc };
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  proc.kill();
  throw new Error("server did not start in 30 s");
}

async function launch() {
  if (process.env.EP_CHROME) return chromium.launch({ headless: true, executablePath: process.env.EP_CHROME });
  try {
    return await chromium.launch({ headless: true });
  } catch (e) {
    const mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
    if (fs.existsSync(mac)) return chromium.launch({ headless: true, executablePath: mac });
    throw e;
  }
}

async function openPage(browser, base, problems, expect404) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
  await ctx.route("**/*", (route) => {
    const url = route.request().url();
    if (url.startsWith(`${base}/`)) return route.fallback();
    problems.push(`request to another host: ${url}`);
    return route.abort();
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(15000);
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    if (expect404 && /status of 404/.test(m.text())) return;
    problems.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    const expected = expect404 && r.status() === 404 && r.url().endsWith("/api/diagnose");
    if (r.url().includes("/api/") && r.status() >= 400 && !expected) problems.push(`HTTP ${r.status()} ${r.url()}`);
  });
  return page;
}

const problems = [];
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hopmend-diagnose-e2e-"));
const servers = [];
let browser;
try {
  const mk = spawnSync(PY, [path.join(ROOT, "tests/ui/make_diagnose_fixture.py"), tmp], { env: ENV, encoding: "utf8" });
  if (mk.status !== 0) throw new Error(`fixture failed: ${mk.stderr}`);
  check(/DET-REL: \d+ candidates/.test(mk.stdout) && /D1-BURIED: \d+ candidates/.test(mk.stdout), "the CLI prints a per-cause text summary");
  check(mk.stdout.includes("Limits:"), "the CLI summary states the limits");
  check(mk.stdout.includes("This order has not been validated"), "the CLI summary says the order has not been validated");
  const report = JSON.parse(fs.readFileSync(path.join(tmp, "diagnose-report.json"), "utf8"));
  browser = await launch();

  step("report loaded");
  const withReport = await startServer(["--diagnose-report", path.join(tmp, "diagnose-report.json")]);
  servers.push(withReport.proc);
  const page = await openPage(browser, withReport.base, problems, false);
  await page.goto(`${withReport.base}/hopmend`);
  await page.getByTestId("nav-diagnose").click();
  await page.getByTestId("dg-page").waitFor();
  check(new URL(page.url()).pathname === "/hopmend/diagnose", "the Diagnose tab opens /hopmend/diagnose");
  check((await page.getByTestId("dg-builder").textContent()) === "hippo", "the builder is shown");
  const limits = await page.getByTestId("dg-limits").textContent();
  check(/not verified errors/.test(limits) && /has not been measured/.test(limits), "limits: candidates are not verified errors, D1 precision not measured");
  for (const [id, key] of [["nodes", "nodes"], ["edges", "edges"], ["isolated", "isolated_nodes"], ["self_loops", "self_loops"]]) {
    const text = await page.getByTestId(`dg-stat-${id}`).textContent();
    check(text.includes(String(report.stats[key])), `statistic ${id} shows ${report.stats[key]}`);
  }
  check((await page.getByTestId("dg-stat-coverage").textContent()).includes(`${report.stats.passages_with_nodes} of ${report.stats.passages_total}`), "passage coverage is shown as with-node of total");
  for (const c of report.causes) {
    const sec = page.getByTestId(`dg-cause-${c.cause_id}`);
    check((await sec.getAttribute("data-status")) === c.status, `${c.cause_id}: status ${c.status}`);
    check((await page.getByTestId(`dg-count-${c.cause_id}`).textContent()).includes(`${c.count} candidates`), `${c.cause_id}: count ${c.count}`);
    check(/Precision has not been measured/.test(await page.getByTestId(`dg-limit-${c.cause_id}`).textContent()), `${c.cause_id}: says precision has not been measured`);
    check((await sec.locator("[data-testid='dg-row']").count()) === Math.min(c.shown, 50), `${c.cause_id}: ${Math.min(c.shown, 50)} rows listed`);
  }
  check(/Exploratory/.test(await page.getByTestId("dg-status-D1-BURIED").textContent()), "D1-BURIED is labelled exploratory");
  const d1rows = await page.getByTestId("dg-table-D1-BURIED").textContent();
  check(d1rows.includes("port qelm") && d1rows.includes("inside_name:qelm"), "a D1 candidate row names the host and the buried name");
  const d1 = report.causes.find((c) => c.cause_id === "D1-BURIED");
  const ev = page.getByTestId("dg-table-D1-BURIED").locator("[data-testid='dg-evidence']");
  check((await ev.count()) === d1.shown, "every listed D1 link has an evidence row");
  check((await ev.first().getByTestId("dg-review").textContent()) === d1.review && /0\.64-0\.80/.test(d1.review), "the D1 evidence row carries the human-review badge with the labeled-sample range");
  const host = await ev.first().getByTestId("dg-ev-host").textContent();
  const x = d1.candidates[0];
  check(host.includes(x.evidence.host_sentence) && (await ev.first().getByTestId("dg-ev-host").locator("mark").count()) >= 1, "the sentence with the long name is shown in full, the name marked");
  check((await ev.first().getByTestId("dg-ev-node").textContent()).includes(x.evidence.node_passage_text), "the linked node's passage is shown");
  check((await page.getByTestId("dg-table-DET-REL").locator("[data-testid='dg-evidence']").count()) === 0, "DET-REL rows have no D1 evidence row");
  check((await page.getByTestId("dg-table-DET-REL").textContent()).includes("ivo marr"), "a DET-REL candidate row is shown");
  for (const id of ["DET-REL", "D1-BURIED"]) {
    check(/This order has not been validated/.test(await page.getByTestId(`dg-listing-${id}`).textContent()), `${id}: the priority list says the order has not been validated`);
  }
  check(/one word 1/.test(await page.getByTestId("dg-rules-D1-BURIED").textContent()), "D1 counts by rule are shown");
  const reload = await page.reload();
  await page.getByTestId("dg-page").waitFor();
  check(reload.ok() && (await page.getByTestId("dg-page").isVisible()),"the screen survives a reload (own address)");
  for (const theme of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: theme });
    const bg = await page.getByTestId("dg-limits").evaluate((e) => getComputedStyle(e).backgroundColor);
    check(Boolean(bg), `limits box renders in ${theme} scheme`);
  }
  check((await page.getByTestId("dg-page").getByRole("heading", { level: 1 }).count()) === 1, "one level-one heading");

  step("screen spec AC-15: the word candidate is explained on the heading; Esc closes the gloss and stays on the page");
  const word = page.locator("[data-testid='gloss'][data-term='candidate']");
  check((await page.getByTestId("gloss").count()) === 1 && (await word.textContent()) === "Candidates", "the heading carries the one gloss of this screen");
  await word.focus();
  await page.getByTestId("gloss-tip").waitFor();
  check((await page.getByTestId("gloss-tip").textContent()) === "A place the detector marks for review. It is not a verified error.", "the gloss of candidate");
  await page.keyboard.press("Escape");
  await page.getByTestId("gloss-tip").waitFor({ state: "detached" });
  check(new URL(page.url()).pathname === "/hopmend/diagnose" && (await page.getByTestId("dg-page").isVisible()), "Esc closed the gloss and did not leave Candidates");

  step("screen spec AC-7: tabs, the unvalidated-order sentence above the list, the human-review badge on every buried-name candidate");
  check((await page.getByTestId("nav-diagnose").textContent()) === "Candidates" && (await page.getByTestId("dg-page").getByRole("heading", { level: 1 }).textContent()) === "Candidates for review (no answers used)", "the tab and the heading are named Candidates");
  check((await page.getByRole("tab").count()) === report.causes.length && (await page.getByRole("tablist").count()) === 1, "one tab per cause");
  check((await page.getByTestId("dg-tab-DET-REL").getAttribute("aria-selected")) === "true" && (await page.getByTestId("dg-cause-DET-REL").isVisible()) && !(await page.getByTestId("dg-cause-D1-BURIED").isVisible()), "the first tab is selected and only its panel is shown");
  const above = async (id) => page.evaluate((cid) => {
    const note = document.querySelector(`[data-testid='dg-notvalidated-${cid}']`);
    const list = document.querySelector(`[data-testid='dg-table-${cid}']`);
    return { visible: note.checkVisibility(), folded: Boolean(note.closest("details")), over: note.getBoundingClientRect().bottom <= list.getBoundingClientRect().top };
  }, id);
  let pos = await above("DET-REL");
  check(pos.visible && !pos.folded && pos.over, `DET-REL: the sentence about the unvalidated order is unfolded and above the list ${JSON.stringify(pos)}`);
  check((await page.getByTestId("dg-limits").evaluate((e) => e.tagName === "DETAILS" && !e.open)) && (await page.getByTestId("dg-page").textContent()).includes("A candidate is not a verified error."), "the limits are folded under a line that says a candidate is not a verified error");
  await page.getByTestId("dg-tab-DET-REL").focus();
  await page.keyboard.press("ArrowRight");
  check((await page.getByTestId("dg-tab-D1-BURIED").getAttribute("aria-selected")) === "true" && (await page.getByTestId("dg-cause-D1-BURIED").isVisible()) && !(await page.getByTestId("dg-cause-DET-REL").isVisible()), "the right arrow moves to the next tab");
  pos = await above("D1-BURIED");
  check(pos.visible && !pos.folded && pos.over, `D1-BURIED: the sentence about the unvalidated order is unfolded and above the list ${JSON.stringify(pos)}`);
  const badges = page.getByTestId("dg-cause-D1-BURIED").getByTestId("dg-review");
  const seen = await badges.evaluateAll((els) => els.filter((e) => e.checkVisibility()).map((e) => e.textContent));
  check(seen.length === Math.min(d1.shown, 50) && seen.every((t) => t === d1.review) && d1.review.startsWith("Human review required"), `every buried-name candidate shows the Human review required badge (${seen.length})`);
  await page.keyboard.press("ArrowLeft");
  check((await page.getByTestId("dg-tab-DET-REL").getAttribute("aria-selected")) === "true", "the left arrow moves back");

  step("screen spec AC-10: no sideways scroll at 560, 1024 and 1280 px");
  for (const width of [560, 1024, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    for (const id of report.causes.map((c) => c.cause_id)) {
      await page.getByTestId(`dg-tab-${id}`).click();
      const size = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
      check(size.scroll <= size.client, `Candidates (${id}) at ${width}px: scrollWidth ${size.scroll} <= clientWidth ${size.client}`);
    }
  }
  await page.setViewportSize({ width: 1360, height: 900 });

  step("screen spec AC-8: a report with 120 candidates per cause is drawn 50 at a time");
  const big = path.join(tmp, "many");
  const mkBig = spawnSync(PY, [path.join(ROOT, "tests/ui/make_many_candidates_fixture.py"), big, "120"], { env: ENV, encoding: "utf8" });
  if (mkBig.status !== 0) throw new Error(`many-candidates fixture failed: ${mkBig.stderr}`);
  const bigReport = JSON.parse(fs.readFileSync(path.join(big, "diagnose-report.json"), "utf8"));
  check(bigReport.causes.every((c) => c.shown === 120 && c.candidates.length === 120), "the fixture report lists 120 candidates for each cause");
  const withMany = await startServer(["--diagnose-report", path.join(big, "diagnose-report.json")]);
  servers.push(withMany.proc);
  const page3 = await openPage(browser, withMany.base, problems, false);
  await page3.goto(`${withMany.base}/hopmend/diagnose`);
  await page3.getByTestId("dg-page").waitFor();
  for (const id of ["DET-REL", "D1-BURIED"]) {
    await page3.getByTestId(`dg-tab-${id}`).click();
    const rows = page3.getByTestId(`dg-table-${id}`).getByTestId("dg-row");
    const showing = page3.getByTestId(`dg-showing-${id}`);
    const more = page3.getByTestId(`dg-more-${id}`);
    check((await rows.count()) === 50 && (await showing.textContent()) === "showing 1-50 of 120", `${id}: 50 of 120 candidates are drawn at first`);
    check((await more.textContent()) === "Show 50 more", `${id}: the button offers 50 more`);
    await more.click();
    check((await rows.count()) === 100 && (await showing.textContent()) === "showing 1-100 of 120" && (await more.textContent()) === "Show 20 more", `${id}: 100 after one press, 20 left`);
    await more.click();
    check((await rows.count()) === 120 && (await showing.textContent()) === "showing 1-120 of 120" && (await more.count()) === 0, `${id}: all 120 after two presses, and the button is gone`);
    check((await page3.getByTestId(`dg-count-${id}`).textContent()).includes("120 candidates"), `${id}: the count line keeps the report's total`);
    await page3.getByTestId(`dg-filter-${id}`).fill("velaab");
    check((await rows.count()) === 1 && (await showing.textContent()) === "showing 1-1 of 1" && (await page3.getByTestId(`dg-count-${id}`).textContent()).includes("120 candidates"), `${id}: Filter by name keeps the candidates with that text in a name; the total above stays`);
    await page3.getByTestId(`dg-filter-${id}`).fill("");
    check((await rows.count()) === 50, `${id}: clearing the filter goes back to the first 50`);
  }
  check((await page3.getByTestId("dg-cause-D1-BURIED").getByTestId("dg-review").evaluateAll((els) => els.filter((e) => e.checkVisibility()).length)) === 50, "each of the 50 buried-name candidates on screen shows the Human review required badge");

  step("no report loaded");
  const without = await startServer([]);
  servers.push(without.proc);
  const page2 = await openPage(browser, without.base, problems, true);
  await page2.goto(`${without.base}/hopmend/diagnose`);
  await page2.getByTestId("dg-none").waitFor();
  check(/No diagnose report is loaded/.test(await page2.getByTestId("dg-none").textContent()), "without a report the screen says none is loaded");
  check((await page2.getByTestId("dg-page").count()) === 0, "no report data is shown without a report");

  check(problems.length === 0, `no page error, console error, failed API call or foreign request (${problems.join(" | ")})`);
  console.error(`[diagnose-e2e] PASS ${CHECKS} checks`);
} catch (e) {
  console.error(`[diagnose-e2e] FAIL ${e.message}`);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  servers.forEach((p) => p.kill());
  fs.rmSync(tmp, { recursive: true, force: true });
}
