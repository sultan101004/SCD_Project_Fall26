import { byId, element, externalLink } from "./dom.js";
import { openDiscoveredIdea } from "./ideas.js";
import { describeProfile, formatter, verdicts } from "./result-format.js";

const panel = byId("discover-results");
const validation = byId("validation-results");
const status = byId("discover-status");
const error = byId("discover-error");
const progress = byId("discover-progress");
const steps = byId("discover-steps");
const signIn = byId("discover-sign-in");
const list = byId("discover-candidates");
const exclusions = byId("discover-exclusions");

const emptyReasons = {
  no_supported_ideas: "The collected evidence did not support an idea for this niche.",
  not_enough_hours: "None of the ideas fit the available hours you entered.",
  all_candidates_rejected: "The cited alternatives already cover the ideas we found.",
};

const progressStages = {
  evidence: ["Find niche evidence", "Looking for problems in the collected evidence…"],
  ideation: ["Draft project ideas", "Drafting ideas that fit your goal and hours…"],
  critique: ["Check existing alternatives", "Checking whether existing tools cover each idea…"],
  validation: ["Preview and rank verdicts", "Checking the surviving ideas and ranking the results…"],
};

const featureLabels = {
  reference_board: "Reference board",
  keyboard_reference_search: "Keyboard search for references",
  local_notes: "Local note storage",
  offline_note_search: "Offline note search",
  sfml: "SFML support",
  drag_to_place: "Drag-to-place tiles",
  live_tile_reload: "Live tile reload",
  solid_tiles: "Solid tiles",
  timetable_import: "Timetable import",
  schedule_conflicts: "Schedule conflict detection",
  task_dependencies: "Task dependencies",
  handoff_checklist: "Handoff checklist",
  keyboard_audit: "Keyboard accessibility audit",
  focus_order_report: "Focus order report",
};

export function showValidationResults() {
  panel.hidden = true;
  validation.hidden = false;
}

function evidenceDetails(candidate) {
  const details = element("details", undefined, "detail");
  const source = element("p");
  source.append(externalLink(candidate.evidence.evidence));
  details.append(element("summary", "Evidence and comparison"), source, element("blockquote", candidate.evidence.excerpt));
  const review = candidate.overlap_review;
  if (review) {
    if (review.evidence.evidence_id !== candidate.evidence.evidence.evidence_id) {
      const comparison = element("p");
      comparison.append("Compared with ", externalLink(review.evidence));
      details.append(comparison);
    }
    const coverage = element("ul");
    for (const item of review.confirmed_features) {
      const row = element("li");
      row.append(element("strong", featureLabels[item.feature]), element("blockquote", item.quote));
      coverage.append(row);
    }
    details.append(coverage);
    if (review.unconfirmed_features.length) {
      const gaps = review.unconfirmed_features.map((feature) => featureLabels[feature]);
      details.append(element("p", `Still to verify: ${gaps.join(", ")}.`, "hint"));
    }
  }
  return details;
}

function candidateRow(candidate, canSave) {
  const row = element("li", undefined, "discover-card");
  const card = candidate.verdict_preview;
  const [label, tone] = verdicts[card.verdict];
  const badge = element("span", label, "pill");
  badge.dataset.tone = tone;
  const heading = element("div", undefined, "discover-card-heading");
  heading.append(element("h3", candidate.draft.title), badge);
  const estimate = `${formatter.format(candidate.estimated_hours)} estimated build hours`;
  const score = card.score === null ? "" : ` · ${formatter.format(card.score)} / 100`;
  row.append(
    heading,
    element("p", estimate + score, "hint"),
    element("p", card.reason, "discover-reason"),
    element("p", candidate.demo, "discover-demo"),
    evidenceDetails(candidate),
  );
  if (canSave) {
    const open = element("button", "Open draft", "secondary");
    open.type = "button";
    open.setAttribute("aria-label", `Open draft for ${candidate.draft.title}`);
    open.addEventListener("click", () => openDiscoveredIdea(candidate));
    row.append(open);
  }
  return row;
}

function finishStep(state) {
  const current = steps.querySelector("[aria-current='step']");
  if (!current) return;
  current.removeAttribute("aria-current");
  current.lastElementChild.textContent = state;
}

function startStep(stage) {
  const [label, message] = progressStages[stage];
  finishStep("Done");
  const row = element("li");
  row.setAttribute("aria-current", "step");
  row.append(element("span", label), element("span", "In progress", "hint"));
  steps.append(row);
  progress.hidden = false;
  status.textContent = message;
}

async function streamDiscovery(profile, niche, approveDeepSearch) {
  const response = await fetch("/discover/events", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ profile, niche: niche || null, approve_deep_search: approveDeepSearch }),
    signal: AbortSignal.timeout(22000),
  });
  if (!response.ok || !response.body || !response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
    throw new Error("Discovery is temporarily unavailable.");
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new Error("Discovery stopped before returning a result. Try again.");
      buffer += value;
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");
        if (!frame.startsWith("data: ")) continue;
        const event = JSON.parse(frame.slice(6));
        if (event.type === "progress") startStep(event.stage);
        if (event.type === "tool" && event.tool_call) recordLiveTool(event.tool_call);
        if (event.type === "complete") return event.result;
        if (event.type === "failed") throw new Error(event.message);
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

function toolLabel(call) {
  const timing = call.duration_ms == null ? "" : ` (${call.duration_ms} ms)`;
  return `${call.service} · ${call.operation}: ${call.status}${timing}`;
}

function recordLiveTool(call) {
  byId("discover-debate").hidden = false;
  const list = byId("discover-tool-calls");
  list.append(element("li", toolLabel(call), "hint"));
  while (list.children.length > 24) list.firstElementChild.remove();
}

function renderAgentEvidence(result, approve) {
  const { debate = [], trace_id, tool_calls = [], deep_search } = result;
  const debatePanel = byId("discover-debate");
  debatePanel.hidden = !(debate.length || tool_calls.length);
  byId("discover-trace").textContent = trace_id ? `Run trace: ${trace_id}` : "";
  byId("discover-debate-rounds").replaceChildren(...debate.map((round) => {
    const row = element("li");
    row.append(
      element("strong", `Round ${round.round}: ${round.proposals_reviewed} reviewed`),
      element("p", `Gap IDs: ${round.cited_gap_ids.join(", ") || "none"}`, "hint"),
      element("p", `Comparison IDs: ${round.comparison_ids_checked.join(", ") || "none"}`, "hint"),
      element("p", `Rejected: ${round.rejected_titles.join("; ") || "none"}`),
      element("p", `Survived: ${round.survivor_titles.join("; ") || "none"}`),
    );
    return row;
  }));
  byId("discover-tool-calls").replaceChildren(...tool_calls.map((call) => element(
    "li", toolLabel(call), "hint",
  )));
  const deepPanel = byId("discover-deep-search");
  const deepButton = byId("discover-deep-search-approve");
  deepPanel.hidden = !(deep_search?.approval_required || deep_search?.approved);
  deepButton.hidden = !deep_search?.approval_required;
  deepButton.onclick = deep_search?.approval_required ? approve : null;
  byId("discover-deep-search-note").textContent = deep_search?.approved
    ? `Local evidence lookups used: ${deep_search.lookups_used}/${deep_search.lookup_limit}.`
    : "The initial run stopped at its lookup limit. Approve searching the local evidence index again.";
}

export async function runDiscovery(profile, niche, nicheLabel, canSave, approveDeepSearch = false) {
  validation.hidden = true;
  panel.hidden = false;
  byId("discover-profile").textContent = `${describeProfile(profile)} · ${nicheLabel}`;
  signIn.hidden = true;
  list.hidden = true;
  list.replaceChildren();
  exclusions.hidden = true;
  exclusions.open = false;
  progress.hidden = true;
  progress.open = true;
  steps.replaceChildren();
  byId("discover-debate").open = false;
  renderAgentEvidence({}, null);
  error.textContent = "";
  status.hidden = false;
  status.className = "status-message";
  status.textContent = "Finding and checking ideas…";
  byId("discover-title").focus();

  try {
    const result = await streamDiscovery(profile, niche, approveDeepSearch);
    const { candidates, rejected, reason } = result;
    renderAgentEvidence(result, () => runDiscovery(profile, niche, nicheLabel, canSave, true));
    finishStep("Done");
    progress.open = false;
    list.replaceChildren(...candidates.map((candidate) => candidateRow(candidate, canSave)));
    list.hidden = !candidates.length;
    signIn.hidden = canSave || !candidates.length;
    if (candidates.length) status.className = "hint discover-count";
    status.textContent = candidates.length
      ? `${candidates.length} ${candidates.length === 1 ? "idea" : "ideas"} found.`
      : emptyReasons[reason] ?? "No ideas found.";

    if (rejected.length) {
      byId("discover-exclusion-count").textContent =
        `${rejected.length} ${rejected.length === 1 ? "idea" : "ideas"} excluded as duplicates`;
      byId("discover-rejected").replaceChildren(...rejected.map((candidate) => {
        const row = element("li");
        row.append(element("h3", candidate.draft.title), evidenceDetails(candidate));
        return row;
      }));
      exclusions.hidden = false;
    }
  } catch (failure) {
    finishStep("Stopped");
    status.hidden = true;
    error.textContent = failure.name === "TimeoutError" ? "Discover timed out. Try again." : failure.message;
  }
}

byId("back-to-validation").addEventListener("click", () => {
  showValidationResults();
  byId("verdict-title").focus();
});
