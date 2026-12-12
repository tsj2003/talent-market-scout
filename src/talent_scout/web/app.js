"use strict";

/**
 * @typedef {{role: string, location: string, seniority?: string | null,
 *   work_mode?: string | null, currency?: string | null}} HiringRequest
 * @typedef {{titles: string[], location: string, seniority: string, work_mode: string,
 *   days: number, target: number, as_of: string}} SearchPlan
 * @typedef {{key: string, prompt: string}} Question
 * @typedef {{code: string, message: string}} RunError
 * @typedef {{currency: string, period: string, min: number, max: number, p25: number,
 *   median: number, p75: number, observations: number}} PayBand
 * @typedef {{id: string, title: string, employer: string, url: string,
 *   location: string, published_at?: string | null,
 *   annual_base_pay?: {minimum: number, maximum: number, currency: string, tier?: string}, structured_pay_disclosed?: boolean,
 *   skill_evidence?: {skill: string, quote: string}[]}} Posting
 * @typedef {{key: string, title: string, finding: string, confidence: string,
 *   evidence_count: number, posting_ids: string[]}} Insight
 * @typedef {{name: string, count: number}} Ranking
 * @typedef {{attempt: number, query: {titles: string[], location: string, days: number},
 *   source: string, boards: string[], matched: number, added: number,
 *   issues: {board: string, code: string}[]}} Attempt
 * @typedef {{request: HiringRequest, summary: string, insights: Insight[],
 *   recommendations: {job_title: string, salary_band: PayBand | null, lead_skills: string[]},
 *   outlook: {level: string, reason: string, evidence_status?: 'supported'|'insufficient_evidence'}, evidence: Posting[],
 *   metrics: {postings: number, matching_postings?: number, posted_last_30: number, pay_disclosed: number,
 *     usable_pay: number, pay: PayBand | null, employers: Ranking[], skills: Ranking[]},
 *   run_notes: {clarifications: {question: Question, answer: string}[],
 *     approval?: {action: 'approve'|'edit', approved: SearchPlan, proposed: SearchPlan} | null,
 *     postings_analyzed: number, assumptions: string[], attempts: Attempt[], as_of: string}}} Brief
 * @typedef {{id: string, version: number, status: 'running'|'awaiting_input'|'awaiting_plan'|'completed'|'failed',
 *   request: HiringRequest, questions: Question[], plan: SearchPlan | null, brief: Brief | null, error: RunError | null}} Run
 */

/** @param {string} id */
function byId(id) {
  const element = document.getElementById(id);
  if (!element) throw new Error(`The interface is missing #${id}.`);
  return element;
}

/**
 * @template {keyof HTMLElementTagNameMap} Tag
 * @param {Tag} tag @param {string} [text] @param {string} [className]
 */
function make(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

const intakeForm = /** @type {HTMLFormElement} */ (byId("intake-form"));
const clarificationForm = /** @type {HTMLFormElement} */ (byId("clarification-form"));
const planForm = /** @type {HTMLFormElement} */ (byId("plan-form"));
const planTitles = /** @type {HTMLTextAreaElement} */ (byId("plan-titles"));
const startButton = /** @type {HTMLButtonElement} */ (byId("start-run"));
const resumeButton = /** @type {HTMLButtonElement} */ (byId("resume-run"));
const approveButton = /** @type {HTMLButtonElement} */ (byId("approve-run"));
const countFormat = new Intl.NumberFormat("en-US");
const percentFormat = new Intl.NumberFormat("en-US", { style: "percent" });
const stateSections = ["empty-state", "loading-state", "clarification", "plan-review", "failure-state", "brief"];
const readTimeoutMs = 30_000;
const readRetryDelaysMs = [500, 1000, 2000];
const activeReadRetryMs = 5000;
/** @type {Run | null} */
let currentRun = null;
let currentId = new URL(location.href).searchParams.get("run");
/** @type {{body: string, key: string} | null} */
let createAttempt = null;
/** @type {number | undefined} */
let pollTimer;

class RequestError extends Error {
  /** @param {string} message @param {number} status */
  constructor(message, status) {
    super(message);
    this.status = status;
  }

  get transient() {
    return this.status === 0 || this.status === 408 || this.status === 429 || this.status >= 500;
  }
}

/** @param {string} id */
function runPath(id) {
  return `/api/runs/${encodeURIComponent(id)}`;
}

/** @param {string} path @param {RequestInit} [options] @returns {Promise<Run>} */
async function fetchRun(path, options) {
  const networkMessage = "Could not reach Talent Scout. Check that the server is running and try again.";
  let response;
  try {
    response = await fetch(path, { cache: "no-store", ...options });
  } catch {
    throw new RequestError(networkMessage, 0);
  }
  let data;
  try {
    data = await response.json();
  } catch (error) {
    // Preserve HTTP error statuses even when a gateway responds with plain text.
    if (response.ok && !(error instanceof SyntaxError)) throw new RequestError(networkMessage, 0);
  }
  if (!response.ok || !data) {
    const message = data?.error?.message ?? "Talent Scout could not complete this request. Try again.";
    throw new RequestError(message, response.status);
  }
  return data;
}

/** @param {string} id @returns {Promise<Run>} */
async function readRun(id) {
  const active = currentRun?.id === id && currentRun.status === "running";
  for (let attempt = 0; ; attempt++) {
    try {
      return await fetchRun(runPath(id), { signal: AbortSignal.timeout(readTimeoutMs) });
    } catch (error) {
      if (!(error instanceof RequestError) || !error.transient) throw error;
      const delay = readRetryDelaysMs[attempt] ?? (active ? activeReadRetryMs : undefined);
      if (delay === undefined) throw error;
      byId("loading-description").textContent = "Reconnecting to this investigation…";
      await new Promise(resolve => window.setTimeout(resolve, delay));
    }
  }
}

async function loadCurrencyPreference() {
  const currencyInput = /** @type {HTMLInputElement} */ (byId("currency"));
  const help = byId("currency-help");
  try {
    const response = await fetch("/api/preferences", { cache: "no-store" });
    if (!response.ok) throw new Error("Currency unavailable.");
    const { currency } = await response.json();
    if (currency !== null && (typeof currency !== "string" || !/^[A-Z]{3}$/.test(currency))) {
      throw new Error("Invalid currency preference.");
    }
    currencyInput.placeholder = currency ?? "USD";
    help.textContent = currency
      ? `Your saved currency is ${currency}. Enter a new code to change it for this and future investigations in this browser.`
      : "The default is USD. Enter a currency to remember it for future investigations in this browser.";
  } catch {
    help.textContent = "Couldn’t load your currency preference. Leave the field blank to use your current default or enter a new code.";
  }
}

/** @param {FormData} data @param {string} name */
function formValue(data, name) {
  return String(data.get(name) ?? "").trim();
}

/** @param {string} id @param {string} [message] */
function setError(id, message) {
  const element = byId(id);
  element.textContent = message ?? "";
  element.hidden = !message;
  if (message) element.focus();
}

/** @param {HTMLFormElement} form @param {FormData} data @param {string[]} requiredNames */
function checkRequired(form, data, requiredNames) {
  for (const name of requiredNames) {
    const field = form.elements.namedItem(name);
    if (field instanceof HTMLInputElement && !formValue(data, name)) {
      field.value = "";
      field.reportValidity();
      return false;
    }
  }
  return true;
}

/** @param {string} sectionId @param {string} state @param {string} statusText @param {number} step */
function showState(sectionId, state, statusText, step) {
  for (const id of stateSections) byId(id).hidden = id !== sectionId;
  const status = byId("status");
  status.dataset.state = state;
  if (status.textContent !== statusText) status.textContent = statusText;
  document.querySelectorAll(".progress li").forEach((node, index) => {
    const item = /** @type {HTMLElement} */ (node);
    item.dataset.done = String(index < step);
    if (index === step) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
}

/** @param {string} message @param {boolean} canReload @param {boolean} [focus] */
function showFailure(message, canReload, focus) {
  byId("failure-detail").textContent = message;
  byId("reload-run").hidden = !canReload;
  showState("failure-state", "error", "Unavailable", -1);
  if (focus) byId("failure-title").focus();
}

/** @param {string} value */
function prettyWorkMode(value) {
  /** @type {Record<string, string>} */
  const labels = { any: "Any", remote: "Remote", onsite: "On-site", hybrid: "Hybrid" };
  return labels[value] ?? value;
}

/** @param {HTMLDListElement} list @param {string} label @param {string} value @param {string} className */
function addDefinition(list, label, value, className) {
  const row = make("div", undefined, className);
  row.append(make("dt", label), make("dd", value));
  list.append(row);
}

/** @param {HiringRequest} request */
function renderRequest(request) {
  const list = make("dl", undefined, "request-list");
  addDefinition(list, "Job title", request.role, "request-row");
  addDefinition(list, "Location", request.location, "request-row");
  if (request.seniority) addDefinition(list, "Seniority", request.seniority, "request-row");
  if (request.work_mode) addDefinition(list, "Work mode", prettyWorkMode(request.work_mode), "request-row");
  if (request.currency) addDefinition(list, "Currency", request.currency, "request-row");
  byId("intake-description").textContent = "Scope for this investigation.";
  byId("request-summary").replaceChildren(list);
  byId("request-summary").hidden = false;
  intakeForm.hidden = true;
}

/** @param {Question[]} questions */
function renderQuestions(questions) {
  byId("questions").replaceChildren(...questions.map((question, index) => {
    const input = make("input");
    const label = make("label", question.prompt);
    const group = make("div", undefined, "field");
    input.id = `answer-${index}`;
    input.name = question.key;
    input.required = true;
    input.maxLength = 120;
    input.autocomplete = "off";
    label.htmlFor = input.id;
    group.append(label, input);
    return group;
  }));
  setError("clarification-error");
}

/** @param {SearchPlan} plan */
function renderPlan(plan) {
  planTitles.value = plan.titles.join("\n");
  planTitles.setCustomValidity("");
  for (const name of /** @type {const} */ (["location", "work_mode", "seniority", "days", "target"])) {
    const field = planForm.elements.namedItem(name);
    if (field instanceof HTMLInputElement || field instanceof HTMLSelectElement) {
      field.value = String(plan[name]);
    }
  }
  byId("plan-date").textContent = plan.as_of;
  byId("plan-date").setAttribute("datetime", plan.as_of);
  setError("plan-error");
}

/** @param {number} amount @param {string} currency */
function formatMoney(amount, currency) {
  return `${currency} ${countFormat.format(Math.round(amount))}`;
}

/** @param {PayBand | null} band */
function formatBand(band) {
  return band ? formatRange(band.p25, band.p75, band.currency) : "Insufficient salary evidence";
}

/** @param {number} minimum @param {number} maximum @param {string} currency */
function formatRange(minimum, maximum, currency) {
  const lower = formatMoney(minimum, currency);
  return minimum === maximum ? `${lower} per year` : `${lower}–${countFormat.format(Math.round(maximum))} per year`;
}

/** @param {string} url @returns {string | null} */
function postingUrl(url) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === "https:" && !parsed.username && !parsed.password) {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

/** @param {Posting[]} postings @param {string} [insightTitle] @param {boolean} [open] */
function renderSources(postings, insightTitle, open = false) {
  const list = byId("source-postings");
  list.replaceChildren(...postings.map((posting) => {
    const item = make("li");
    const url = postingUrl(posting.url);
    const title = `${posting.title} at ${posting.employer}`;
    if (url) {
      const link = make("a", title);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
    } else {
      item.append(make("strong", title));
    }
    const date = posting.published_at?.slice(0, 10);
    item.append(make("span", [posting.location, date].filter(Boolean).join(" · "), "source-meta"));
    const pay = posting.annual_base_pay;
    if (pay) {
      const amount = formatRange(pay.minimum, pay.maximum, pay.currency);
      item.append(make("span", [amount, pay.tier].filter(Boolean).join(" · "), "source-meta"));
    } else if (posting.structured_pay_disclosed) {
      item.append(make("span", "Base pay disclosed; no comparable range for this market and currency.", "source-meta"));
    }
    if (posting.skill_evidence?.length) {
      const details = make("details", undefined, "source-skills");
      details.append(make("summary", "Counted skills and source quotes"));
      for (const { skill, quote } of posting.skill_evidence) {
        details.append(make("p", `${skill} · “${quote}”`));
      }
      item.append(details);
    }
    return item;
  }));
  byId("evidence-section").hidden = !postings.length;
  const disclosure = /** @type {HTMLDetailsElement} */ (byId("evidence-details"));
  disclosure.open = open;
  byId("all-sources").hidden = !insightTitle;
  const sourceLabel = postings.length === 1 ? "source posting" : "source postings";
  const title = insightTitle ? ` for ${insightTitle}` : "";
  byId("source-count").textContent = `View ${countFormat.format(postings.length)} ${sourceLabel}${title}`;
}

/** @param {Ranking[]} ranking @param {number} total @param {string} title */
function renderRanking(ranking, total, title) {
  const section = make("section", undefined, "ranking");
  section.append(make("h5", title));
  const list = make("ul");
  for (const { name, count } of ranking) {
    const row = make("li");
    const caption = make("div", undefined, "ranking-caption");
    caption.append(make("span", name), make("span", countFormat.format(count)));
    const meter = make("meter");
    meter.max = total;
    meter.value = count;
    meter.setAttribute("aria-hidden", "true");
    row.append(caption, meter);
    list.append(row);
  }
  section.append(list);
  return section;
}

/** @param {Brief} brief */
function renderFindings(brief) {
  const findings = byId("findings");
  findings.replaceChildren(...brief.insights.map((insight) => {
    const card = make("section", undefined, "finding");
    const confidence = make("span", `${insight.confidence} confidence`, "confidence");
    confidence.dataset.level = insight.confidence.toLowerCase();
    const meta = make("div", undefined, "finding-meta");
    const count = insight.evidence_count;
    meta.append(confidence, make("span", `${countFormat.format(count)} ${count === 1 ? "posting" : "postings"}`));
    const references = new Set(insight.posting_ids);
    const postings = brief.evidence.filter(({ id }) => references.has(id));
    if (postings.length) {
      const link = make("a", "Sources", "source-anchor");
      link.href = "#evidence-section";
      link.setAttribute("aria-label", `Source postings for ${insight.title}`);
      link.addEventListener("click", (event) => {
        event.preventDefault();
        renderSources(postings, insight.title, true);
        const title = byId("evidence-title");
        title.focus({ preventScroll: true });
        title.scrollIntoView({ block: "start" });
      });
      meta.append(link);
    }
    card.append(make("h5", insight.title), make("p", insight.finding, "finding-value"), meta);
    return card;
  }));

  const metrics = brief.metrics;
  const stats = make("dl", undefined, "metric-list");
  addDefinition(stats, "Matching postings found", countFormat.format(metrics.matching_postings ?? metrics.postings), "metric");
  addDefinition(stats, "Postings analysed", countFormat.format(metrics.postings), "metric");
  addDefinition(stats, "Postings in the past 30 days", countFormat.format(metrics.posted_last_30), "metric");
  const disclosed = metrics.postings > 0 ? percentFormat.format(metrics.pay_disclosed / metrics.postings) : "—";
  addDefinition(stats, "Pay disclosed", disclosed, "metric");
  if (metrics.pay) {
    addDefinition(stats, "Median advertised pay", `${formatMoney(metrics.pay.median, metrics.pay.currency)} / year`, "metric");
    addDefinition(stats, "Middle 50% of advertised pay", formatBand(metrics.pay), "metric");
    addDefinition(stats, "Observed salary range", formatRange(metrics.pay.min, metrics.pay.max, metrics.pay.currency), "metric");
    addDefinition(stats, "Salary observations", countFormat.format(metrics.pay.observations), "metric");
  }
  const rankings = make("div", undefined, "rankings");
  if (metrics.employers.length) rankings.append(renderRanking(metrics.employers, metrics.postings, "Top employers"));
  if (metrics.skills.length) rankings.append(renderRanking(metrics.skills, metrics.postings, "Most requested skills"));
  byId("market-metrics").replaceChildren(stats, rankings);
}

/** @param {Brief} brief */
function renderNotes(brief) {
  const notes = brief.run_notes;
  const count = notes.postings_analyzed;
  const evidenceLine = make("p", `${countFormat.format(count)} relevant ${count === 1 ? "posting" : "postings"} analysed as of ${notes.as_of.slice(0, 10)}.`);
  const sections = [/** @type {HTMLElement} */ (evidenceLine)];
  if (notes.clarifications.length) {
    const clarificationList = make("dl", undefined, "notes-clarifications");
    for (const entry of notes.clarifications) {
      addDefinition(clarificationList, entry.question.prompt, entry.answer, "request-row");
    }
    sections.push(clarificationList);
  }
  if (notes.approval) {
    const plan = notes.approval.approved;
    const review = make("details");
    const summary = notes.approval.action === "edit" ? "Edited and approved search plan" : "Approved search plan";
    const fields = make("dl", undefined, "request-list");
    addDefinition(fields, "Job titles", plan.titles.join(" / "), "request-row");
    addDefinition(fields, "Location", plan.location, "request-row");
    addDefinition(fields, "Work mode", prettyWorkMode(plan.work_mode), "request-row");
    if (plan.seniority) addDefinition(fields, "Seniority", plan.seniority, "request-row");
    addDefinition(fields, "Initial lookback", `${plan.days} days ending ${plan.as_of}`, "request-row");
    addDefinition(fields, "Posting target", countFormat.format(plan.target), "request-row");
    review.append(make("summary", summary, "sources-toggle"), fields);
    sections.push(review);
  }
  if (notes.assumptions.length) {
    const assumptions = make("ul", undefined, "notes-list");
    assumptions.append(...notes.assumptions.map((assumption) => make("li", assumption)));
    sections.push(assumptions);
  }
  if (notes.attempts.length) {
    const log = make("details");
    const summary = make("summary", `Search attempts (${notes.attempts.length})`, "sources-toggle");
    const attempts = make("ol", undefined, "notes-list");
    for (const attempt of notes.attempts) {
      const query = attempt.query;
      const titleText = query.titles.join(" / ");
      const issues = attempt.issues.map((issue) => `${issue.board}: ${issue.code}`).join(", ");
      const text = `${titleText} in ${query.location} over ${query.days} days. ${attempt.source} added ${countFormat.format(attempt.added)} new postings.`;
      const row = make("li", text);
      if (issues) row.append(make("span", `Source issues: ${issues}`, "source-meta"));
      attempts.append(row);
    }
    log.append(summary, attempts);
    sections.push(log);
  }
  byId("notes").replaceChildren(...sections);
}

/** @param {Brief} brief @param {string} id */
function renderBrief(brief, id) {
  byId("brief-title").textContent = brief.request.role;
  byId("brief-location").textContent = brief.request.location;
  byId("brief-summary").textContent = brief.summary;
  byId("outlook-grade").textContent = brief.outlook.evidence_status === "insufficient_evidence"
    ? "Insufficient posting evidence" : brief.outlook.level;
  byId("outlook-reason").textContent = brief.outlook.reason;
  byId("download-json").setAttribute("href", `${runPath(id)}/brief.json`);
  byId("download-markdown").setAttribute("href", `${runPath(id)}/brief.md`);
  renderFindings(brief);
  const recommendations = /** @type {HTMLDListElement} */ (byId("recommendations"));
  recommendations.replaceChildren();
  const advice = brief.recommendations;
  addDefinition(recommendations, "Job title", advice.job_title, "recommendation-row");
  addDefinition(recommendations, "Annual salary band", formatBand(advice.salary_band), "recommendation-row");
  addDefinition(recommendations, "Lead skills", advice.lead_skills.join(", ") || "Insufficient skills evidence", "recommendation-row");
  renderNotes(brief);
  renderSources(brief.evidence);
}

/** @param {Run} run @param {boolean} [focus] */
function renderRun(run, focus) {
  window.clearTimeout(pollTimer);
  currentRun = run;
  currentId = run.id;
  const url = new URL(location.href);
  if (url.searchParams.get("run") !== run.id) {
    url.searchParams.set("run", run.id);
    history.replaceState(null, "", url);
  }
  byId("new-investigation").hidden = false;
  renderRequest(run.brief?.request ?? run.request);
  if (run.status === "running") {
    byId("loading-description").textContent = "This page updates as the investigation progresses.";
    showState("loading-state", "working", "In progress", 1);
    pollTimer = window.setTimeout(() => void loadRun(run.id, true), 1000);
  } else if (run.status === "awaiting_input") {
    renderQuestions(run.questions);
    showState("clarification", "paused", "Needs input", 0);
    if (focus) byId("clarification-title").focus();
  } else if (run.status === "awaiting_plan" && run.plan) {
    renderPlan(run.plan);
    showState("plan-review", "paused", "Needs approval", 0);
    if (focus) byId("plan-title").focus();
  } else if (run.status === "completed" && run.brief) {
    renderBrief(run.brief, run.id);
    showState("brief", "complete", "Complete", 2);
    if (focus) byId("brief-title").focus();
  } else {
    showFailure(run.error?.message ?? "This run did not return a usable brief. Start a new investigation.", false, focus);
  }
}

/** @param {string} id @param {boolean} [focus] */
async function loadRun(id, focus) {
  if (currentRun?.status !== "running" || !byId("failure-state").hidden) {
    byId("loading-description").textContent = "Loading the saved investigation.";
    showState("loading-state", "working", "Loading", 0);
  }
  try {
    renderRun(await readRun(id), focus);
  } catch (error) {
    const message = error instanceof Error ? error.message : "Could not load this investigation.";
    byId("new-investigation").hidden = false;
    showFailure(message, !(error instanceof RequestError && error.status === 404), focus);
  }
}

/** @param {HTMLButtonElement} button @param {boolean} pending @param {string} label */
function setButtonPending(button, pending, label) {
  button.disabled = pending;
  const text = button.querySelector("span");
  if (text) text.textContent = label;
}

intakeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (startButton.disabled) return;
  const data = new FormData(intakeForm);
  if (!checkRequired(intakeForm, data, ["role", "location"])) return;
  /** @type {HiringRequest} */
  const request = { role: formValue(data, "role"), location: formValue(data, "location") };
  if (formValue(data, "seniority")) request.seniority = formValue(data, "seniority");
  if (formValue(data, "work_mode")) request.work_mode = formValue(data, "work_mode");
  if (formValue(data, "currency")) request.currency = formValue(data, "currency").toUpperCase();
  const body = JSON.stringify(request);
  if (createAttempt?.body !== body) createAttempt = { body, key: crypto.randomUUID() };
  setError("intake-error");
  setButtonPending(startButton, true, "Starting investigation");
  showState("loading-state", "working", "Checking scope", 0);
  try {
    const run = await fetchRun("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": createAttempt.key },
      body,
    });
    createAttempt = null;
    renderRun(run, true);
  } catch (error) {
    setError("intake-error", error instanceof Error ? error.message : "Could not start the investigation.");
    showState("empty-state", "ready", "Ready", 0);
  } finally {
    setButtonPending(startButton, false, "Start investigation");
  }
});
startButton.disabled = false;

clarificationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (resumeButton.disabled || currentRun?.status !== "awaiting_input") return;
  const run = currentRun;
  const data = new FormData(clarificationForm);
  if (!checkRequired(clarificationForm, data, run.questions.map((question) => question.key))) return;
  const answers = Object.fromEntries(run.questions.map(({ key }) => [key, formValue(data, key)]));
  setError("clarification-error");
  setButtonPending(resumeButton, true, "Continuing investigation");
  try {
    const next = await fetchRun(`${runPath(run.id)}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: run.version, answers }),
    });
    renderRun(next, true);
  } catch (error) {
    if (error instanceof RequestError && error.status === 409) {
      await loadRun(run.id, true);
    } else {
      setError("clarification-error", error instanceof Error ? error.message : "Could not continue the investigation.");
    }
  } finally {
    setButtonPending(resumeButton, false, "Continue investigation");
  }
});

planTitles.addEventListener("input", () => planTitles.setCustomValidity(""));
planForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (approveButton.disabled || currentRun?.status !== "awaiting_plan" || !currentRun.plan) return;
  const run = currentRun;
  const proposal = currentRun.plan;
  const data = new FormData(planForm);
  if (!checkRequired(planForm, data, ["location"])) return;
  const titles = planTitles.value.split("\n").map((title) => title.trim()).filter(Boolean);
  if (!titles.length || titles.length > 8 || titles.some((title) => title.length > 120)) {
    planTitles.setCustomValidity("Enter one to eight titles, with up to 120 characters per title.");
    planTitles.reportValidity();
    return;
  }
  const plan = {
    ...proposal,
    titles,
    location: formValue(data, "location"),
    work_mode: formValue(data, "work_mode"),
    seniority: formValue(data, "seniority"),
    days: Number(formValue(data, "days")),
    target: Number(formValue(data, "target")),
  };
  const edited = JSON.stringify(plan) !== JSON.stringify(proposal);
  setError("plan-error");
  setButtonPending(approveButton, true, "Approving search");
  try {
    const next = await fetchRun(`${runPath(run.id)}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(edited ? { version: run.version, plan } : { version: run.version }),
    });
    renderRun(next, true);
  } catch (error) {
    if (error instanceof RequestError && error.status === 409) {
      await loadRun(run.id, true);
    } else {
      setError("plan-error", error instanceof Error ? error.message : "Could not approve the search plan.");
    }
  } finally {
    setButtonPending(approveButton, false, "Approve and search");
  }
});

byId("reload-run").addEventListener("click", () => {
  if (currentId) void loadRun(currentId, true);
});

byId("all-sources").addEventListener("click", () => {
  if (currentRun?.brief) {
    renderSources(currentRun.brief.evidence, undefined, true);
    byId("source-count").focus();
  }
});

if (currentId) {
  byId("new-investigation").hidden = false;
  intakeForm.hidden = true;
  if (/^[a-f0-9]{32}$/.test(currentId)) {
    void loadRun(currentId);
  } else {
    showFailure("The investigation link is invalid. Start a new investigation.", false);
  }
} else {
  void loadCurrencyPreference();
}
