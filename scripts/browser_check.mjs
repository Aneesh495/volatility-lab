import assert from "node:assert/strict";
import {spawn, execFileSync} from "node:child_process";
import {once} from "node:events";
import {createRequire} from "node:module";
import {mkdir, writeFile} from "node:fs/promises";
import {resolve} from "node:path";
import {performance} from "node:perf_hooks";

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.VOLAB_PLAYWRIGHT || "playwright");
const output = resolve(process.argv[2] || "build/browser");
await mkdir(output, {recursive: true});
const python = process.env.PYTHON || "python3";
const server = spawn(python, ["-m", "volab", "serve", "--port", "0"], {
  stdio: ["ignore", "pipe", "pipe"],
});
const logs = [];
server.stderr.on("data", buffer => logs.push(buffer.toString()));
let browser;
const started = performance.now();
const observed = [];
const errors = [];
let timeout;
try {
  const url = await Promise.race([
    once(server.stdout, "data").then(([data]) => {
      const match = data.toString().match(/http:\/\/127\.0\.0\.1:\d+/);
      assert.ok(match, "workbench emitted loopback address");
      return match[0];
    }),
    once(server, "exit").then(([code]) => { throw Error("Workbench exited: " + code); }),
    new Promise((_, reject) => { timeout = setTimeout(() => reject(Error("Workbench start timed out")), 10000); }),
  ]);
  clearTimeout(timeout);
  const launch = {headless: true, args: ["--disable-dev-shm-usage"]};
  if (process.env.VOLAB_CHROME) launch.executablePath = process.env.VOLAB_CHROME;
  browser = await chromium.launch(launch);
  const page = await browser.newPage({viewport: {width: 1440, height: 1100}, acceptDownloads: true});
  page.setDefaultTimeout(10000);
  page.on("pageerror", error => errors.push(error.message));
  const waitForText = (id, text) => page.waitForFunction(([key, expected]) =>
    document.querySelector(key)?.textContent?.includes(expected), [id, text]);
  await page.goto(url);
  await waitForText("#metric-pnl", "-$536.30");
  assert.equal(await page.locator("#audit").textContent(), "Grid audit passed");
  assert.ok(await page.locator("#smile-chart").evaluate(canvas => canvas.toDataURL().length > 3000));
  await page.screenshot({path: resolve(output, "workbench.png"), fullPage: true});
  await page.getByLabel("Surface model", {exact: true}).selectOption("joint");
  await waitForText("#audit", "Call audit passed");
  await page.screenshot({path: resolve(output, "joint-surface.png"), fullPage: true});
  await page.getByLabel("Surface model", {exact: true}).selectOption("raw");
  await waitForText("#audit", "Grid audit passed");
  observed.push({case: "default vertical and joint surface", pnl_cents: -53630,
    screenshot: "workbench.png", joint_surface_screenshot: "joint-surface.png"});

  // Use the ticket's normal tab order and keyboard activation.
  await page.locator("#debit").focus();
  await page.keyboard.type("-5000");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.id), "settle");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(() => document.activeElement.id), "run");
  await page.keyboard.press("Enter");
  await waitForText("#ticket-status", "net debit limit exceeded");
  await page.getByRole("button", {name: "Reset", exact: true}).click();
  await page.getByRole("button", {name: "Run simulation"}).click();
  await waitForText("#metric-pnl", "-$536.30");
  observed.push({case: "keyboard, invalid debit, recovery", status: "passed"});

  // Delay the actual browser request to make user cancellation observable.
  let continueRequest;
  let routeStart;
  const routeSeen = new Promise(resolve => { routeStart = resolve; });
  const delayed = new Promise(resolve => { continueRequest = resolve; });
  const delay = async route => {
    routeStart();
    await delayed;
    await route.abort().catch(() => {});
  };
  await page.route("**/api/simulate", delay, {times: 1});
  await page.getByRole("button", {name: "Run simulation"}).click();
  await routeSeen;
  await page.getByRole("button", {name: "Cancel"}).click();
  await waitForText("#ticket-status", "Simulation cancelled");
  continueRequest();
  await page.getByRole("button", {name: "Run simulation"}).click();
  await waitForText("#metric-pnl", "-$536.30");
  observed.push({case: "cancel and rerun", status: "passed"});

  await page.getByLabel("Filter by expiration").selectOption("2025-03-21");
  await waitForText("#chain-count", "2025-03-21");
  await page.getByRole("button", {name: "Buy Put 5000", exact: true}).click();
  assert.equal(await page.locator("#ticket-legs .leg").count(), 3);
  await page.getByLabel("Run through expiry").uncheck();
  await page.getByRole("button", {name: "Run simulation"}).click();
  await waitForText("#metric-status", "Positions open");
  observed.push({case: "custom time spread and leave open", legs: 3});

  await page.getByLabel("Scenario", {exact: true}).selectOption("am-debit");
  await waitForText("#metric-pnl", "$2,626.70");
  await waitForText("#ledger-rows", "SET");
  await page.getByLabel("Scenario", {exact: true}).selectOption("spy-adjusted");
  await waitForText("#ledger-rows", "assignment · -90 shares");
  await waitForText("#metric-pnl", "-$1,916.56");
  const downloadEvent = page.waitForEvent("download");
  await page.getByRole("button", {name: "Export JSON"}).click();
  const file = await downloadEvent;
  const parts = [];
  for await (const part of await file.createReadStream()) parts.push(part);
  const exported = JSON.parse(Buffer.concat(parts.map(part => Buffer.from(part))).toString());
  assert.equal(exported.events.find(event => event.type === "early").shares_delta, -90);
  assert.equal(exported.pnl_cents, -191656);
  await page.screenshot({path: resolve(output, "assignment.png"), fullPage: true});
  await page.getByLabel("Scenario", {exact: true}).selectOption("spy-migrate");
  await waitForText("#ledger-rows", "SYNTHETIC-SPY-DELIVERABLE-01");
  await waitForText("#metric-pnl", "-$5,954.56");
  observed.push({case: "AM reference, adjusted assignment, migration and download", pnl_cents: exported.pnl_cents,
    migration_pnl_cents: -595456, screenshot: "assignment.png"});

  await page.getByRole("button", {name: "Historical research"}).click();
  await waitForText("#research-summary", "127 sessions");
  assert.equal(await page.locator("#research-rows tr").count(), 30);
  assert.equal(await page.locator("#research-rows tr").first().locator("td").count(), 9);
  assert.equal(await page.getByRole("columnheader", {name:"Worst observed return"}).count(), 1);
  assert.equal(await page.locator("#forecast-rows tr").count(), 4);
  assert.equal(await page.locator("#surface-rows tr").count(), 6);
  assert.equal(await page.locator("#expiry-audit-rows tr").count(), 2);
  await waitForText("#expiry-audit-rows", "126");
  await waitForText("#split-audit-summary", "TSLA 3-for-1 split");
  await page.getByLabel("Choose forecast seed").selectOption("43");
  await waitForText("#research-rows", "$643.98");
  await page.screenshot({path: resolve(output, "research.png"), fullPage: true});
  observed.push({case: "historical report", seed: 43, comparisons: 30, screenshot: "research.png"});

  await page.setViewportSize({width: 390, height: 844});
  await page.reload();
  await waitForText("#metric-pnl", "-$536.30");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "no body overflow");
  await page.screenshot({path: resolve(output, "mobile.png"), fullPage: true});
  observed.push({case: "mobile resize, reload, no overflow", width: 390, screenshot: "mobile.png"});
  assert.deepEqual(errors, []);
  const source = execFileSync(python, ["-c", "from volab.provenance import identify; print(identify()['commit'])"],
    {encoding: "utf8"}).trim();
  await writeFile(resolve(output, "browser-check.json"), JSON.stringify({
    status: "passed", browser: browser.version(), source, duration_seconds: (performance.now() - started) / 1000,
    observed, uncaught_page_errors: errors,
  }, null, 2) + "\n");
  console.log(observed.map(item => item.case).join("\n"));
} finally {
  clearTimeout(timeout);
  if (browser) await browser.close();
  const exited = once(server, "exit");
  if (server.exitCode === null) {
    server.kill();
    await exited;
  }
  await writeFile(resolve(output, "server.log"), logs.join(""));
}
