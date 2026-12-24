import {payoff, smile} from "/chart.js";
import {riskTailCells} from "/research_view.js";

const byId = id => document.getElementById(id);
const money = cents => cents == null ? "–" : new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD",
}).format(cents / 100);
const value = (number, places = 2) => number == null ? "–" : Number(number).toFixed(places);
const pct = number => number == null ? "–" : value(number * 100, 1) + "%";
const sideLabel = quantity => quantity > 0 ? "BUY" : "SELL";
let chain = null, legState = [], report = null, chosen = null, research = null;
let request = null, chainRequest = null;

function element(tag, label, className) {
  const node = document.createElement(tag);
  if (label != null) node.textContent = label;
  if (className) node.className = className;
  return node;
}

function status(id, message, error = false) {
  byId(id).textContent = message;
  byId(id).classList.toggle("error", error);
}

async function api(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "Request failed");
  return data;
}

function option(select, v, label) {
  const item = element("option", label);
  item.value = v;
  select.append(item);
}

function quote(id) {
  return chain.rows.find(row => row.quote_id === id);
}

function contractName(row) {
  return [row.right === "C" ? "Call" : "Put", value(row.strike_mills / 1000, 0),
    row.version > 1 ? "v" + row.version : ""].filter(Boolean).join(" ");
}

function renderMetrics() {
  byId("metric-spot").textContent = chain ? money(chain.spot_cents) : "–";
  byId("metric-root").textContent = chain?.rows[0]?.root || "";
  byId("metric-entry").textContent = money(report?.entry_cash_delta_cents);
  byId("metric-margin").textContent = money(report?.entry_option_collateral_cents);
  const pnl = byId("metric-pnl");
  pnl.textContent = money(report?.pnl_cents);
  pnl.classList.toggle("positive", report?.pnl_cents > 0);
  pnl.classList.toggle("negative", report?.pnl_cents < 0);
  byId("metric-status").textContent = !report ? "Paper account" : report.terminal ? "Settled ledger" : "Positions open";
}

function addLeg(row, quantity) {
  const index = legState.findIndex(leg => quote(leg.quote_id).contract === row.contract);
  if (index < 0 && legState.length >= 6) {
    status("ticket-status", "The ticket can contain six legs.", true);
    return;
  }
  if (index < 0) legState.push({quote_id: row.quote_id, quantity});
  else legState[index] = {quote_id: row.quote_id, quantity};
  clearReport();
  status("ticket-status", "");
  renderTicket();
}

function renderChain() {
  const body = byId("chain-rows");
  body.replaceChildren();
  const expiry = byId("expiry-filter").value;
  const expiryRows = chain.rows.filter(row => row.expiry === expiry);
  const rows = [...expiryRows].sort((a, b) => Number(a.state !== "two-sided") - Number(b.state !== "two-sided")
    || Math.abs(a.strike_mills - chain.spot_cents * 10) - Math.abs(b.strike_mills - chain.spot_cents * 10)
    || a.right.localeCompare(b.right));
  byId("chain-count").textContent = rows.length + " quotes · " + expiry;
  for (const row of rows) {
    const tr = element("tr");
    tr.classList.toggle("active", row.quote_id === chosen);
    const contract = element("button", contractName(row), "contract-label");
    contract.type = "button";
    contract.setAttribute("aria-pressed", String(row.quote_id === chosen));
    contract.addEventListener("click", () => {
      chosen = row.quote_id;
      for (const control of body.querySelectorAll(".contract-label")) {
        control.setAttribute("aria-pressed", String(control === contract));
        control.closest("tr").classList.toggle("active", control === contract);
      }
      renderRisk();
    });
    const first = element("td");
    first.append(contract);
    tr.append(first);
    for (const part of [money(row.bid_cents), money(row.ask_cents), pct(row.iv),
      value(row.greeks?.delta), row.state]) tr.append(element("td", part));
    const actions = element("td", null, "align-right");
    for (const [label, quantity] of [["Buy", 1], ["Sell", -1]]) {
      const action = element("button", label, "add-leg");
      action.type = "button";
      action.setAttribute("aria-label", label + " " + contractName(row));
      action.addEventListener("click", () => addLeg(row, quantity));
      actions.append(action);
    }
    tr.append(actions);
    body.append(tr);
  }
}

function renderTicket() {
  const container = byId("ticket-legs");
  container.replaceChildren();
  if (!legState.length) container.append(element("p", "Add a buy or sell leg from the chain."));
  for (const [index, leg] of legState.entries()) {
    const row = quote(leg.quote_id);
    const section = element("div", null, "leg");
    const description = element("div");
    const name = element("strong", sideLabel(leg.quantity) + " · " + contractName(row));
    description.append(name, element("small", row.expiry + " · " + row.multiplier + "× · "
      + money(leg.quantity > 0 ? row.ask_cents : row.bid_cents)));
    const input = element("input");
    input.type = "number";
    input.min = -1000;
    input.max = 1000;
    input.step = 1;
    input.required = true;
    input.value = leg.quantity;
    input.setAttribute("aria-label", "Signed quantity for " + contractName(row));
    input.addEventListener("input", () => {
      const quantity = Number(input.value);
      input.setCustomValidity(quantity === 0 ? "Contract quantity must be nonzero." : "");
      if (quantity) {
        legState[index].quantity = quantity;
        name.textContent = sideLabel(quantity) + " · " + contractName(row);
        description.lastChild.textContent = row.expiry + " · " + row.multiplier + "× · "
          + money(quantity > 0 ? row.ask_cents : row.bid_cents);
      }
      clearReport();
    });
    const remove = element("button", "×", "remove");
    remove.type = "button";
    remove.setAttribute("aria-label", "Remove " + contractName(row));
    remove.addEventListener("click", () => {
      legState.splice(index, 1);
      clearReport();
      renderTicket();
      const next = container.querySelector("input");
      (next || byId("reset")).focus();
    });
    section.append(description, input, remove);
    container.append(section);
  }
  byId("run").disabled = !legState.length || Boolean(request);
}

function renderRisk() {
  const row = chosen ? quote(chosen) : null;
  const heading = byId("greek-contract");
  heading.textContent = row ? contractName(row) + " · " + row.expiry + " · " + row.style : "Choose a contract";
  const list = byId("greeks");
  list.replaceChildren();
  if (!row?.greeks) {
    list.append(element("p", "No supported Greeks for this quote."));
  } else {
    const units = {delta: "Delta", gamma: "Gamma", vega: "Vega / vol pt", theta: "Theta / day", rho: "Rho / rate pt"};
    for (const [key, label] of Object.entries(units)) {
      const rowItem = element("div");
      rowItem.append(element("dt", label), element("dd", value(row.greeks[key], key === "gamma" ? 5 : 3)));
      list.append(rowItem);
    }
  }
  const attr = byId("attribution");
  attr.replaceChildren();
  const components = report?.attribution_dollars || [];
  if (components.length) {
    attr.append(element("h3", "PnL attribution"));
    const table = element("table");
    const body = element("tbody");
    for (const key of ["carry", "delta", "gamma", "vega", "execution", "exercise", "residual"]) {
      const line = element("tr");
      line.append(element("th", key), element("td", money(100 * components.reduce((sum, item) => sum + item[key], 0))));
      body.append(line);
    }
    table.append(body);
    attr.append(table);
  }
}

function renderLedger() {
  const body = byId("ledger-rows");
  body.replaceChildren();
  byId("export").disabled = !report;
  byId("ledger-caption").textContent = report
    ? report.events.length + " ledger events · " + report.rejections.length + " rejected legs"
    : "Cash and positions after each event";
  const events = report?.events || [];
  for (const item of events) {
    let text = "";
    if (item.type === "fill") {
      text = item.legs.map(leg => [
        sideLabel(leg.quantity) + " " + Math.abs(leg.quantity), contractName(quote(leg.quote_id)),
        "at " + money(leg.price_cents), leg.multiplier + "×", "fees " + money(leg.fee_cents),
      ].join(" ")).join(" / ");
    } else if (item.type === "expiry") {
      text = item.reference + " " + money(item.reference_cents) + " · "
        + item.changes.map(change => change.outcome + " " + Math.abs(change.quantity)).join(", ");
    } else if (item.type === "adjustment") {
      text = item.notice_id + " · " + item.premium_multiplier + "× premium · "
        + item.deliverable_shares + " shares · cash " + money(item.cash_in_lieu_cents);
    } else if (item.type === "early") {
      text = item.outcome + " · " + item.shares_delta + " shares";
    } else if (item.type === "carry") {
      text = "Borrow " + money(item.borrow_cents) + " · dividend " + money(item.dividend_cents);
    } else if (item.type === "stock-close") {
      text = item.shares_closed + " shares at " + money(item.price_cents);
    }
    const delta = item.cash_delta_cents ?? item.changes.reduce((sum, change) => sum + change.cash_delta_cents, 0);
    const tr = element("tr");
    tr.append(element("td", item.type), element("td", text), element("td", money(delta)), element("td", money(item.cash_cents)));
    body.append(tr);
  }
  for (const rejected of report?.rejections || []) {
    const tr = element("tr");
    tr.append(element("td", "rejected"), element("td", rejected.reason, "negative"),
      element("td", "–"), element("td", "–"));
    body.append(tr);
  }
}

function selectedSurface() {
  return byId("surface-model").value === "joint" ? chain?.joint_surface : chain?.surface;
}

function surfaceControls() {
  const surface = selectedSurface();
  const legend = byId("smile-legend");
  legend.replaceChildren();
  for (const slice of surface?.slices || []) {
    const label = element("span");
    label.append(element("b", "• "), document.createTextNode(Math.round(slice.parameters.years * 365)
      + "d · Fwd " + value(slice.forward, 2)));
    legend.append(label);
  }
  const audit = byId("audit");
  const tested = surface?.audit.passed && (surface?.call_checks?.passed ?? true);
  audit.classList.toggle("warning", !tested);
  audit.textContent = !surface?.slices.length ? "Insufficient strikes"
    : tested ? (surface.model === "joint-ssvi" ? "Call audit passed" : "Grid audit passed") : "Surface audit flagged";
}

function charts() {
  if (byId("workspace").hidden) return;
  smile(byId("smile-chart"), selectedSurface()?.slices || []);
  payoff(byId("payoff-chart"), report?.payoff_grid || []);
}

function updateReport() {
  renderMetrics();
  renderLedger();
  renderRisk();
  const reference = report?.settlement_references?.[0];
  byId("payoff-info").textContent = reference ? reference.kind + " reference · " + money(reference.value_cents)
    : report?.terminal === false ? "Positions are open." : "";
  charts();
}

function clearReport() {
  if (!report) return;
  report = null;
  updateReport();
}

function resetForm() {
  legState = chain.legs.map(leg => ({...leg}));
  byId("settle-value").value = (chain.defaults.settle_cents / 100).toFixed(2);
  byId("fee").value = (chain.defaults.fee_cents / 100).toFixed(2);
  byId("slip").value = (chain.defaults.slippage_cents / 100).toFixed(2);
  byId("debit").value = "";
  byId("execution-mode").value = "paired";
  byId("debit").disabled = false;
  byId("settle").checked = true;
  renderTicket();
}

async function loadScenario() {
  request?.abort();
  chainRequest?.abort();
  const controller = new AbortController();
  chainRequest = controller;
  byId("run").disabled = true;
  status("page-status", "Loading snapshot");
  status("ticket-status", "");
  try {
    const data = await api("/api/chain?scenario=" + encodeURIComponent(byId("scenario").value), {
      signal: controller.signal,
    });
    if (chainRequest !== controller) return;
    chain = data;
    report = null;
    chosen = data.legs[0].quote_id;
    const root = data.rows[0].root;
    byId("market-context").textContent = (root === "SPY" ? "ETF OPTIONS" : "INDEX OPTIONS") + " / " + root;
    byId("snapshot-label").textContent = "Synthetic snapshot · " + data.observed_at.slice(0, 10)
      + " · " + data.observed_at.slice(11, 16) + " ET";
    byId("ticket-note").textContent = data.rows[0].style + " exercise · " + data.rows[0].delivery + " settlement";
    surfaceControls();
    const expirations = byId("expiry-filter");
    expirations.replaceChildren();
    for (const expiry of [...new Set(data.rows.map(row => row.expiry))].sort()) option(expirations, expiry, expiry);
    resetForm();
    renderChain();
    updateReport();
    status("page-status", "");
    await run(false, true);
  } catch (error) {
    if (error.name !== "AbortError" && chainRequest === controller) status("page-status", error.message, true);
  }
}

function cents(id) {
  const raw = byId(id).value;
  return raw ? Math.round(Number(raw) * 100) : null;
}

async function run(showStatus = true, preset = false) {
  request?.abort();
  const controller = new AbortController();
  request = controller;
  byId("run").disabled = true;
  byId("cancel").hidden = false;
  status("ticket-status", "Running simulation");
  const defaults = chain.legs;
  const usePreset = preset || (defaults.length === legState.length
    && defaults.every((leg, i) => leg.quote_id === legState[i].quote_id && leg.quantity === legState[i].quantity));
  const body = {
    scenario: chain.scenario, settle_cents: cents("settle-value"), fee_cents: cents("fee"),
    slippage_cents: cents("slip"), mode: byId("execution-mode").value,
    max_debit_cents: cents("debit"), settle: byId("settle").checked,
    custom_legs: usePreset ? null : legState,
  };
  try {
    const data = await api("/api/simulate", {method: "POST", signal: controller.signal,
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    if (request !== controller) return;
    report = data;
    updateReport();
    status("ticket-status", showStatus ? "Simulation complete" : "");
  } catch (error) {
    if (request === controller) {
      clearReport();
      status("ticket-status", error.name === "AbortError" ? "Simulation cancelled" : error.message,
        error.name !== "AbortError");
    }
  } finally {
    if (request === controller) {
      request = null;
      byId("run").disabled = !legState.length;
      byId("cancel").hidden = true;
    }
  }
}

function showResearch() {
  const selected = research.experiments.seeds.find(row => row.seed === Number(byId("research-seed").value));
  byId("research-meta").textContent = money(research.experiments.fixed_daily_risk_budget_cents)
    + " of matched risk per date · " + selected.comparisons.length + " comparisons";
  const body = byId("research-rows");
  body.replaceChildren();
  for (const comparison of selected.comparisons) {
    const tr = element("tr");
    const interval = comparison.ci95?.map(pct).join(" to ") || "–";
    for (const col of [comparison.strategy, comparison.condition, comparison.dates,
      comparison.counts.paper_entries ?? 0, money(comparison.net_pnl_cents_at_daily_budget),
      pct(comparison.mean_return), ...riskTailCells(comparison), interval]) tr.append(element("td", col));
    body.append(tr);
  }
  const scores = research.model_holdout?.[selected.seed] || {};
  const forecast = byId("forecast-rows");
  forecast.replaceChildren();
  for (const [root, metrics] of Object.entries(scores)) {
    const tr = element("tr");
    for (const col of [root, metrics.learned.n, value(metrics.learned.qlike, 4),
      value(metrics.persistence.qlike, 4), value(metrics.ewma.qlike, 4),
      pct(metrics.learned.interval_90_covered)]) tr.append(element("td", col));
    forecast.append(tr);
  }
}

async function changeView(view) {
  const active = view === "research";
  byId("workspace").hidden = active;
  byId("research").hidden = !active;
  byId("research-button").setAttribute("aria-pressed", String(active));
  byId("workspace-button").setAttribute("aria-pressed", String(!active));
  if (!active) {
    charts();
    return;
  }
  if (research) return;
  status("research-summary", "Loading historical pilot");
  try {
    const summary = await api("/api/research");
    if (summary.status === "unavailable") {
      status("research-summary", "Start the workbench with --research to load a pilot report.");
      return;
    }
    research = summary;
    status("research-summary", summary.first + " to " + summary.last + " · "
      + summary.sessions + " sessions · " + summary.provider);
    byId("research-claim").textContent = summary.experiments.profit_claim ? "Profit gate passed"
      : "Snapshot-based pilot. Full coverage and statistical profit gates remain open.";
    for (const entry of summary.experiments.seeds) option(byId("research-seed"), entry.seed, String(entry.seed));
    const calibration = summary.surface_calibration?.results || [];
    if (calibration.length) {
      byId("research-surfaces").hidden = false;
      for (const row of calibration) {
        const result = element("tr");
        for (const text of [row.date, row.holdout_strikes, pct(row.holdout_rmse_iv?.raw),
          pct(row.holdout_rmse_iv?.joint), row.raw_calendar, row.joint_call_checks?.passed ? "Passed" : "Flagged"])
          result.append(element("td", text));
        byId("surface-rows").append(result);
      }
    }
    const references = summary.reference_audit;
    if (references) {
      byId("research-expiry").hidden = false;
      byId("expiry-audit-summary").textContent = "Archived bid/ask and expiry cash checks";
      for (const [family, data] of Object.entries(references.expiry_cases)) {
        const row = element("tr");
        for (const text of [family, data.listed_expiries, data.reconciled_ledgers ?? 0,
          data.missing_reference ?? 0]) row.append(element("td", text));
        byId("expiry-audit-rows").append(row);
      }
      const split = references.corporate_action;
      byId("split-audit-summary").textContent = "TSLA " + split.quantity_multiplier + "-for-1 split · "
        + split.mapped_series + " series migrated under " + split.notice;
    }
    showResearch();
  } catch (error) {
    status("research-summary", error.message, true);
  }
}

byId("scenario").addEventListener("change", loadScenario);
byId("surface-model").addEventListener("change", () => { surfaceControls(); charts(); });
byId("expiry-filter").addEventListener("change", renderChain);
byId("execution-mode").addEventListener("change", () => {
  const net = byId("debit");
  net.disabled = byId("execution-mode").value === "legged";
  if (net.disabled) net.value = "";
  clearReport();
});
for (const id of ["settle-value", "fee", "slip", "debit", "settle"]) byId(id).addEventListener("input", clearReport);
byId("ticket-form").addEventListener("submit", event => {
  event.preventDefault();
  if (chain) run();
});
byId("reset").addEventListener("click", () => {
  if (!chain) return;
  request?.abort();
  clearReport();
  status("ticket-status", "");
  resetForm();
});
byId("cancel").addEventListener("click", () => request?.abort());
byId("workspace-button").addEventListener("click", () => changeView("workspace"));
byId("research-button").addEventListener("click", () => changeView("research"));
byId("research-seed").addEventListener("change", () => { if (research) showResearch(); });
byId("export").addEventListener("click", () => {
  if (!report) return;
  const file = new Blob([JSON.stringify(report, null, 2)], {type: "application/json"});
  const url = URL.createObjectURL(file);
  const link = element("a");
  link.href = url;
  link.download = report.scenario + "-ledger.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
});
new ResizeObserver(charts).observe(byId("workspace"));

try {
  const scenarios = await api("/api/scenarios");
  const select = byId("scenario");
  for (const [key, label] of Object.entries(scenarios)) option(select, key, label);
  select.value = "pm-credit";
  select.disabled = false;
  await loadScenario();
} catch (error) {
  status("page-status", error.message, true);
}
