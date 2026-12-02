// Browser e2e of a sample made by `hopmend analyze` from the invented example input, and of the export of applied repairs ($0, no network, no models).
//
//   (cd demo && npm ci && npx playwright install chromium && npm run build)
//   node tests/ui/hopmend_analyze_e2e.mjs      # from the repository root
//
// For each graph form (a row file, a LightRAG working directory): `hopmend example` writes the input, `hopmend analyze` makes the sample, the
// server starts on 127.0.0.1 with a new operator directory, and the browser opens the broken chain, previews its repair, approves it, exports
// the applied repairs from History (the downloaded file must hold the relation), reverts the repair and exports again (the record must be
// flagged as reverted). Also checked: the sample is not shown as synthetic, a chain without a proposal says so, About opens.
// Needs nothing outside this file, the product package and demo/ (no helper script). Fails on any page error, console error, failed API call
// or request to another host.
// Env: EP_PYTHON, EP_CHROME, EP_PLAYWRIGHT_MODULE (same meaning as hopmend_diagnose_e2e.mjs); EP_STATIC_DIR (a built UI directory, default demo/dist).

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
const STATIC = process.env.EP_STATIC_DIR || path.join(ROOT, "demo/dist");
const HOPMEND = ["-m", "edgeprobation.hopmend.serve"];

let CHECKS = 0;
function check(cond, msg) {
  if (!cond) throw new Error(msg);
  CHECKS += 1;
  console.error(`[analyze-e2e]   ok ${String(CHECKS).padStart(3, "0")}  ${msg}`);
}
const step = (m) => console.error(`[analyze-e2e] ${m}`);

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

function run(args) {
  return spawnSync(PY, [...HOPMEND, ...args], { env: ENV, encoding: "utf8", cwd: ROOT });
}

async function startServer(sample, operatorOut) {
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  const args = [...HOPMEND, "--sample", sample, "--operator-out", operatorOut, "--static-dir", STATIC, "--port", String(port)];
  const proc = spawn(PY, args, { env: ENV, cwd: ROOT, stdio: ["ignore", "inherit", "inherit"] });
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

async function openPage(browser, base, problems) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 }, acceptDownloads: true });
  await ctx.route("**/*", (route) => {
    const url = route.request().url();
    if (url.startsWith(`${base}/`) || url.startsWith("blob:")) return route.fallback();
    problems.push(`request to another host: ${url}`);
    return route.abort();
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(15000);
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    if (r.url().includes("/api/") && r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.url()}`);
  });
  return page;
}

// Press the export button and read the file the browser saved.
async function exportFromHistory(page, dir, name) {
  const [download] = await Promise.all([page.waitForEvent("download"), page.click("[data-testid='export-repairs']")]);
  const target = path.join(dir, name);
  await download.saveAs(target);
  return { file: download.suggestedFilename(), doc: JSON.parse(fs.readFileSync(target, "utf8")) };
}

const FORMS = [
  { builder: "hippo", graph: "rows.jsonl", subject: "alma vale", object: "river teth", subjectId: "h:alma vale" },
  { builder: "lightrag", graph: "lightrag", subject: "Alma Vale", object: "River Teth", subjectId: "Alma Vale" },
];

const problems = [];
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hopmend-analyze-e2e-"));
const servers = [];
let browser;
try {
  check(fs.existsSync(path.join(STATIC, "index.html")), "the built screens exist (demo/dist, or EP_STATIC_DIR)");
  const ex = path.join(tmp, "example");
  const mk = run(["example", ex]);
  if (mk.status !== 0) throw new Error(`hopmend example failed: ${mk.stderr}`);
  check(["passages.jsonl", "rows.jsonl", "chains.json", "proposals.json", "lightrag/graph_chunk_entity_relation.graphml"].every((f) => fs.existsSync(path.join(ex, f))), "hopmend example writes the input files of both graph forms");
  const help = run(["analyze", "--help"]);
  check(help.status === 0 && /three of five graph builds/.test(help.stdout) && /unverified/.test(help.stdout), "analyze --help says what the cause scorer was checked on and that causes on other data are unverified");
  check(/makes no\s+repair proposal of its own/.test(help.stdout) && /never writes to your graph files/.test(help.stdout), "analyze --help says it proposes no repair and never writes to the graph files");
  const refused = run(["analyze", "--graph", path.join(ex, "rows.jsonl"), "--builder", "hippo", "--passages", path.join(ex, "passages.jsonl"), "--chains", path.join(ex, "proposals.json"), "--out", path.join(tmp, "refused")]);
  check(refused.status === 2 && /proposals\.json/.test(refused.stderr) && !fs.existsSync(path.join(tmp, "refused")), "a wrong chains file is refused with its file name and leaves no output directory");
  browser = await launch();

  for (const form of FORMS) {
    step(`graph form: ${form.builder}`);
    const sample = path.join(tmp, `sample-${form.builder}`);
    const made = run(["analyze", "--graph", path.join(ex, form.graph), "--builder", form.builder, "--passages", path.join(ex, "passages.jsonl"),
      "--chains", path.join(ex, "chains.json"), "--proposals", path.join(ex, "proposals.json"), "--out", sample]);
    if (made.status !== 0) throw new Error(`hopmend analyze failed: ${made.stderr}`);
    check(/4 chains \(1 connected, 3 broken\), 3 proposals/.test(made.stdout), `${form.builder}: analyze reports 4 chains, 1 connected, 3 broken, 3 proposals`);
    check(/unverified/.test(made.stdout), `${form.builder}: analyze says the causes are unverified on this data`);
    const manifest = JSON.parse(fs.readFileSync(path.join(sample, "manifest.json"), "utf8"));
    check(manifest.source === "user-sample" && manifest.synthetic === false && manifest.provenance.dev_qids_sha256 === null, `${form.builder}: the sample says it was made from a user's files (not synthetic, no research question list)`);
    const graphBefore = fs.readFileSync(path.join(ex, form.graph === "lightrag" ? "lightrag/graph_chunk_entity_relation.graphml" : form.graph), "utf8");

    const srv = await startServer(sample, path.join(tmp, `operator-${form.builder}`));
    servers.push(srv.proc);
    const page = await openPage(browser, srv.base, problems);

    await page.goto(`${srv.base}/hopmend`);
    await page.waitForSelector("[data-testid='chain-card-syn-001']");
    check((await page.textContent("[data-testid='sum-total']")).trim() === "4" && (await page.textContent("[data-testid='sum-broken']")).trim() === "3", `${form.builder}: the list shows 4 chains, 3 broken`);
    const banner = await page.textContent("[data-testid='sample-banner']");
    check(banner.includes("Your own data: the cause scorer was not checked on it, and nothing here is a paper result.") && !/Synthetic/i.test(banner), `${form.builder}: the banner says the data is the user's own, the scorer unchecked on it, and nothing a paper result ("${banner}")`);
    const scope = page.getByTestId("scope-banner");
    check((await scope.textContent()) === "Judged on the graph you gave." && (await scope.getAttribute("data-kind")) === "full", `${form.builder}: the scope line says the chains were judged on the graph the user gave`);

    await page.goto(`${srv.base}/hopmend/chains/syn-002`);
    await page.waitForSelector("[data-testid='chain-detail']");
    check(await page.isVisible("[data-testid='no-proposal']"), `${form.builder}: a chain without a proposal says that no repair is proposed`);

    await page.goto(`${srv.base}/hopmend/chains/syn-001`);
    await page.waitForSelector("[data-testid='proposal-add-teth']");
    check((await page.getAttribute("[data-testid='proposal-add-teth']", "data-status")) === "PROPOSED", `${form.builder}: the broken chain shows the user's proposal`);
    check((await page.textContent("[data-testid='evidence-mark']")).includes("The village lies on the River Teth."), `${form.builder}: the evidence sentence is marked in its passage`);
    check((await page.textContent("[data-testid='hop-passage']")).length > 0, `${form.builder}: the broken hop shows its passage`);
    await page.click("[data-testid='preview-repair']");
    await page.waitForSelector("[data-testid='apply-panel']");
    check((await page.getAttribute("[data-testid='preview-class-syn-001']", "data-class")) !== null, `${form.builder}: the preview says what the repair does to the chain`);
    await page.click("[data-testid='approve']");
    await page.waitForSelector("[data-testid='apply-result']");
    const live = await (await fetch(`${srv.base}/api/hopmend/chains/syn-001`)).json();
    check(live.chain.connected === true, `${form.builder}: after approval the chain is connected`);

    await page.goto(`${srv.base}/hopmend/events`);
    await page.waitForSelector("[data-testid='event-add-teth']");
    check(/never writes to your graph files/.test(await page.textContent("[data-testid='export-panel']")), `${form.builder}: History says the workbench never writes to the graph files`);
    const first = await exportFromHistory(page, tmp, `export-1-${form.builder}.json`);
    check(first.file === "hopmend-applied-repairs.json", `${form.builder}: the export is saved as hopmend-applied-repairs.json`);
    check(first.doc.format === "hopmend-applied-repairs" && first.doc.version === 1 && first.doc.sample.run_id === manifest.run_id, `${form.builder}: the file names its format, version and the sample run`);
    check(first.doc.count.applied === 1 && first.doc.count.in_effect === 1 && first.doc.count.reverted === 0, `${form.builder}: one applied repair, in effect`);
    const rec = first.doc.repairs[0];
    check(rec.kind === "add_relation" && rec.relation.subject === form.subject && rec.relation.relation === "lies on" && rec.relation.object === form.object && rec.relation.passage_id === "p1", `${form.builder}: the record holds the applied relation and its passage`);
    check(rec.relation.subject_source_node_id === form.subjectId, `${form.builder}: the record gives the node id of the user's graph`);
    check(rec.evidence[0].text_span === "The village lies on the River Teth." && rec.in_effect === true && rec.reverted === false, `${form.builder}: the record holds the evidence text and is not flagged as reverted`);
    check(first.doc.sample.base_state_hash === manifest.base_state_hash && rec.state_hash_before === manifest.base_state_hash && first.doc.current_state_hash === rec.state_hash_after, `${form.builder}: the base and current graph state hashes are in the file`);
    check(/never writes to your graph files/.test(first.doc.note), `${form.builder}: the file itself says the graph files are never written`);
    await page.waitForSelector("[data-testid='export-result'][data-applied='1'][data-in-effect='1']");
    check(true, `${form.builder}: the screen confirms what was exported`);

    await page.click("[data-testid='event-add-teth']");
    await page.waitForSelector("[data-testid='revert-panel']");
    await page.click("[data-testid='revert-preview-btn']");
    await page.click("[data-testid='revert-commit']");
    await page.waitForSelector("[data-testid='revert-result'][data-confirmed='yes']");
    await page.waitForSelector("[data-testid='event-add-teth'][data-state='reverted']");
    const second = await exportFromHistory(page, tmp, `export-2-${form.builder}.json`);
    const rec2 = second.doc.repairs[0];
    check(second.doc.count.applied === 1 && second.doc.count.in_effect === 0 && second.doc.count.reverted === 1, `${form.builder}: after the revert the export counts no repair in effect`);
    check(rec2.event_id === rec.event_id && rec2.reverted === true && rec2.in_effect === false && rec2.revert_event_ids.length === 1, `${form.builder}: the record of the repair is flagged as reverted and names the revert event`);
    check(second.doc.current_state_hash === manifest.base_state_hash, `${form.builder}: the graph state is back at the base state`);
    const direct = await (await fetch(`${srv.base}/api/hopmend/export`)).json();
    check(JSON.stringify(direct.repairs) === JSON.stringify(second.doc.repairs), `${form.builder}: GET /api/hopmend/export returns the same records as the button`);

    await page.goto(`${srv.base}/hopmend/about`);
    await page.waitForSelector("[data-testid='about-page']");
    check(!/Synthetic sample/.test(await page.textContent("[data-testid='about-page'] .hm-facts-list")), `${form.builder}: About does not call the sample synthetic`);
    check(fs.readFileSync(path.join(ex, form.graph === "lightrag" ? "lightrag/graph_chunk_entity_relation.graphml" : form.graph), "utf8") === graphBefore, `${form.builder}: the graph file is unchanged after apply and revert`);
    const cli = run(["export-repairs", "--sample", sample, "--operator-out", path.join(tmp, `operator-${form.builder}`)]);
    check(cli.status === 0 && JSON.stringify(JSON.parse(cli.stdout).repairs) === JSON.stringify(second.doc.repairs), `${form.builder}: hopmend export-repairs prints the same records`);
    await page.context().close();
  }
  check(problems.length === 0, `no page error, console error, failed API call or outside request (${problems.join("; ") || "none"})`);
  console.log(`PASS hopmend_analyze_e2e (${CHECKS} assertions)`);
} catch (e) {
  console.error(`FAIL: ${e.message}`);
  if (problems.length) console.error(`problems: ${problems.join("; ")}`);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  for (const p of servers) p.kill();
  fs.rmSync(tmp, { recursive: true, force: true });
}
