"use strict";

const $ = (selector) => document.querySelector(selector);
const statusText = {new: "New", draft: "Draft ready", clarify: "Needs reply", handoff: "Handoff"};
const categories = {access: "Account access", billing: "Billing", exports: "Reports & exports", workspace: "Workspace", other: "Other"};
const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => (
  {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[char]
));
const icon = (name) => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const state = {tickets: [], selected: null, mode: "offline", page: "inbox", pending: new Set(), reviewing: null, request: 0};
const statusFor = (ticket) => ticket.result?.route ?? "new";
const status = (route) => `<span class="status ${route}">${statusText[route]}</span>`;
const selectedTicket = () => state.tickets.find((ticket) => ticket.id === state.selected);
let toastTimer;

async function api(url, body) {
  const options = body ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  } : {};
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || "The request could not be completed.");
    error.status = response.status;
    throw error;
  }
  return result;
}

function toast(message) {
  clearTimeout(toastTimer);
  $("#toast").textContent = message;
  toastTimer = setTimeout(() => { $("#toast").textContent = ""; }, 4500);
}

function renderMetrics() {
  const count = (route) => state.tickets.filter((ticket) => statusFor(ticket) === route).length;
  const items = [
    ["inbox", "violet", "Total tickets", state.tickets.length],
    ["doc", "green", "Drafts ready", count("draft")],
    ["chat", "amber", "Awaiting reply", count("clarify")],
    ["user", "red", "Operator handoffs", count("handoff")],
  ];
  $("#metrics").innerHTML = items.map(([symbol, color, label, value]) => `
    <div class="metric"><span class="metric-icon ${color}">${icon(symbol)}</span>
      <div><span>${label}</span><strong>${value}</strong></div></div>`).join("");
  $("#nav-total").textContent = state.tickets.length;
  $("#mode-label").textContent = state.mode === "llm" ? "Local LLM" : "Offline engine";
}

function renderQueue() {
  const query = $("#search").value.trim().toLowerCase();
  const filter = $("#filter").value;
  const visible = state.tickets.filter((ticket) => (
    (filter === "all" || statusFor(ticket) === filter) &&
    [ticket.id, ticket.subject, ticket.customer].join(" ").toLowerCase().includes(query)
  ));
  $("#queue-total").textContent = visible.length;
  $("#ticket-list").innerHTML = visible.map((ticket) => `
    <button class="ticket ${ticket.id === state.selected ? "selected" : ""}" data-ticket="${escapeHTML(ticket.id)}"
      aria-pressed="${ticket.id === state.selected}">
      <span class="ticket-line"><span>${escapeHTML(ticket.id)} · ${escapeHTML(ticket.customer)}</span><time>${escapeHTML(ticket.time)}</time></span>
      <span class="ticket-title">${escapeHTML(ticket.subject)}</span>
      <span class="ticket-line">${status(statusFor(ticket))}</span>
    </button>`).join("") || '<p class="empty">No tickets match these filters.</p>';
}

function renderConversation(ticket) {
  const panel = $("#conversation");
  if (!ticket) {
    panel.innerHTML = '<div class="empty">Select a ticket to view its conversation.</div>';
    return;
  }
  const messages = ticket.history.map((entry, index) => {
    const fromDesk = entry.role === "desk";
    return `<div class="message ${fromDesk ? "desk" : "customer"}">
      <span class="avatar ${fromDesk ? "operator-avatar" : ""}">${fromDesk ? "OP" : escapeHTML(ticket.initials)}</span>
      <div><div class="message-title"><strong>${fromDesk ? "Support Operator" : escapeHTML(ticket.customer)}</strong>
        <span>${index === 0 ? escapeHTML(ticket.time) : fromDesk ? "Clarification" : "Demo reply"}</span></div>
        <p class="bubble">${escapeHTML(entry.text)}</p></div></div>`;
  }).join("");
  const canReply = ticket.result?.route === "clarify";
  panel.innerHTML = `
    <header class="thread-head"><div><span class="ticket-id">${escapeHTML(ticket.id)}</span>${status(statusFor(ticket))}</div>
      <h2>${escapeHTML(ticket.subject)}</h2><p>From ${escapeHTML(ticket.customer)} · Orbit Cloud help desk</p></header>
    <div class="thread">${messages}</div>
    ${canReply ? `<form class="reply" id="reply-form">
      <label for="reply-message">Simulate a customer reply</label>
      <textarea id="reply-message" maxlength="1500" rows="2" placeholder="Type the customer’s answer…" required></textarea>
      <button class="button secondary" type="submit">${icon("plus")} Add reply</button></form>` : ""}
    <footer class="thread-footer">${icon("check")} Messages stay in this workspace.</footer>`;
  if (canReply) {
    $("#reply-form").addEventListener("submit", (event) => {
      event.preventDefault();
      mutateTicket(ticket, "reply", {message: $("#reply-message").value});
    });
  }
  const thread = panel.querySelector(".thread");
  if (thread) thread.scrollTop = thread.scrollHeight;
}

function renderAssistant(ticket) {
  const busy = ticket && state.pending.has(ticket.id);
  const heading = `<header class="assistant-head"><span class="assistant-mark">${icon("spark")}</span>
    <div><h2>Triage assistant</h2><p>Review before responding</p></div></header>`;
  const result = ticket?.result;
  let body = `<div class="assistant-empty"><span class="assistant-mark">${icon("spark")}</span>
    <h3>${ticket ? "Ready to analyze" : "Select a ticket"}</h3>
    <p>${ticket ? "Run triage to find a source, ask a question, or prepare an operator handoff." : "The next step will appear here."}</p></div>`;
  if (result) {
    const sources = result.citations.map((source) => `
      <button class="source-button" data-source="${escapeHTML(source.id)}">
        <span>${escapeHTML(source.title)}<small>${escapeHTML(source.id)} · v${escapeHTML(source.version)}</small></span>${icon("arrow")}
      </button>`).join("");
    const copyButton = `<button class="copy" id="copy-result">${icon("copy")} Copy</button>`;
    const review = result.reviewed_reply;
    const editing = state.reviewing === ticket.id;
    const reviewForm = `<form id="review-form">
      <label for="review-message">Reply for review</label>
      <textarea id="review-message" rows="6" maxlength="3000" required>${escapeHTML(review ?? result.draft)}</textarea>
      <div class="actions"><button type="submit" class="button primary">Save review</button>
      <button type="button" class="button secondary" id="cancel-review">Cancel</button></div>
    </form>`;
    const cards = {
      draft: `<div class="result-card"><div class="row"><h3>${icon("doc")} ${review ? "Reviewed reply" : "Draft reply"}</h3>${editing ? "" : copyButton}</div>
        ${editing ? reviewForm : `<p class="draft-text">${escapeHTML(review ?? result.draft)}</p>
          <button id="open-review" class="button secondary" ${busy ? "disabled" : ""}>${review ? "Edit reply" : "Review draft"}</button>`}</div>`,
      clarify: `<div class="result-card"><div class="row"><h3>${icon("chat")} Clarifying question</h3>${copyButton}</div>
        <p class="draft-text">${escapeHTML(result.question)}</p></div>`,
      handoff: `<div class="result-card"><div class="row"><h3>${icon("user")} Operator handoff</h3>${copyButton}</div>
        <p>${escapeHTML(result.handoff_summary ?? "No customer message to summarize.")}</p></div>`,
    };
    body = `
      <div class="result-card"><div class="row"><h3>${icon("check")} Triage decision</h3>
      <span class="route-label">${escapeHTML(categories[result.category])}</span></div><p>${escapeHTML(result.reason)}</p></div>
      ${cards[result.route]}
      ${result.reviewed_reply ? `<details class="trace"><summary>Original draft</summary>
        <p class="original-draft">${escapeHTML(result.draft)}</p></details>` : ""}
      ${sources ? `<div class="result-card"><h3>${icon("book")} ${result.route === "handoff" ? "Articles considered" : result.reviewed_reply ? "Original draft source" : "Cited source"}</h3>${sources}</div>` : ""}
      <details class="trace"><summary>Decision details</summary>
      <p>Policy ${escapeHTML(result.policy)} · ${escapeHTML(result.model || (result.mode === "llm" ? "Local policy" : "Offline engine"))} ·
      ${Number(result.latency_ms).toFixed(2)} ms</p>
      ${result.candidates.length ? `<ul>${result.candidates.map((item) => `<li>${escapeHTML(item.id)} · ${escapeHTML(item.title)} (${escapeHTML(item.score)})</li>`).join("")}</ul>` : "<p>No matching candidate articles.</p>"}
      ${result.input_tokens ? `<p>${result.input_tokens} input and ${result.output_tokens} output tokens</p>` : ""}</details>`;
  }
  const panel = $("#assistant");
  panel.innerHTML = `${heading}<div class="assistant-body">${body}
    ${ticket && !result?.reviewed_reply && state.reviewing !== ticket.id ? `<button id="run" class="button ${result ? "secondary" : "primary"} run" ${busy ? "disabled" : ""}>
      ${icon("spark")} ${busy ? "Analyzing…" : result ? "Run again" : "Run triage"}</button>` : ""}</div>`;

  $("#run")?.addEventListener("click", () => mutateTicket(ticket, "run", {}));
  $("#open-review")?.addEventListener("click", () => {
    state.reviewing = ticket.id;
    renderAssistant(ticket);
    $("#review-message")?.focus();
  });
  $("#cancel-review")?.addEventListener("click", () => {
    state.reviewing = null;
    renderAssistant(ticket);
    $("#open-review")?.focus();
  });
  $("#review-form")?.addEventListener("submit", (event) => {
    event.preventDefault();
    mutateTicket(ticket, "review", {message: $("#review-message").value});
  });
  $("#copy-result")?.addEventListener("click", async () => {
    const sources = result.citations.map((ref) => `${ref.id} v${ref.version} — ${ref.title}\n${ref.quote}`).join("\n\n");
    const history = result.history.map((entry) => `${entry.role === "desk" ? "Operator" : ticket.customer}: ${entry.text}`).join("\n");
    const text = result.reviewed_reply ?? (result.draft ? `${result.draft}\n\nSource: ${sources}` : result.question ??
      `${ticket.id} · ${ticket.subject}\nCategory: ${categories[result.category]}\nReason: ${result.reason}\n\nHistory:\n${history}${sources ? `\n\nSources considered:\n${sources}` : ""}`);
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied for operator review.");
    } catch {
      toast("Clipboard is unavailable. Select and copy the card text.");
    }
  });
  panel.querySelectorAll("[data-source]").forEach((button) => {
    button.addEventListener("click", () => navigate("knowledge", button.dataset.source));
  });
}

function render() {
  renderMetrics();
  renderQueue();
  renderConversation(selectedTicket());
  renderAssistant(selectedTicket());
}

async function refresh() {
  const data = await api("/api/desk");
  state.mode = data.mode;
  state.tickets = data.tickets;
  if (!selectedTicket()) state.selected = state.tickets[0]?.id;
  render();
}

async function mutateTicket(ticket, action, values) {
  if (!ticket || state.pending.has(ticket.id)) return;
  state.pending.add(ticket.id);
  if (action === "reply") $("#reply-form button").disabled = true;
  if (action === "review") $("#review-form button[type=submit]").disabled = true;
  else renderAssistant(selectedTicket());
  try {
    const next = await api(`/api/tickets/${encodeURIComponent(ticket.id)}/${action}`, {revision: ticket.revision, ...values});
    state.tickets = state.tickets.map((item) => item.id === next.id ? next : item);
    if (action === "review") {
      if (state.reviewing === ticket.id) state.reviewing = null;
      toast("Reviewed reply saved.");
    } else {
      toast(action === "run" ? `Triage complete · ${statusText[next.result.route]}.` : "Demo reply added. Run triage again.");
    }
    renderMetrics();
    renderQueue();
    if (state.selected === ticket.id) renderConversation(next);
  } catch (error) {
    toast(error.message);
    if (error.status === 409) {
      try { await refresh(); } catch (refreshError) { toast(refreshError.message); }
    }
  } finally {
    state.pending.delete(ticket.id);
    renderAssistant(selectedTicket());
    if (action === "review" && state.selected === ticket.id && $("#review-message")) {
      $("#review-message").value = values.message;
    }
    const replyButton = $("#reply-form button");
    if (replyButton) replyButton.disabled = state.pending.has(state.selected);
  }
}

async function navigate(page, source = null) {
  const request = ++state.request;
  state.page = page;
  const pages = {inbox: "Inbox", knowledge: "Knowledge base", eval: "Evaluation"};
  Object.keys(pages).forEach((key) => { document.getElementById(key).hidden = key !== page; });
  document.querySelectorAll("[data-page]").forEach((button) => {
    const active = button.dataset.page === page;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  $("#breadcrumb").textContent = pages[page];
  try {
    if (page === "knowledge") {
      $("#back-inbox").hidden = !source;
      const articles = await api("/api/knowledge");
      if (request !== state.request) return;
      $("#article-list").innerHTML = articles.map((article) => `
        <article tabindex="-1" class="article ${source === article.id ? "highlight" : ""}" id="${escapeHTML(article.id)}">
          <p class="eyebrow">${escapeHTML(article.section)}</p><span class="mono">${escapeHTML(article.id)} · v${escapeHTML(article.version)}</span>
          <h2>${escapeHTML(article.title)}</h2><p>${escapeHTML(article.passage)}</p></article>`).join("");
      if (source) document.getElementById(source)?.focus();
    }
    if (page === "eval") {
      const url = $("#eval-engine").value === "llm" ? "/api/evaluation/llm" : "/api/evaluation";
      $("#report-link").href = url;
      const report = await api(url);
      if (request === state.request) renderEvaluation(report);
    }
  } catch (error) {
    toast(error.message);
  }
}

function renderEvaluation(report) {
  const target = $("#eval-report");
  if (!report) {
    target.innerHTML = '<p class="empty">No evaluation report is available. Run the evaluator to create one.</p>';
    return;
  }
  const labels = {
    category_macro_f1: "Category macro F1", route_accuracy: "Route accuracy",
    handoff_precision: "Handoff precision", handoff_recall: "Handoff recall",
    reference_pass_rate: "Expected source used", grounded_draft_rate: "Drafts grounded",
  };
  const pct = (value) => `${(value * 100).toFixed(1)}%`;
  const misses = [...new Map(report.cases.filter((item) =>
    item.expected_category !== item.actual_category || item.expected_route !== item.actual_route ||
    (item.expected_source && item.expected_source !== item.actual_source)
  ).map((item) => [item.id, item])).values()];
  target.innerHTML = `
    <div class="report-block"><h2>${report.pass ? "All quality gates passed" : "Some quality gates failed"}</h2>
      <p class="report-caption">${report.dataset_size} conversations · ${report.mode === "llm" ? "Local LLM" : "Offline engine"} ·
      p95 ${Number(report.latency.p95_ms).toFixed(2)} ms · $0.00 provider fees</p></div>
    <div class="eval-grid">${Object.entries(labels).map(([key, label]) => `
      <div class="eval-metric"><h3>${label}</h3><strong>${pct(report.metrics[key])}</strong><small>Gate ${pct(report.gates[key])}</small></div>`).join("")}</div>
    <div class="report-block"><h2>Review misses</h2>${misses.length ? `<ul>${misses.map((item) => `
      <li><strong>${escapeHTML(item.id)}</strong> · ${escapeHTML(item.input)}<br><span class="report-caption">
        Expected ${escapeHTML(item.expected_category)} / ${escapeHTML(item.expected_route)} ·
        got ${escapeHTML(item.actual_category)} / ${escapeHTML(item.actual_route)}
        ${item.expected_source !== item.actual_source && item.expected_source ? ` · source ${escapeHTML(item.actual_source ?? "missing")} (expected ${escapeHTML(item.expected_source)})` : ""}</span></li>`).join("")}</ul>` :
      '<p class="report-caption">No route, category or reference misses in this run.</p>'}</div>`;
}

document.querySelectorAll("[data-page]").forEach((button) => {
  button.setAttribute("aria-label", button.dataset.page === "eval" ? "Evaluation" :
    button.dataset.page === "knowledge" ? "Knowledge base" : "Inbox");
  button.addEventListener("click", () => navigate(button.dataset.page));
});
$("#eval-engine").addEventListener("change", () => navigate("eval"));
$("#back-inbox").addEventListener("click", () => navigate("inbox"));
$("#search").setAttribute("aria-label", "Search tickets");
$("#search").addEventListener("input", renderQueue);
$("#filter").addEventListener("change", renderQueue);
$("#ticket-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-ticket]");
  if (!button) return;
  state.selected = button.dataset.ticket;
  state.reviewing = null;
  render();
  document.querySelector(".ticket.selected")?.focus({preventScroll: true});
});
$("#new-ticket").addEventListener("click", () => {
  $("#create-form").reset();
  $("#create-error").textContent = "";
  $("#create-dialog").showModal();
});
$("#close-create").addEventListener("click", () => $("#create-dialog").close());
$("#create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    const next = await api("/api/tickets", Object.fromEntries(new FormData(event.currentTarget)));
    state.tickets.unshift(next);
    state.selected = next.id;
    $("#create-dialog").close();
    $("#filter").value = "all";
    $("#search").value = "";
    render();
    toast("Ticket created.");
  } catch (error) {
    $("#create-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
$("#reset").addEventListener("click", () => {
  if (state.pending.size) return toast("Wait for the current triage to finish.");
  $("#reset-dialog").showModal();
});
$("#cancel-reset").addEventListener("click", () => $("#reset-dialog").close());
$("#reset-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    const tickets = await api("/api/reset", {confirm: true});
    state.tickets = tickets;
    state.selected = tickets[0]?.id;
    $("#filter").value = "all";
    $("#search").value = "";
    $("#reset-dialog").close();
    render();
    toast("Demo queue restored.");
  } catch (error) {
    $("#reset-dialog").close();
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});
refresh().catch((error) => toast(error.message));
