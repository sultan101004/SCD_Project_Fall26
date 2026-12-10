import { byId, element, externalLink, request } from "./dom.js";

const panel = byId("ideas-panel");
const picker = byId("idea-picker");
const choice = byId("idea-select");
const versionChoice = byId("version-select");
const versionControls = byId("version-controls");
const dialog = byId("idea-dialog");
const form = byId("idea-form");
const draftFields = byId("idea-draft-fields");
const taskList = byId("build-tasks");
const addTask = byId("add-build-task");
const riskStatus = byId("draft-risk-status");
const riskNote = byId("draft-risk-note");
const alternativeFinding = byId("draft-alternative-finding");
const alternativeProduct = byId("draft-alternative-product");
const alternativeSource = byId("draft-alternative-source");
const alternativeNote = byId("draft-alternative-note");
const reviewLabels = { no_blocker: "No blocker found", blocker: "Blocker found" };
const hoursFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const taskLimit = 20;
let example;
let library = [];
let versions = [];
let editing = null;
let pendingWhatIf = null;

function showMessage(id, text) {
  const message = byId(id);
  message.textContent = text;
  message.hidden = !text;
}

export function selectedIdea() {
  if (!panel.hidden && picker.disabled) {
    throw new Error("Wait for the idea to load before running validation.");
  }
  return versions.find((version) => String(version.version) === versionChoice.value) ?? null;
}

function renderIdea(version) {
  const original = Boolean(version);
  byId("idea-label").textContent = original ? `Your idea · Version ${version.version}` : "Sample idea";
  byId("idea-title").textContent = version?.title ?? example.title;
  byId("idea-description").textContent = version?.problem ?? example.description;
  byId("sample-evidence-note").hidden = original;
  byId("validate-action").textContent = original ? "Run validation" : "Run sample validation";
  byId("idea-users-row").hidden = !original;
  byId("idea-users").textContent = version?.target_users ?? "";
  const estimate = original ? sumHours(version.build_tasks) : example.estimated_hours;
  byId("idea-estimate").hidden = estimate === null;
  byId("idea-estimate-missing").hidden = !original || estimate !== null;
  byId("estimated-hours").textContent = estimate === null ? "" : hoursFormatter.format(estimate);
  byId("idea-risk").hidden = !original;
  byId("idea-risk-status").textContent = reviewLabels[version?.risk_review?.status] ?? "Review pending";
}

function sumHours(tasks) {
  const hours = (tasks ?? []).map((task) => task.hours).filter((value) => Number.isFinite(value) && value > 0);
  return hours.length ? hours.reduce((total, value) => total + value, 0) : null;
}

function readTasks() {
  return Array.from(taskList.children, (row) => ({
    name: row.querySelector("[name='task_name']").value.trim(),
    hours: row.querySelector("[name='task_hours']").valueAsNumber,
  }));
}

function updateEstimate() {
  const hours = sumHours(readTasks());
  const output = byId("build-estimate-total");
  output.hidden = hours === null;
  output.value = hours === null ? "" : `${hoursFormatter.format(hours)} estimated hours`;
  addTask.disabled = taskList.children.length >= taskLimit;
}

function appendTask(task) {
  const row = element("div", undefined, "build-task");
  const nameLabel = element("label", "Task", "build-task-name");
  const name = element("input");
  name.name = "task_name";
  name.required = true;
  name.maxLength = 120;
  name.value = task?.name ?? "";
  nameLabel.append(name);

  const hoursLabel = element("label", "Hours", "build-task-hours");
  const hours = element("input");
  hours.name = "task_hours";
  hours.type = "number";
  hours.min = "0";
  hours.max = "100000";
  hours.step = "any";
  hours.required = true;
  hours.value = task?.hours ?? "";
  hoursLabel.append(hours);

  const remove = element("button", "Remove", "secondary");
  remove.type = "button";
  remove.addEventListener("click", () => {
    row.remove();
    updateEstimate();
    addTask.focus();
  });
  row.append(nameLabel, hoursLabel, remove);
  taskList.append(row);
  return name;
}

function renderLibrary(selected = "") {
  choice.replaceChildren(new Option("Sample idea", ""));
  for (const item of library) choice.add(new Option(item.title, item.idea_id));
  choice.value = selected;
}

function renderVersions(items) {
  versions = items;
  versionChoice.replaceChildren(...items.map((item) => new Option(`Version ${item.version}`, item.version)));
  versionControls.hidden = !items.length;
  renderIdea(items[0]);
}

function updateRiskNote() {
  const reviewed = Boolean(riskStatus.value);
  byId("risk-note-field").hidden = !reviewed;
  riskNote.required = reviewed;
}

function updateAlternativeFields() {
  const compared = Boolean(alternativeFinding.value);
  byId("alternative-fields").hidden = !compared;
  for (const input of [alternativeProduct, alternativeSource, alternativeNote]) input.required = compared;
}

export async function initializeIdeas(sample, account) {
  example = sample;
  renderIdea(null);
  if (!account) return;
  panel.hidden = false;
  picker.disabled = true;
  try {
    library = await request("/ideas", { cache: "no-store" });
    renderLibrary();
  } catch (error) {
    showMessage("idea-picker-message", error.message);
  } finally {
    picker.disabled = false;
  }
}

choice.addEventListener("change", async () => {
  showMessage("idea-picker-message", "");
  const previous = versions[0]?.idea_id ?? "";
  if (!choice.value) {
    renderVersions([]);
    return;
  }
  picker.disabled = true;
  try {
    renderVersions(await request(`/ideas/${choice.value}/versions`, { cache: "no-store" }));
  } catch (error) {
    choice.value = previous;
    showMessage("idea-picker-message", error.message);
  } finally {
    picker.disabled = false;
  }
});
versionChoice.addEventListener("change", () => renderIdea(selectedIdea()));

function openEditor(version, { whatIf = null, draft = version, evidence = null } = {}) {
  editing = version;
  pendingWhatIf = whatIf;
  form.elements.title.value = draft?.title ?? "";
  form.elements.problem.value = draft?.problem ?? "";
  form.elements.target_users.value = draft?.target_users ?? "";
  taskList.replaceChildren();
  for (const task of draft?.build_tasks ?? []) appendTask(task);
  updateEstimate();
  riskStatus.value = draft?.risk_review?.status ?? "";
  riskNote.value = draft?.risk_review?.note ?? "";
  updateRiskNote();
  alternativeFinding.value = draft?.alternative_review?.finding ?? "";
  alternativeProduct.value = draft?.alternative_review?.product ?? "";
  alternativeSource.value = draft?.alternative_review?.source_url ?? "";
  alternativeNote.value = draft?.alternative_review?.note ?? "";
  updateAlternativeFields();
  byId("idea-dialog-title").textContent = version ? `Edit version ${version.version}` : "New idea";
  byId("save-idea").textContent = whatIf ? "Save and validate new version" : version ? "Save new version" : "Save idea";
  byId("whatif-brief").hidden = !whatIf;
  byId("whatif-brief").textContent = whatIf
    ? `Proposed change: ${whatIf.change} Edit the idea so it does this, then save. The engine will score the new version.`
    : "";
  const discovery = byId("discovery-brief");
  discovery.hidden = !evidence;
  discovery.replaceChildren();
  if (evidence) {
    discovery.append("Review the problem and build estimate before saving. Source: ", externalLink(evidence));
  }
  showMessage("idea-form-error", "");
  dialog.showModal();
}

export function openDiscoveredIdea(candidate) {
  openEditor(null, { draft: candidate.draft, evidence: candidate.evidence.evidence });
}

export async function startWhatIf(context) {
  showMessage("idea-picker-message", "");
  try {
    let latest = versions[0]?.idea_id === context.ideaId ? versions : null;
    if (!latest) latest = await request(`/ideas/${context.ideaId}/versions`, { cache: "no-store" });
    if (latest[0].version !== context.version) {
      throw new Error("A newer version exists. Run validation on the latest version before applying a change.");
    }
    openEditor(latest[0], { whatIf: context });
  } catch (error) {
    showMessage("idea-picker-message", error.message);
  }
}

byId("new-idea-button").addEventListener("click", () => openEditor(null));
byId("edit-idea-button").addEventListener("click", () => openEditor(versions[0]));
addTask.addEventListener("click", () => {
  appendTask().focus();
  updateEstimate();
});
taskList.addEventListener("input", updateEstimate);
riskStatus.addEventListener("change", updateRiskNote);
alternativeFinding.addEventListener("change", updateAlternativeFields);
byId("close-idea-dialog").addEventListener("click", () => dialog.close());
dialog.addEventListener("cancel", (event) => {
  if (draftFields.disabled) event.preventDefault();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showMessage("idea-form-error", "");
  const draft = {
    title: form.elements.title.value.trim(),
    problem: form.elements.problem.value.trim(),
    target_users: form.elements.target_users.value.trim(),
    build_tasks: readTasks(),
    risk_review: riskStatus.value ? { status: riskStatus.value, note: riskNote.value.trim() } : null,
    alternative_review: alternativeFinding.value ? {
      finding: alternativeFinding.value,
      product: alternativeProduct.value.trim(),
      source_url: alternativeSource.value.trim(),
      note: alternativeNote.value.trim(),
    } : null,
  };
  if (!draft.title || !draft.problem || !draft.target_users) {
    showMessage("idea-form-error", "Fill in all three fields.");
    return;
  }
  if (draft.build_tasks.some((task) => !task.name || !Number.isFinite(task.hours) || task.hours <= 0)) {
    showMessage("idea-form-error", "Enter a name and a positive number of hours for each task.");
    return;
  }
  if (draft.risk_review && !draft.risk_review.note) {
    showMessage("idea-form-error", "Enter a short note about your review.");
    return;
  }
  const comparison = draft.alternative_review;
  if (comparison && (!comparison.product || !/^https?:\/\//i.test(comparison.source_url) || !comparison.note)) {
    showMessage("idea-form-error", "Enter a product name, a retrieved HTTP or HTTPS link, and a comparison note.");
    return;
  }
  const previous = editing;
  const whatIf = pendingWhatIf;
  const path = whatIf
    ? `/ideas/${previous.idea_id}/whatif`
    : previous ? `/ideas/${previous.idea_id}/versions` : "/ideas";
  if (previous) draft.expected_version = previous.version;
  if (whatIf) Object.assign(draft, { run_id: whatIf.runId, change_index: whatIf.changeIndex });
  draftFields.disabled = true;
  byId("close-idea-dialog").disabled = true;
  try {
    const response = await request(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(draft),
    });
    const saved = whatIf ? response.idea : response;
    library = [saved, ...library.filter((item) => item.idea_id !== saved.idea_id)];
    renderLibrary(saved.idea_id);
    renderVersions(previous ? [saved, ...versions.filter((item) => item.version !== saved.version)] : [saved]);
    showMessage("idea-picker-message", `Version ${saved.version} saved.`);
    dialog.close();
    if (whatIf) document.dispatchEvent(new CustomEvent("whatif-applied", { detail: { runId: response.run_id } }));
  } catch (error) {
    showMessage("idea-form-error", error.message);
  } finally {
    draftFields.disabled = false;
    byId("close-idea-dialog").disabled = false;
  }
});
