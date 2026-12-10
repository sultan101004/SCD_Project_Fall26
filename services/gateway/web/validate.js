import { createActivity, validationStates } from "./activity.js";
import { accountReady } from "./auth.js";
import { runDiscovery, showValidationResults } from "./discover.js";
import { byId, element, request } from "./dom.js";
import { initializeIdeas, selectedIdea, startWhatIf } from "./ideas.js";
import { describeProfile, formatter, verdicts } from "./result-format.js";

const form = byId("profile");
const fields = byId("profile-fields");
const saveButton = byId("save-profile-button");
const discoverButton = byId("discover-button");
const nicheChoice = byId("discover-niche");
const dateFormatter = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const historyPanel = byId("history-panel");
const historyMore = byId("history-more");
const activity = createActivity("validation-activity");
const traceLink = byId("live-trace-link");
const picked = new Set();
let historyCursor = null;
let historyRequest = 0;

const dimensions = {
  demand_pain: "Demand and pain",
  competition: "Competition",
  differentiation: "Differentiation",
  feasibility: "Feasibility",
  risk: "Risk",
  learning: "Learning value",
};

const gates = {
  evidence: "Enough evidence",
  feasibility: "Fits available hours",
  risk: "No legal or safety blocker",
  duplicate: "Distinct from alternatives",
};

const sourceNames = {
  hackernews: "Hacker News",
  github: "GitHub",
  producthunt: "Product Hunt",
};

const checks = {
  pass: ["Passed", "positive"],
  fail: ["Failed", "negative"],
  not_checked: ["Not reached", "neutral"],
};

function showError(message) {
  const error = byId("form-error");
  error.textContent = message;
  error.hidden = !message;
}

function showProfileStatus(message) {
  const status = byId("profile-status");
  status.textContent = message;
  status.hidden = !message;
}

function describeIdea(idea) {
  return `${idea.title} · Version ${idea.version}`;
}

function historyEntry(run) {
  const row = element("li");
  const button = element("button", undefined, "history-run");
  button.type = "button";
  button.dataset.runId = run.run_id;
  const label = element("span");
  if (run.idea) label.append(element("strong", describeIdea(run.idea), "history-idea"));
  label.append(document.createTextNode(describeProfile(run.profile)));
  const time = element("time", dateFormatter.format(new Date(run.started_at)), "history-time");
  time.dateTime = run.started_at;
  label.append(time);
  const state = run.status === "running" ? "Running" : "Failed";
  const [verdict, tone] = verdicts[run.verdict] ?? [state, "neutral"];
  const badge = element("span", verdict, "pill");
  badge.dataset.tone = tone;
  button.append(label, badge);
  button.addEventListener("click", () => viewSavedRun(run.run_id));
  row.className = "history-row";
  row.append(button);
  if (run.idea && run.verdict) {
    const pick = element("input", undefined, "history-pick");
    pick.type = "checkbox";
    pick.checked = picked.has(run.run_id);
    pick.setAttribute("aria-label", `Select ${describeIdea(run.idea)} for comparison`);
    pick.addEventListener("change", () => {
      if (pick.checked) picked.add(run.run_id);
      else picked.delete(run.run_id);
      updateCompareButton();
    });
    row.prepend(pick);
  }
  return row;
}

function updateCompareButton() {
  const button = byId("compare-button");
  button.disabled = picked.size !== 2;
  button.textContent = picked.size === 2 ? "Compare the 2 selected runs" : `Select 2 runs to compare (${picked.size} selected)`;
  for (const box of document.querySelectorAll(".history-pick")) box.disabled = !box.checked && picked.size >= 2;
}

function comparisonRow(label, left, right, ahead) {
  const row = element("tr");
  const cells = [element("th", label), element("td", left), element("td", right)];
  cells[0].scope = "row";
  cells[1].dataset.lead = String(ahead === "left");
  cells[2].dataset.lead = String(ahead === "right");
  row.append(...cells);
  return row;
}

function renderComparison(result) {
  const { left, right } = result;
  const heading = element("tr");
  heading.append(element("th", "Dimension"), element("th", describeIdea({ title: left.title, version: left.version })),
    element("th", describeIdea({ title: right.title, version: right.version })));
  const measure = (value) => (value === null ? "No score" : `${formatter.format(value)} / 5`);
  const rows = result.dimensions.map((item) => comparisonRow(dimensions[item.dimension], measure(item.left), measure(item.right), item.ahead));
  const total = (run) => (run.score === null ? "—" : `${formatter.format(run.score)} / 100`);
  const lead = left.score !== null && right.score !== null && left.score !== right.score
    ? (left.score > right.score ? "left" : "right") : null;
  rows.push(
    comparisonRow("Combined score", total(left), total(right), lead),
    comparisonRow("Verdict", verdicts[left.verdict][0], verdicts[right.verdict][0], null),
    comparisonRow("Profile", describeProfile(left.profile), describeProfile(right.profile), null),
  );
  byId("comparison-summary").textContent = result.summary;
  byId("comparison-table").replaceChildren(element("thead"), element("tbody"));
  byId("comparison-table").tHead.append(heading);
  byId("comparison-table").tBodies[0].append(...rows);
}

async function compareSelected() {
  const [first, second] = [...picked];
  const button = byId("compare-button");
  button.disabled = true;
  showError("");
  try {
    renderComparison(await request(`/compare?left=${first}&right=${second}`, { cache: "no-store" }));
    showValidationResults();
    activity.hide();
    traceLink.hidden = true;
    byId("verdict-card").hidden = true;
    byId("verdict-badge").hidden = true;
    byId("empty-state").hidden = true;
    byId("comparison").hidden = false;
    byId("comparison-title").focus();
  } catch (error) {
    showError(error.message);
  } finally {
    updateCompareButton();
  }
}

byId("compare-button").addEventListener("click", compareSelected);
byId("close-comparison").addEventListener("click", () => {
  byId("comparison").hidden = true;
  byId("empty-state").hidden = false;
});

async function loadHistory(older = false) {
  if (historyPanel.hidden || (older && !historyCursor)) return;
  const requestNumber = ++historyRequest;
  historyMore.disabled = true;
  const list = byId("history-list");
  const message = byId("history-status");
  if (!list.children.length) message.textContent = "Loading runs…";
  try {
    const path = older ? `/runs?before=${historyCursor}` : "/runs";
    const page = await request(path, { cache: "no-store" });
    if (requestNumber !== historyRequest) return;
    const entries = page.runs.map(historyEntry);
    if (older) list.append(...entries);
    else list.replaceChildren(...entries);
    historyCursor = page.next_before;
    historyMore.hidden = !historyCursor;
    message.textContent = list.children.length ? "" : "Your validation runs will appear here.";
    updateCompareButton();
  } catch {
    if (requestNumber === historyRequest) message.textContent = "Could not load run history. Refresh to try again.";
  } finally {
    if (requestNumber === historyRequest) historyMore.disabled = false;
  }
}

function renderEvidence(card, original) {
  const references = new Map();
  const evidence = card.evidence.map((item, index) => {
    const source = sourceNames[item.source] ?? item.source;
    const label = original ? item.title ?? source : `Sample ${source} · ${item.evidence_id}`;
    const entry = element("li");
    entry.id = `evidence-${index + 1}`;
    if (original) {
      const link = element("a", label);
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      entry.append(element("span", source, "evidence-source"), link);
      if (item.quote) {
        const excerpt = item.quote.length > 260 ? `${item.quote.slice(0, 260)}…` : item.quote;
        entry.append(element("p", excerpt, "hint"));
      }
    } else {
      entry.textContent = label;
    }
    references.set(item.evidence_id, { id: entry.id, label });
    return entry;
  });
  const details = byId("evidence-section");
  byId("evidence-title").textContent = original ? `Retrieved evidence (${evidence.length})` : "Fictional sample evidence";
  byId("evidence-summary").textContent = original
    ? (evidence.length ? "These public cards were retrieved for this run."
      : "No public cards matched this idea. Add a specific tool, audience, or problem and run validation again.")
    : "The sample uses fictional cards to reproduce the worked verdict. Save and validate your own idea to get links to public sources.";
  byId("evidence-list").replaceChildren(...evidence);
  details.hidden = !original && !evidence.length;
  details.open = original && Boolean(evidence.length);
  return references;
}

function renderDimensions(card, references, challengeable) {
  if (card.scores.every((item) => item.score === null)) {
    byId("score-hint").textContent = "Expand a dimension to see why it has no score yet.";
  } else if (card.score === null) {
    byId("score-hint").textContent = Object.values(card.gates).includes("fail")
      ? "A combined score is unavailable because a required check failed."
      : "A combined score needs supported scores for all six dimensions.";
  } else {
    byId("score-hint").textContent = "Each dimension is scored out of 5. Your goal sets how much each score counts.";
  }
  const rows = card.scores.map((item) => {
    const row = element("details", undefined, "score");
    row.open = item.dimension === "demand_pain" && item.model === "rules-based";
    const summary = element("summary");
    const measure = element("strong", item.score === null ? "Abstained" : `${formatter.format(item.score)} / 5`);
    measure.append(element("small", `${card.weights[item.dimension]}% weight`));
    summary.append(element("span", dimensions[item.dimension]), measure);
    row.append(summary, element("p", item.reason));
    for (const evidenceId of item.evidence_ids) {
      const reference = references.get(evidenceId);
      const link = element("a", reference.label);
      link.href = `#${reference.id}`;
      link.addEventListener("click", () => { byId("evidence-section").open = true; });
      const citation = element("p");
      citation.append(link);
      row.append(citation);
    }
    if (challengeable && item.score !== null) row.append(challengeControl(card, item));
    return row;
  });
  byId("dimension-scores").replaceChildren(...rows);
}

function challengeControl(card, item) {
  const control = element("div", undefined, "challenge");
  const button = element("button", "Challenge this score", "secondary");
  button.type = "button";
  const result = element("p", undefined, "hint");
  result.setAttribute("role", "status");
  result.hidden = true;
  button.addEventListener("click", async () => {
    button.disabled = true;
    result.hidden = false;
    result.textContent = "The skeptic is checking this score against its evidence…";
    try {
      const outcome = await request(`/runs/${card.run_id}/challenge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dimension: item.dimension }),
      });
      result.textContent = outcome.objection?.claim
        ? `${outcome.objection.claim} ${outcome.objection.critic_note}`
        : outcome.message;
      if (outcome.run_id) {
        result.textContent += " Opening the re-scored run…";
        await viewSavedRun(outcome.run_id);
        loadHistory();
        return;
      }
    } catch (error) {
      result.textContent = error.message;
    }
    button.disabled = false;
  });
  control.append(button, result);
  return control;
}

function attachRunTrace(runId, canInspect) {
  const section = byId("run-trace-section");
  const note = byId("run-trace-status");
  const list = byId("run-trace-list");
  section.hidden = !canInspect;
  section.open = false;
  list.replaceChildren();
  note.textContent = "";
  let loading = false;
  section.ontoggle = async () => {
    if (!section.open || section.hidden || loading) return;
    loading = true;
    note.textContent = "Loading trace…";
    try {
      const trace = await request(`/runs/${runId}/trace`, { cache: "no-store" });
      if (section.ontoggle !== thisHandler) return;
      note.textContent = `Trace for run ${trace.run_id}. Hosted usage is only shown when measured.`;
      list.replaceChildren(...trace.events.map((event) => {
        const details = event.details ?? {};
        const feedback = [
          details.service && `service: ${details.service}`,
          details.operation && `operation: ${details.operation}`,
          details.dimension && `dimension: ${details.dimension}`,
          details.input_tokens != null && `input tokens: ${details.input_tokens}`,
          details.output_tokens != null && `output tokens: ${details.output_tokens}`,
          details.token_usage_complete === false && "partial token count",
          details.cost_usd != null && `cost USD: ${details.cost_usd}`,
          details.call_limit != null && `call limit: ${details.call_limit}`,
          details.calls != null && `calls: ${details.calls}`,
        ].filter(Boolean);
        const timing = event.duration_ms == null ? "" : ` (${Math.round(event.duration_ms)} ms)`;
        return element("li", `${event.stage}: ${event.status}${timing}${feedback.length ? " · " + feedback.join(", ") : ""}`);
      }));
    } catch {
      if (section.ontoggle === thisHandler) {
        note.textContent = "Trace unavailable. It may have expired or the orchestrator may have restarted.";
      }
    } finally {
      loading = false;
    }
  };
  const thisHandler = section.ontoggle;
}

function linkToTrace(runId) {
  traceLink.querySelector("a").href = `/operations#trace=${encodeURIComponent(runId)}`;
  traceLink.hidden = false;
}

function renderChallenges(card) {
  const section = byId("challenges-section");
  section.hidden = card.challenges.length === 0;
  const items = card.challenges.map((challenge) => {
    const verdict = challenge.supported ? "Accepted by the critic" : "Defended";
    const entry = element("li", `${dimensions[challenge.dimension]} · ${verdict}. ${challenge.claim ?? ""} ${challenge.critic_note ?? ""}`);
    return entry;
  });
  byId("challenges-list").replaceChildren(...items);
}

function renderSensitivity(card) {
  const { runs, flips } = card.sensitivity;
  byId("sensitivity-section").hidden = runs === 0;
  byId("sensitivity-note").textContent = flips.length
    ? `${flips.length} of ${runs} changes flipped the verdict.`
    : `The verdict held through all ${runs} changes.`;
  const items = flips.map((flip) => {
    const unit = flip.varied === "weight" ? "%" : " / 5";
    return element("li", `${dimensions[flip.dimension]} ${flip.varied} from ${formatter.format(flip.before)}${unit} to ${formatter.format(flip.after)}${unit} gives ${verdicts[flip.verdict][0]}.`);
  });
  byId("sensitivity-flips").replaceChildren(...items);
}

function renderAlternative(card, comparison) {
  const summary = byId("run-alternative-review");
  summary.replaceChildren();
  summary.hidden = !comparison || card.gates.risk !== "pass";
  if (summary.hidden) return;
  summary.textContent = `Compared with ${comparison.product} · ${comparison.note}`;
  const source = card.evidence.find((item) => item.url === comparison.source_url);
  if (source) {
    const link = element("a", "View compared source");
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    summary.append(document.createTextNode(" "), link);
  } else {
    summary.append(document.createTextNode(" Copy a source URL from this run’s retrieved evidence to finish the comparison."));
  }
}

function renderCard({ run_id: runId, verdict: card, profile, idea, challenged_run: challengedRun }) {
  const badge = byId("verdict-badge");
  const [label, tone] = verdicts[card.verdict];
  badge.textContent = label;
  badge.dataset.tone = tone;
  badge.hidden = false;
  byId("run-idea").hidden = false;
  byId("run-idea").textContent = idea ? `${describeIdea(idea)}${challengedRun ? " · After a challenge" : ""}` : "Sample run";
  const estimate = idea?.estimated_hours;
  byId("run-profile").textContent = estimate == null
    ? describeProfile(profile)
    : `${describeProfile(profile)} · ${formatter.format(estimate)} estimated build hours`;
  byId("verdict-reason").textContent = card.reason;
  byId("total-score").textContent = card.score === null ? "—" : `${formatter.format(card.score)} / 100`;
  byId("confidence").textContent = card.confidence === null ? "—" : `${formatter.format(card.confidence * 100)}%`;
  byId("stability").textContent = { STABLE: "Stable", BORDERLINE: "Borderline" }[card.stability] ?? "—";

  const gateItems = Object.entries(gates).map(([key, name]) => {
    const row = element("li");
    const selfReview = key === "risk" && Boolean(idea);
    const reviewNeeded = selfReview && card.gates.feasibility === "pass" && card.gates.risk === "not_checked";
    const alternative = key === "duplicate" && Boolean(idea);
    const comparisonNeeded = alternative && card.gates.risk === "pass" && card.gates.duplicate === "not_checked";
    let [status, statusTone] = checks[card.gates[key]];
    if (reviewNeeded || comparisonNeeded) {
      status = comparisonNeeded && idea.alternative_review ? "Source needed" : "Review needed";
      statusTone = "warning";
    }
    const indicator = element("span", status, "pill");
    indicator.dataset.tone = statusTone;
    row.append(element("span", selfReview ? "Legal and safety self-review" : alternative ? "Existing alternatives" : name), indicator);
    return row;
  });
  byId("gate-checks").replaceChildren(...gateItems);
  const note = card.gates.risk === "pass" ? idea?.risk_review?.note : null;
  const review = byId("run-risk-review");
  review.hidden = !note;
  review.textContent = note ? `Your review · ${note}` : "";
  renderAlternative(card, idea?.alternative_review);
  renderDimensions(card, renderEvidence(card, Boolean(idea)), Boolean(idea));
  renderChallenges(card);
  attachRunTrace(runId, !byId("sign-out-button").hidden);
  linkToTrace(runId);
  renderSensitivity(card);

  const origin = idea?.whatif;
  const whatIfNote = byId("run-whatif");
  whatIfNote.hidden = !origin;
  whatIfNote.textContent = origin
    ? `Applied from version ${origin.from_version} · ${origin.change} Projected ${formatter.format(origin.projected_score)} / 100 (${verdicts[origin.projected_verdict][0]}), `
      + `actual ${card.score === null ? "no combined score" : `${formatter.format(card.score)} / 100`} (${verdicts[card.verdict][0]}).`
    : "";
  const preview = card.what_would_make_go.changes[0];
  const advice = preview
    ? `${preview.change} The preview gives ${formatter.format(preview.new_score)} / 100 and ${preview.stability.toLowerCase()} GO.`
    : card.what_would_make_go.next_step;
  byId("what-if").hidden = !advice;
  byId("what-if-text").textContent = advice ?? "";
  const apply = byId("apply-what-if");
  apply.hidden = !(preview && idea);
  apply.onclick = () => startWhatIf({
    ideaId: idea.idea_id, version: idea.version, runId, changeIndex: 0, change: preview.change,
  });
  byId("comparison").hidden = true;
  byId("verdict-card").hidden = false;
  byId("verdict-title").focus();
}

async function loadExample() {
  try {
    const [example, savedProfile, budget] = await Promise.all([
      request("/example"),
      accountReady.then(() => request("/profile", { cache: "no-store" })).catch(() => {
        showProfileStatus("Saved profile unavailable. Using the sample defaults.");
        return null;
      }),
      request("/scoring-budget").catch(() => null),
    ]);
    await initializeIdeas(example, await accountReady);
    const profile = savedProfile ?? example.default_profile;
    form.elements.goal.value = profile.goal;
    form.elements.available_hours.value = profile.available_hours;
    if (budget?.max_calls > 0) {
      byId("scoring-approval").hidden = false;
      const estimate = budget.estimated_usd === null
        ? "No dollar estimate is configured."
        : `Estimated cost US${new Intl.NumberFormat("en-US", {
          style: "currency", currency: "USD", maximumFractionDigits: 6,
        }).format(budget.estimated_usd)}.`;
      byId("scoring-budget-hint").textContent = `Up to ${budget.max_calls} scorer calls for your own idea. ${estimate}`;
    }
    if (savedProfile) showProfileStatus("Saved profile loaded.");
    fields.disabled = false;
  } catch {
    byId("idea-title").textContent = "Sample idea unavailable";
    showError("Reload the page to try again.");
  }
}

async function saveProfile(profile) {
  showProfileStatus("Saving profile…");
  try {
    await request("/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(profile),
    });
    showProfileStatus("Profile saved.");
  } catch {
    showProfileStatus("");
    showError("Could not save your profile. Try again.");
    byId("form-error").focus();
  }
}

async function awaitRun(runId) {
  linkToTrace(runId);
  for (let attempt = 0; attempt < 180; attempt += 1) {
    const snapshot = await request(`/runs/${runId}/activity`, { cache: "no-store" }).catch(() => null);
    const run = snapshot?.run ?? await request(`/runs/${runId}`, { cache: "no-store" });
    const state = validationStates[run.status];
    if (snapshot) activity.snapshot(snapshot.trace, state);
    else activity.finish("Unavailable");
    if (run.status === "completed") {
      renderCard(run);
      return;
    }
    if (run.status === "failed") throw new Error(run.error);
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
  throw new Error("This run is taking longer than expected. Try running validation again.");
}

async function runValidation(profile, idea) {
  const approval = byId("approve-hosted-scoring");
  const approveHosted = approval.checked;
  approval.checked = false;
  showValidationResults();
  traceLink.hidden = true;
  activity.start();
  byId("verdict-badge").hidden = true;
  byId("verdict-card").hidden = true;
  byId("empty-state").hidden = true;
  byId("comparison").hidden = true;
  byId("run-status").textContent = idea ? `Searching for evidence for ${describeIdea(idea)}…` : "Checking the sample idea…";
  byId("run-status").hidden = false;
  byId("verdict-title").focus();
  try {
    const { run_id: runId } = await request("/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(idea ? {
        ...profile,
        idea: { idea_id: idea.idea_id, version: idea.version },
        approve_hosted_scoring: approveHosted,
      } : profile),
    });
    await awaitRun(runId);
  } catch (error) {
    activity.finish("Failed");
    byId("empty-state").hidden = false;
    showError(error.message);
    byId("form-error").focus();
  } finally {
    byId("run-status").hidden = true;
    loadHistory();
  }
}

async function viewSavedRun(runId) {
  if (fields.disabled) return;
  fields.disabled = true;
  showValidationResults();
  traceLink.hidden = true;
  activity.hide();
  const status = byId("run-status");
  status.textContent = "Opening saved run…";
  status.hidden = false;
  byId("verdict-badge").hidden = true;
  byId("verdict-card").hidden = true;
  byId("empty-state").hidden = true;
  showError("");
  try {
    const run = await request(`/runs/${runId}`, { cache: "no-store" });
    if (run.status === "completed") {
      renderCard(run);
      status.hidden = true;
    } else if (run.status === "running") {
      activity.start();
      status.textContent = "Watching this validation run…";
      await awaitRun(runId);
      status.hidden = true;
      loadHistory();
    } else {
      const inputs = [run.idea && describeIdea(run.idea), describeProfile(run.profile)].filter(Boolean).join(" · ");
      status.textContent = `${inputs}. ${run.error}`;
    }
  } catch (error) {
    activity.finish("Failed");
    status.textContent = error.message;
  } finally {
    fields.disabled = false;
  }
}

form.addEventListener("input", () => showProfileStatus(""));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showError("");
  const profile = {
    goal: form.elements.goal.value,
    available_hours: form.elements.available_hours.valueAsNumber,
  };
  const saving = event.submitter === saveButton;
  fields.disabled = true;
  try {
    if (saving) {
      await saveProfile(profile);
    } else if (event.submitter === discoverButton) {
      await runDiscovery(profile, nicheChoice.value, nicheChoice.selectedOptions[0].textContent, Boolean(await accountReady));
    } else {
      await runValidation(profile, selectedIdea());
    }
  } catch (error) {
    showError(error.message);
    byId("form-error").focus();
  } finally {
    fields.disabled = false;
    if (saving && byId("form-error").hidden) saveButton.focus();
  }
});

historyMore.addEventListener("click", () => loadHistory(true));
document.addEventListener("whatif-applied", async ({ detail }) => {
  showValidationResults();
  traceLink.hidden = true;
  activity.start();
  byId("verdict-badge").hidden = true;
  byId("verdict-card").hidden = true;
  byId("empty-state").hidden = true;
  showError("");
  byId("run-status").textContent = "Scoring the new version…";
  byId("run-status").hidden = false;
  byId("verdict-title").focus();
  try {
    await awaitRun(detail.runId);
  } catch (error) {
    activity.finish("Failed");
    byId("empty-state").hidden = false;
    showError(error.message);
  } finally {
    byId("run-status").hidden = true;
    loadHistory();
  }
});
accountReady.then((account) => {
  if (!account) return;
  historyPanel.hidden = false;
  return loadHistory();
});
loadExample();
