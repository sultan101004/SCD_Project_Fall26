import { byId, element } from "./dom.js";

const agents = {
  evidence: "Evidence retrieval",
  gap_analyst: "Gap analyst",
  ideation: "Ideator",
  critique: "Skeptic and critic",
  validation: "Verdict previews",
  score_demand_and_learning: "Demand and learning scorer",
  score_competition_and_differentiation: "Competition and differentiation scorer",
  score_feasibility: "Feasibility scorer",
  score_risk: "Risk scorer",
  hosted_scoring: "Model-assisted scoring",
  verdict: "Verdict engine",
};

const tools = {
  knowledge: "Knowledge index",
  scorer: "Scoring model",
  verdict: "Verdict engine",
  critic: "Critic",
  gap_analyst: "Gap analyst",
  ideator: "Ideator",
  skeptic_critic: "Skeptic and critic",
};

const toolStates = { started: "Started", completed: "Completed", failed: "Failed" };
const number = new Intl.NumberFormat("en-US");
const dollars = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", maximumFractionDigits: 9,
});
export const validationStates = { running: "Running", completed: "Completed", failed: "Failed" };

const activityTemplate = document.createElement("template");
activityTemplate.innerHTML = `
  <section class="activity" aria-label="Live activity">
    <header class="activity-heading">
      <h3>Live activity</h3>
      <span class="pill" data-run-state role="status"></span>
    </header>
    <dl class="activity-metrics">
      <div><dt>Running agents</dt><dd data-running></dd></div>
      <div><dt>Hosted spend</dt><dd data-spend></dd></div>
      <div><dt>Scorer calls</dt><dd data-calls></dd></div>
    </dl>
    <p class="hint" data-usage hidden></p>
    <ul class="activity-agents" aria-label="Agents" data-agents></ul>
    <details class="detail" open>
      <summary>Tool calls</summary>
      <p class="hint" data-tools-empty>Waiting for tool calls.</p>
      <ol class="activity-tools" aria-label="Tool call events, latest first" data-tools></ol>
    </details>
  </section>`;

function toolRow(event) {
  const { service, operation, dimension } = event.details;
  const subject = dimension ? ` (${dimension.replaceAll("_", " ")})` : "";
  const duration = event.duration_ms == null ? "" : ` · ${number.format(event.duration_ms)} ms`;
  return element("li", `${tools[service] ?? service} · ${operation.replaceAll("_", " ")}${subject} · ${toolStates[event.status]}${duration}`);
}

export function createActivity(id, { discovery = false } = {}) {
  const container = byId(id);
  container.replaceChildren(activityTemplate.content.cloneNode(true));
  const find = (field) => container.querySelector(`[data-${field}]`);
  let events = [];
  let state;

  function render() {
    const active = state === "Running" || state === "Starting";
    const runState = find("run-state");
    if (runState.textContent !== state) runState.textContent = state;
    runState.dataset.tone = active ? "warning" : state === "Completed" ? "positive" : "negative";

    const roles = new Map();
    const calls = [];
    const usage = [];
    let budget;
    for (const event of events) {
      const { stage, status, details } = event;
      if (stage === "tool_call") {
        calls.push(event);
      } else if (stage === "hosted_budget" && !budget) {
        budget = details;
      } else if (stage === "scorer_usage") {
        usage.push(details);
      } else if (Object.hasOwn(agents, stage)) {
        const role = roles.get(stage) ?? { running: 0, failed: 0 };
        role.running = Math.max(0, role.running + (status === "started" ? 1 : -1));
        role.failed += Number(status === "failed");
        roles.set(stage, role);
      }
    }

    const agentList = find("agents");
    agentList.replaceChildren(...[...roles].map(([stage, role]) => {
      const row = element("li");
      const status = role.running ? (active ? `Running${role.running > 1 ? ` ×${role.running}` : ""}` : "Stopped")
        : role.failed ? "Failed" : "Completed";
      const badge = element("span", status, "pill");
      badge.dataset.tone = role.running && active ? "warning" : role.failed || role.running ? "negative" : "positive";
      row.append(element("span", discovery && stage === "evidence" ? agents.gap_analyst : agents[stage]), badge);
      return row;
    }));
    const waiting = active && !events.length && !discovery;
    const unavailable = state === "Unavailable" || (!active && !events.length && !discovery);
    const running = [...roles.values()].reduce((count, role) => count + role.running, 0);
    find("running").textContent = unavailable || waiting || (!active && running) ? "—" : number.format(running);

    const scorerCalls = calls.filter(({ details }) => details.service === "scorer");
    // Older saved traces only have terminal events. Count each request once in either trace format.
    const started = scorerCalls.filter(({ status }) => status === "started").length;
    const finished = scorerCalls.length - started;
    const used = Math.max(started, finished);
    find("calls").textContent = unavailable || waiting ? "—"
      : budget ? `${used} / ${budget.call_limit}` : number.format(used);
    const notes = [];
    const receipts = usage.filter(({ cost_usd }) => cost_usd != null);
    const cost = receipts.reduce((total, row) => total + row.cost_usd, 0);
    const pending = started > finished;
    let spend = "Not reported";
    if (!used || receipts.length === used) spend = dollars.format(cost);
    else if (pending) spend = "Pending";
    if (receipts.length && receipts.length < used) {
      notes.push(`${dollars.format(cost)} reported for ${receipts.length} of ${used} scorer calls`);
    }
    find("spend").textContent = unavailable ? "Unavailable" : waiting ? "—" : spend;
    if (budget?.estimated_usd != null) notes.push(`Run estimate ${dollars.format(budget.estimated_usd)}`);
    const measured = usage.filter(({ input_tokens, output_tokens }) => input_tokens != null && output_tokens != null);
    if (measured.length) {
      const input = measured.reduce((count, row) => count + row.input_tokens, 0);
      const output = measured.reduce((count, row) => count + row.output_tokens, 0);
      notes.push(`${number.format(input)} input · ${number.format(output)} output tokens reported`);
      if (measured.length < used) notes.push(`Usage reported for ${measured.length} of ${used} calls`);
      if (measured.some((row) => row.token_usage_complete === false)) notes.push("Some model attempts did not report tokens");
    }
    find("usage").hidden = !notes.length;
    find("usage").textContent = notes.join(". ");
    find("tools-empty").hidden = Boolean(calls.length);
    find("tools-empty").textContent = unavailable ? "Activity data is unavailable."
      : active ? "Waiting for tool calls." : "No tool calls recorded.";
    find("tools").replaceChildren(...calls.reverse().map(toolRow));
  }

  return {
    start() {
      events = [];
      state = "Starting";
      container.hidden = false;
      container.querySelector("details").open = true;
      render();
    },
    add(event) {
      events.push(event);
      state = "Running";
      render();
    },
    snapshot(trace, status) {
      const next = trace?.events ?? [];
      if (state === status && events.length === next.length && events.at(-1)?.time === next.at(-1)?.time) return;
      events = next;
      state = status;
      render();
    },
    finish(status) {
      state = status;
      render();
    },
    hide() {
      container.hidden = true;
    },
  };
}
