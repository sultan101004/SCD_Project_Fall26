import { createActivity, validationStates } from "./activity.js";
import { byId, element, request } from "./dom.js";

const metric = /^(idea_workflow_steps_total|idea_workflow_step_seconds_total)\{workflow="([^"]+)",stage="([^"]+)",status="([^"]+)"\} ([0-9.]+)$/;

const traceActivity = createActivity("operations-activity");
const traceId = byId("trace-id");
const traceStatus = byId("trace-status");
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
let traceRequest = 0;

async function inspectTrace() {
  const runId = traceId.value.trim();
  const current = ++traceRequest;
  if (!uuid.test(runId)) {
    traceActivity.hide();
    traceStatus.textContent = "Enter a valid validation run ID.";
    return;
  }
  window.history.replaceState(null, "", `#trace=${runId}`);
  traceActivity.start();
  traceStatus.textContent = "Loading run activity…";
  try {
    while (current === traceRequest) {
      const { run, trace } = await request(`/runs/${runId}/activity`, { cache: "no-store" });
      if (current !== traceRequest) return;
      traceActivity.snapshot(trace, validationStates[run.status]);
      const message = run.status === "running" ? "Watching this validation run."
        : trace ? "Saved activity for this validation run." : "Activity for this run is unavailable.";
      if (traceStatus.textContent !== message) traceStatus.textContent = message;
      if (run.status !== "running") return;
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
  } catch (error) {
    if (current !== traceRequest) return;
    traceActivity.finish("Unavailable");
    traceStatus.textContent = error.message;
  }
}

byId("trace-form").addEventListener("submit", (event) => {
  event.preventDefault();
  void inspectTrace();
});
const linkedTrace = new URLSearchParams(location.hash.slice(1)).get("trace");
if (linkedTrace) {
  traceId.value = linkedTrace;
  void inspectTrace();
}

const measures = {
  recall_at_5: "Recall@5",
  precision_at_5: "Precision@5",
  hit_rate_at_5: "Hit rate@5",
  mrr: "Mean reciprocal rank",
};
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });
const signed = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2, signDisplay: "exceptZero" });
const signedRank = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4, signDisplay: "exceptZero" });
const measuredAt = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
let shownMeasurement;

async function refreshDrift() {
  const status = byId("drift-status");
  const table = byId("drift-table");
  const gate = byId("drift-gate");
  try {
    const report = await request("/operations/drift", { cache: "no-store" });
    if (!report) {
      status.textContent = "Waiting for the first published retrieval benchmark.";
      return;
    }
    const summary = `${report.queries} labelled queries · ${report.retrieval_strategies.join(", ")} search · Measured ${measuredAt.format(new Date(report.measured_at))}`;
    if (status.textContent !== summary) status.textContent = summary;
    if (shownMeasurement === report.measured_at) return;
    shownMeasurement = report.measured_at;
    byId("drift-body").replaceChildren(...Object.entries(measures).map(([key, label]) => {
      const row = element("tr");
      const name = element("th", label);
      name.scope = "row";
      row.append(name);
      const before = report.baseline[key];
      const after = report.current[key];
      const format = key === "mrr" ? (score) => score.toFixed(4) : (score) => percent.format(score);
      const change = key === "mrr" ? signedRank.format(after - before) : `${signed.format(100 * (after - before))} pp`;
      for (const value of [format(before), format(after), change]) row.append(element("td", value));
      return row;
    }));
    const regressions = report.regressions;
    gate.dataset.tone = regressions.length ? "negative" : "positive";
    gate.textContent = regressions.length ? "Regression detected" : "Passed gate";
    gate.hidden = table.hidden = false;
    const failures = byId("drift-regressions");
    failures.hidden = !regressions.length;
    failures.replaceChildren(...regressions.map((failure) => {
      const key = failure.split(" ")[0];
      return element("li", `${measures[key] ?? key} exceeded the allowed drop.`);
    }));
    const misses = byId("drift-misses");
    const queries = report.queries_with_no_relevant_result;
    misses.hidden = !queries.length;
    misses.textContent = `No relevant result among the first eight for ${queries.join(", ")}.`;
  } catch {
    status.textContent = shownMeasurement ? "Could not refresh. Showing the last available measurement."
      : "The retrieval benchmark is temporarily unavailable.";
  } finally {
    setTimeout(refreshDrift, 10000);
  }
}

async function refresh() {
  const status = byId("metrics-status");
  const table = byId("metrics-table");
  try {
    const response = await fetch("/metrics", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error();
    const rows = new Map();
    for (const line of (await response.text()).split("\n")) {
      const match = line.match(metric);
      if (!match) continue;
      const [, name, workflow, stage, outcome, value] = match;
      const key = `${workflow}/${stage}/${outcome}`;
      const row = rows.get(key) ?? { workflow, stage, outcome, count: 0, seconds: 0 };
      if (name === "idea_workflow_steps_total") row.count = Number(value);
      else row.seconds = Number(value);
      rows.set(key, row);
    }
    byId("metrics-body").replaceChildren(...[...rows.values()].map((row) => {
      const entry = element("tr");
      const mean = row.count ? Math.round(1000 * row.seconds / row.count) : "—";
      for (const value of [row.workflow, row.stage.replaceAll("_", " "), row.outcome, row.count, mean]) {
        entry.append(element("td", String(value)));
      }
      return entry;
    }));
    table.hidden = !rows.size;
    status.hidden = Boolean(rows.size);
    if (!rows.size) status.textContent = "Run Discover or Validate to see measurements here.";
  } catch {
    table.hidden = true;
    status.hidden = false;
    status.textContent = "Workflow measurements are temporarily unavailable.";
  }
  setTimeout(refresh, 5000);
}

async function refreshTable(name, rowsFrom, summaryFrom) {
  const status = byId(`${name}-status`);
  const table = byId(`${name}-table`);
  try {
    const response = await fetch(`/operations/${name}`, { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error();
    const payload = await response.json();
    const rows = rowsFrom(payload);
    byId(`${name}-body`).replaceChildren(...rows.map((row) => {
      const entry = element("tr");
      for (const value of row) entry.append(element("td", String(value ?? "—")));
      return entry;
    }));
    status.textContent = summaryFrom(payload);
    table.hidden = !rows.length;
  } catch {
    status.textContent = "This measurement is temporarily unavailable.";
    table.hidden = true;
  }
}

function refreshSourceData() {
  void refreshTable("coverage", ({ sources }) => sources.map((row) => [
    row.source, row.cards, row.curated_cards, row.latest_published_at?.slice(0, 10), row.latest_collected_at?.slice(0, 10),
  ]), ({ total_cards }) => `${total_cards} distinct cards in the index.`);
  void refreshTable("tools", ({ sources }) => Object.entries(sources).map(([name, row]) => [
    name, row.configured ? "Configured" : "Not configured", `${row.cache_hits} / ${row.cache_misses}`,
    `${row.upstream_rate_limits} / ${row.upstream_errors}`, `${row.backoff_remaining_seconds}s`, row.robots_denials, row.sanitizer_lines_blocked,
  ]), () => "Live process counters reset when the tool restarts.");
  setTimeout(refreshSourceData, 10000);
}

refresh();
refreshSourceData();
refreshDrift();
