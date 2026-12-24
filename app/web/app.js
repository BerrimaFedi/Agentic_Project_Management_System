// Plain JavaScript interface. All server text is inserted as text nodes, never as HTML.
const $ = (selector, root = document) => root.querySelector(selector);
const state = { project: null, thread: null, busy: false };

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

function notice(text = "") { $("#notice").textContent = text; $("#notice").hidden = !text; }

async function api(path, { method = "GET", body, form } = {}) {
  const response = await fetch(`/api${path}`, {
    method, body: form ?? (body ? JSON.stringify(body) : undefined),
    headers: body ? { "Content-Type": "application/json" } : {},
  });
  if (response.ok) return response;
  if (response.status === 401 && path !== "/login") showLogin();
  const detail = (await response.json().catch(() => ({}))).detail;
  throw new Error(typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : "The request failed.");
}
const getJson = async (path) => (await api(path)).json();
const guard = (action) => async (event) => { event?.preventDefault?.(); notice(); try { await action(event); } catch (error) { notice(error.message); } };

// Minimal Markdown: paragraphs, bullet lists, **bold**, `code` and https links.
function inline(text) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https:\/\/[^)\s]+\))/g);
  return parts.map((part) => {
    if (/^\*\*.+\*\*$/.test(part)) return el("strong", {}, part.slice(2, -2));
    if (/^`.+`$/.test(part)) return el("code", {}, part.slice(1, -1));
    const link = part.match(/^\[([^\]]+)\]\((https:\/\/[^)\s]+)\)$/);
    return link ? el("a", { href: link[2], target: "_blank", rel: "noopener" }, link[1]) : part;
  });
}
function markdown(text) {
  const nodes = [];
  let list = null;
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    if (bullet) { if (!list) nodes.push((list = el("ul"))); list.append(el("li", {}, ...inline(bullet[1]))); continue; }
    list = null;
    if (line.trim()) nodes.push(el("p", {}, ...inline(line.replace(/^#+\s*/, ""))));
  }
  return nodes;
}

// --- Login ---
function showLogin() { $("#login").hidden = false; $("#app").hidden = true; }
$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  try {
    await api(`/${event.submitter?.value ?? "login"}`, { method: "POST", body: Object.fromEntries(form) });
    event.target.reset(); $(".error", event.target).textContent = ""; await start();
  } catch (error) { $(".error", event.target).textContent = error.message; }
});
$("#logout").addEventListener("click", guard(async () => { await api("/logout", { method: "POST" }); location.reload(); }));

// --- Projects, documents, conversations ---
async function start() {
  const me = await getJson("/me");
  $("#login").hidden = true; $("#app").hidden = false; $("#username").textContent = me.username;
  await loadProjects();
}
async function loadProjects(selected) {
  const projects = await getJson("/projects");
  $("#project-select").replaceChildren(...projects.map((p) => el("option", { value: p.id }, p.name)));
  const id = selected ?? projects[0]?.id;
  if (id) { $("#project-select").value = id; await openProject(id); }
  else { $("#messages").replaceChildren(el("p", { className: "muted" }, "Create a project, then upload its specification.")); lock(); }
}
async function openProject(id) {
  state.project = id; state.thread = null;
  await loadDocuments();
  const threads = await getJson(`/threads?project_id=${id}`);
  if (threads.length) await openThread(threads[0].id); else await newThread();
  showTab("chat");
}
async function loadDocuments() {
  const documents = await getJson(`/projects/${state.project}/documents`);
  $("#documents").replaceChildren(...documents.map((d) => el("li", {}, d.filename, el("div", { className: "muted" }, `${d.chunks} chunks`),
    d.warnings.length > 0 && el("details", { className: "warn" }, el("summary", {}, `${d.warnings.length} suspicious instruction(s), treated as text`),
      ...d.warnings.map((w) => el("p", {}, `${w.section}: ${w.text}`))))));
  if (!documents.length) $("#documents").append(el("li", { className: "muted" }, "No file yet"));
}
async function loadThreads() {
  const threads = await getJson(`/threads?project_id=${state.project}`);
  $("#threads").replaceChildren(...threads.map((t) => el("li", {}, el("button", { onclick: guard(() => openThread(t.id)), "aria-current": String(t.id === state.thread) }, t.title))));
}
async function newThread() { const thread = await (await api("/threads", { method: "POST", body: { project_id: state.project } })).json(); await openThread(thread.id); }
async function openThread(id) {
  state.thread = id;
  const thread = await getJson(`/threads/${id}`);
  if (state.thread !== id) return;
  $("#messages").replaceChildren(...thread.messages.map(messageNode));
  if (!thread.messages.length) $("#messages").append(el("p", { className: "muted" }, "Upload a specification, then start the analysis."));
  applyState(thread); await loadThreads(); scroll();
  if (thread.running) { progress("Working"); setTimeout(() => state.thread === id && !state.busy && openThread(id).catch(() => {}), 4000); }
}
$("#project-select").addEventListener("change", guard((e) => openProject(e.target.value)));
$("#project-form").addEventListener("submit", guard(async (e) => {
  const project = await (await api("/projects", { method: "POST", body: { name: e.target.name.value } })).json();
  e.target.reset(); await loadProjects(project.id);
}));
$("#new-thread").addEventListener("click", guard(async () => { if (!state.project) throw new Error("Create a project first."); await newThread(); showTab("chat"); }));
$("#upload").addEventListener("change", guard(async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  if (!state.project) throw new Error("Create a project first.");
  const form = new FormData(); form.append("file", file); progress(`Reading ${file.name}`);
  try { await api(`/projects/${state.project}/documents`, { method: "POST", form }); } finally { progress(); e.target.value = ""; }
  await loadDocuments();
}));

// --- Chat ---
function scroll() { const box = $("#messages"); box.scrollTop = box.scrollHeight; }
function progress(text = "") { $("#progress").textContent = text; $("#progress").hidden = !text; }
function lock() { for (const b of document.querySelectorAll("#actions button, #message-form button, #pending button")) b.disabled = state.busy || !state.thread; }
function feedback(target, targetId) {
  const status = el("span", { className: "muted" });
  const send = (value) => guard(async () => {
    const comment = prompt(value === "up" ? "What was good? (optional)" : "What should be better? (optional)");
    if (comment === null) return;
    await api(`/projects/${state.project}/feedback`, { method: "POST", body: { target, target_id: targetId, value, comment } });
    status.textContent = "Thank you";
  });
  return el("div", {}, el("button", { className: "quiet", onclick: send("up"), "aria-label": "Good" }, "👍"),
    el("button", { className: "quiet", onclick: send("down"), "aria-label": "Not good" }, "👎"), status);
}
function messageNode(message) {
  return message.role === "user" ? el("div", { className: "message user" }, el("p", {}, message.text))
    : el("div", { className: "message" }, ...markdown(message.text), feedback("message", message.id));
}
function applyState(data) {
  state.busy = data.running; progress(data.running ? "Working" : "");
  $("[data-action=continue]").hidden = !data.interrupted;
  const box = $("#pending"); box.replaceChildren();
  if (data.pending?.type === "clarification") {
    box.append(el("div", { className: "row spread" }, `${data.pending.questions.length} question(s) are waiting for your answer. Reply in the chat.`,
      el("button", { onclick: guard(() => send("/messages", { text: "skip" }, "skip")) }, "Skip the questions")));
  } else if (data.pending?.type === "approval") {
    const { tickets, repository } = data.pending;
    box.append(el("strong", {}, `Preview: ${tickets.length} ticket(s) for ${repository || "no repository configured"}`),
      ...tickets.map((t) => el("details", {}, el("summary", {}, `${t.key} ${t.title}`), el("p", { className: "muted" }, `Labels: ${t.labels.join(", ")}${t.parent_key ? ` · Parent: ${t.parent_key}` : ""}`), el("pre", {}, t.body))),
      el("div", { className: "row" }, el("button", { className: "primary", onclick: guard(() => send("/approval", { approved: true })) }, "Approve and publish"),
        el("button", { onclick: guard(() => send("/approval", { approved: false })) }, "Cancel")));
  }
  lock();
}
async function send(path, body, userText) {
  const thread = state.thread;
  const response = await api(`/threads/${thread}${path}`, { method: "POST", body });
  if (userText) $("#messages").append(messageNode({ role: "user", text: userText }));
  state.busy = true; $("#pending").replaceChildren(); progress("Working"); lock(); scroll();
  let live = null;
  const show = (event) => {
    if (state.thread !== thread) return;
    if (event.type === "progress") { progress(event.text); live?.remove(); live = null; }
    if (event.type === "token") { if (!live) $("#messages").append((live = el("div", { className: "message" }, el("p")))); live.firstChild.textContent += event.text; }
    if (event.type === "message") { live?.remove(); live = null; $("#messages").append(messageNode({ role: "agent", id: event.id, text: event.text })); }
    if (event.type === "error") { live?.remove(); live = null; notice(event.text); }
    if (event.type === "state") applyState(event);
    scroll();
  };
  try {
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
      buffer += part.value;
      const events = buffer.split("\n\n"); buffer = events.pop();
      for (const e of events) if (e.startsWith("data: ")) show(JSON.parse(e.slice(6)));
    }
  } catch { if (state.thread === thread) { state.busy = false; await openThread(thread); } }
  await loadThreads();
}
$("#message-form").addEventListener("submit", guard(async (e) => { const text = e.target.text.value.trim(); if (!text || state.busy) return; await sendAndClear(e.target, text); }));
async function sendAndClear(form, text) { form.reset(); try { await send("/messages", { text }, text); } catch (error) { form.text.value = text; throw error; } }
$("#message-form textarea").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.target.form.requestSubmit(); } });
for (const button of document.querySelectorAll("#actions button")) button.addEventListener("click", guard(async () => {
  const action = button.dataset.action;
  if (action === "generate" && (await getJson(`/projects/${state.project}/backlog`)).length && !confirm("Replace the current backlog, including your edits?")) return;
  await send("/actions", { action });
}));

// --- Tabs ---
function showTab(name) {
  for (const tab of document.querySelectorAll(".tab")) tab.hidden = tab.id !== name;
  for (const button of document.querySelectorAll("nav button")) button.setAttribute("aria-selected", String(button.dataset.tab === name));
  if (state.project && name === "requirements") guard(loadRequirements)();
  if (state.project && name === "backlog") guard(loadBacklog)();
}
for (const button of document.querySelectorAll("nav button")) button.addEventListener("click", () => showTab(button.dataset.tab));

const KINDS = { functional: "Functional", non_functional: "Non-functional", constraint: "Constraint", out_of_scope: "Out of scope" };
async function loadRequirements() {
  const { analysis, clarifications } = await getJson(`/projects/${state.project}/analysis`);
  const box = $("#requirements");
  if (!analysis) { box.replaceChildren(el("p", { className: "muted" }, "No analysis yet. Start it from the Chat tab.")); return; }
  const table = (head, rows) => el("div", { className: "wide" }, el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h) => el("th", {}, h)))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c) => el("td", {}, c)))))));
  const bullets = (items) => el("ul", {}, ...items.map((i) => el("li", {}, i)));
  box.replaceChildren(el("p", {}, analysis.summary), feedback("analysis", "latest"), el("h3", {}, "Goals"), bullets(analysis.goals),
    el("h3", {}, "Personas"), bullets(analysis.personas.map((p) => `${p.name}: ${p.description}`)),
    el("h3", {}, "Requirements"), table(["ID", "Type", "Requirement", "Section"], analysis.requirements.map((r) => [r.id, KINDS[r.kind], el("div", {}, el("strong", {}, r.title), el("div", {}, r.description)), r.section])),
    el("h3", {}, "Questions"), table(["ID", "Type", "Question", "Answer"], clarifications.map((q) => [q.key, q.kind, el("div", {}, q.question, el("div", { className: "muted" }, q.problem)), q.answer ?? "Open"])),
    el("h3", {}, `Critic's checklist (${analysis.iterations} review(s))`), bullets(analysis.checklist.map((c) => `${c.item}: ${c.passed ? "passed" : "not passed"}. ${c.comment}`)),
    el("h3", {}, "Guidelines used"), bullets(analysis.guidelines));
}

async function loadBacklog() {
  const items = await getJson(`/projects/${state.project}/backlog`);
  const box = $("#backlog"), open = new Set([...box.querySelectorAll("details.item[open]")].map((d) => d.dataset.key));
  if (!items.length) { box.replaceChildren(el("p", { className: "muted" }, "No backlog yet. Generate it from the Chat tab.")); return; }
  const node = (item) => itemNode(item, items.filter((i) => i.parent_key === item.key).map(node), open);
  const top = (type) => items.filter((i) => i.type === type).map(node);
  const sections = [["Epics", top("epic")], ["Enablers", top("enabler")], ["Spikes", top("spike")]].filter(([, nodes]) => nodes.length);
  box.replaceChildren(el("div", { className: "row" }, el("button", { onclick: guard(async () => { await api(`/projects/${state.project}/backlog/approve`, { method: "POST" }); await loadBacklog(); }) }, "Approve all drafts"),
    el("span", { className: "muted" }, "Approving here sends nothing to GitHub.")), ...sections.flatMap(([title, nodes]) => [el("h3", {}, title), ...nodes]));
}
function itemNode(item, children, open) {
  const d = item.data;
  const change = (status) => guard(async () => { await api(`/items/${item.id}`, { method: "PATCH", body: { status } }); await loadBacklog(); });
  const details = el("details", { className: `item ${item.status}-item`, open: open.has(item.key) },
    el("summary", {}, el("span", { className: "key" }, item.key), d.title, el("span", { className: `state ${item.status}` }, item.status)),
    el("div", { className: "body" }, d.sentence && el("p", {}, d.sentence), d.description && el("p", {}, d.description),
      d.acceptance_criteria.length > 0 && el("ul", {}, ...d.acceptance_criteria.map((c) => el("li", {}, el("strong", {}, "Given "), c.given, el("strong", {}, " When "), c.when, el("strong", {}, " Then "), c.then, c.negative && el("span", { className: "muted" }, " (negative case)")))),
      item.type !== "subtask" && el("p", { className: "muted" }, `${d.requirement_ids.join(", ")} · ${d.sections.join("; ")}${d.guidelines.length ? ` · Guidelines: ${d.guidelines.join("; ")}` : ""}`),
      item.ticket_url && el("p", {}, el("a", { href: item.ticket_url, target: "_blank", rel: "noopener" }, `Ticket #${item.ticket_number}`)),
      el("div", { className: "row" }, el("button", { onclick: change("approved") }, "Approve"), el("button", { onclick: change("rejected") }, "Reject"), el("button", { onclick: () => editItem(item) }, "Edit"), item.type !== "subtask" && feedback("item", item.key)),
      ...children));
  details.dataset.key = item.key;
  return details;
}
function editItem(item) {
  const d = structuredClone(item.data), dialog = $("#dialog");
  const field = (label, key, target = d, rows = 1) => el("label", {}, label, rows > 1 ? el("textarea", { rows, value: target[key], oninput: (e) => (target[key] = e.target.value) }) : el("input", { value: target[key], oninput: (e) => (target[key] = e.target.value) }));
  const draw = () => {
    const story = item.type === "story", error = el("p", { className: "error" });
    dialog.replaceChildren(el("form", { onsubmit: async (e) => {
      e.preventDefault();
      try { await api(`/items/${item.id}`, { method: "PATCH", body: { data: d } }); dialog.close(); await loadBacklog(); } catch (problem) { error.textContent = problem.message; }
    } }, el("h1", {}, `Edit ${item.key}`), field("Title", "title"),
      ...(story ? [field("As a", "persona"), field("I want", "goal"), field("So that", "benefit")] : [field("Description", "description", d, 3)]),
      ...(story ? d.acceptance_criteria.map((c, i) => el("fieldset", {}, field("Given", "given", c), field("When", "when", c), field("Then", "then", c),
        el("label", { className: "row" }, el("input", { type: "checkbox", checked: c.negative, onchange: (e) => (c.negative = e.target.checked) }), "Negative case"),
        el("button", { type: "button", onclick: () => { d.acceptance_criteria.splice(i, 1); draw(); } }, "Remove criterion"))) : []),
      story && el("button", { type: "button", onclick: () => { d.acceptance_criteria.push({ given: "", when: "", then: "", negative: false }); draw(); } }, "Add criterion"),
      error, el("div", { className: "row" }, el("button", { className: "primary" }, "Save"), el("button", { type: "button", onclick: () => dialog.close() }, "Cancel"))));
  };
  draw(); dialog.showModal();
}

showTab("chat");
start().catch(showLogin);
