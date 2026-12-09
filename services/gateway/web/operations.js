import { byId, element } from "./dom.js";

const metric = /^(idea_workflow_steps_total|idea_workflow_step_seconds_total)\{workflow="([^"]+)",stage="([^"]+)",status="([^"]+)"\} ([0-9.]+)$/;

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
