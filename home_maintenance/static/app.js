"use strict";
// Phone-first UI on the shared design system (static/ds: DS.h, DS.api, DS.sheet, DS.toast, DS.tabbar).
// All requests use relative URLs (Home Assistant ingress serves this under a per-install prefix).
// User text is only ever put into the page as text (DS.h), never as HTML.

const { h, icon } = DS;
const view = document.getElementById("view");
let S = null;                       // /api/state
let tab = (() => { try { return localStorage.getItem("hm-tab") || "tasks"; } catch { return "tasks"; } })();
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// opt.json: a JSON body (POST unless opt.method says otherwise); opt.body: a file or other raw body
const api = (path, opt = {}) => DS.api("api/" + path, {
  method: opt.method || (opt.json !== undefined || opt.body ? "POST" : "GET"),
  body: opt.json !== undefined ? opt.json : opt.body,
  headers: opt.headers,
});
const toast = msg => DS.toast(msg);
const fail = e => DS.toast(e.message || String(e), { kind: "bad" });

async function load() {
  try { S = await api("state"); } catch (e) { fail(e); return; }
  render();
}

// ---------- helpers ----------
const fmtDate = iso => { const [y, m, d] = iso.split("-").map(Number); return `${MONTHS[m - 1]} ${d}, ${y}`; };
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const money = v => (v == null ? "" : "$" + Number(v).toFixed(2));
const TONE = { ok: "ds-chip--ok", soon: "ds-chip--warn", bad: "ds-chip--bad" };
const badge = (text, kind) => h("span", { class: ["ds-chip", TONE[kind]] }, text);
const btn = (label, onclick, kind = "") => h("button", { type: "button", class: "ds-btn ds-btn--small " + kind, onclick }, label);

function dueText(t) {
  const d = t.days_until;
  if (d < 0) return `${plural(-d, "day")} overdue`;
  if (d === 0) return "Due today";
  return `Due in ${plural(d, "day")} · ${fmtDate(t.next_due)}`;
}
const every = t => `Every ${t.interval_value === 1 ? t.interval_unit.replace(/s$/, "") : t.interval_value + " " + t.interval_unit}`;
const seasonText = t => t.active_months ? "Only " + t.active_months.split(",").map(m => MONTHS[m - 1]).join(", ") : "";

// ---------- sheets ----------
// fields: [{name, label, type, options:[[value,label]], hint, required, step, half, nullable}]
function formSheet(title, fields, initial, submitLabel, onSubmit) {
  const inputs = {};
  const form = h("form", { id: "hm-form", novalidate: true });
  const err = h("p", { class: "ds-field__error", role: "alert" });
  let pair = [];
  const flush = () => { if (pair.length) { form.append(h("div", { class: "ds-field-row" }, pair)); pair = []; } };
  for (const f of fields) {
    let el;
    if (f.type === "select") el = h("select", { class: "ds-select" }, f.options.map(([v, l]) => h("option", { value: String(v) }, l)));
    else if (f.type === "textarea") el = h("textarea", { class: "ds-textarea", placeholder: f.hint || "" });
    else el = h("input", { class: "ds-input", type: f.type || "text", step: f.step, inputmode: f.inputmode, placeholder: f.hint || "", min: f.min });
    if (f.required) el.required = true;
    el.value = initial && initial[f.name] != null ? initial[f.name] : (f.default ?? "");
    inputs[f.name] = el;
    const lab = h("label", { class: "ds-field" }, h("span", { class: "ds-field__label" }, f.label), el);
    if (f.half) pair.push(lab); else { flush(); form.append(lab); }
    if (pair.length === 2) flush();
  }
  flush();
  form.append(err);
  const save = h("button", { class: "ds-btn ds-btn--primary", type: "submit", form: "hm-form" }, submitLabel);
  const s = DS.sheet({ title, body: form, foot: h("div", { class: "ds-actions ds-actions--end" },
    h("button", { class: "ds-btn", type: "button", onclick: () => s.close() }, "Cancel"), save) });
  const first = form.querySelector("input, textarea, select");
  if (first && !initial) first.focus();
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    const missing = fields.find(f => f.required && !inputs[f.name].value.trim());
    if (missing) { err.textContent = `${missing.label} is needed.`; inputs[missing.name].setAttribute("aria-invalid", "true"); inputs[missing.name].focus(); return; }
    const out = {};
    for (const f of fields) {
      let v = inputs[f.name].value.trim();
      if (f.type === "number") v = v === "" ? undefined : Number(v);
      else if (v === "" && f.nullable) v = undefined;
      out[f.name] = v;
    }
    save.setAttribute("aria-busy", "true");
    try { await onSubmit(out); s.close(); await load(); } catch (e) { err.textContent = e.message; } finally { save.removeAttribute("aria-busy"); }
  });
  return s;
}

async function confirmThen(text, label, onYes) {
  if (!(await DS.confirm({ title: "Are you sure?", text, ok: label, danger: true }))) return;
  try { await onYes(); await load(); } catch (e) { fail(e); }
}

// ---------- tasks ----------
const taskFields = () => [
  { name: "name", label: "Task", required: true, hint: "HVAC filter" },
  { name: "interval_value", label: "Every", type: "number", required: true, default: 3, min: 1, half: true, inputmode: "numeric" },
  { name: "interval_unit", label: "Unit", type: "select", options: [["months", "months"], ["days", "days"]], half: true },
  { name: "last_done", label: "Last done (blank = starts today)", type: "date", nullable: true },
  { name: "active_months", label: "Only in these months (optional)", hint: "10,11 for October and November", nullable: true },
  { name: "appliance_id", label: "Appliance (optional)", type: "select", nullable: true,
    options: [["", "None"], ...S.appliances.map(a => [a.id, a.name])] },
  { name: "notes", label: "Notes", type: "textarea" },
];

function cleanTask(v) {
  const out = { ...v };
  out.appliance_id = v.appliance_id ? Number(v.appliance_id) : undefined;
  return out;
}

function addTask() {
  formSheet("New task", taskFields(), null, "Add", v => api("tasks", { json: cleanTask(v) }));
}

function editTask(t) {
  formSheet("Edit task", taskFields(), { ...t, appliance_id: t.appliance_id ?? "" }, "Save", v => {
    const body = cleanTask(v);
    // a cleared optional field has to be sent as "" to clear it
    body.active_months = v.active_months || "";
    body.appliance_id = t.appliance_id && !v.appliance_id ? 0 : body.appliance_id;
    return api("tasks/" + t.id, { method: "PATCH", json: body });
  });
}

function doneTask(t) {
  formSheet("Done: " + t.name, [
    { name: "on", label: "Date", type: "date", default: new Date().toLocaleDateString("en-CA") },
    { name: "note", label: "Note", type: "textarea" },
    { name: "parts", label: "Parts used (for reordering)", hint: "MERV 11, 20x25x1" },
    { name: "cost", label: "Cost ($)", type: "number", step: "0.01", inputmode: "decimal" },
  ], null, "Mark done", v => api(`tasks/${t.id}/done`, { json: v }));
}

async function showHistory(t) {
  let rows;
  try { rows = await api(`tasks/${t.id}/history`); } catch (e) { return fail(e); }
  const body = rows.length ? h("div", {}, rows.map(r => h("div", { class: "ds-card history" },
    h("div", { class: "card-top" }, h("span", { class: "card-title" }, fmtDate(r.done_on)), h("span", { class: "ds-muted ds-num" }, money(r.cost))),
    r.parts && h("div", { class: "ds-muted ds-small" }, "Parts: " + r.parts),
    r.note && h("div", {}, r.note)))) : h("p", { class: "ds-muted" }, "Nothing logged yet.");
  const s = DS.sheet({ title: "History: " + t.name, body,
    foot: h("div", { class: "ds-actions ds-actions--end" }, h("button", { class: "ds-btn", type: "button", onclick: () => s.close() }, "Close")) });
}

function taskCard(t) {
  const sleeping = !t.in_season && t.days_until > 0;
  const snoozed = t.snoozed_until && t.snoozed_until > new Date().toLocaleDateString("en-CA");
  const app = t.appliance_id && S.appliances.find(a => a.id === t.appliance_id);
  return h("article", { class: ["ds-card", t.status, sleeping && "sleeping"] },
    h("div", { class: "card-top" }, h("span", { class: "card-title" }, t.name),
      badge(t.status === "overdue" ? "Overdue" : t.status === "soon" ? "Due soon" : "OK",
        t.status === "overdue" ? "bad" : t.status === "soon" ? "soon" : "ok")),
    h("div", { class: "ds-muted ds-small" }, dueText(t)),
    h("div", { class: "ds-chips" }, badge(every(t)), t.active_months && badge(seasonText(t)), sleeping && badge("Sleeping until season"),
      snoozed && badge("Snoozed to " + fmtDate(t.snoozed_until)), app && badge(app.name)),
    t.last_done && h("div", { class: "ds-muted ds-small" }, "Last done " + fmtDate(t.last_done)),
    t.notes && h("div", { class: "ds-muted ds-small" }, t.notes),
    h("div", { class: "ds-actions" },
      btn("Done", () => doneTask(t), "ds-btn--primary"),
      btn("Snooze 3 days", () => api(`tasks/${t.id}/snooze`, { json: { days: 3 } }).then(() => { toast("Snoozed 3 days"); load(); }).catch(fail)),
      btn("History", () => showHistory(t)),
      btn("Edit", () => editTask(t)),
      btn("Delete", () => confirmThen(`Delete "${t.name}" and its history?`, "Delete", () => api("tasks/" + t.id, { method: "DELETE" })), "ds-btn--danger")));
}

function tasksView() {
  const due = S.tasks.filter(t => t.due).length;
  return [
    h("div", { class: "bar" }, h("span", { class: "ds-muted" }, due ? plural(due, "task") + " due now" : "Nothing due right now"),
      h("button", { class: "ds-btn ds-btn--primary", type: "button", onclick: addTask }, icon("plus"), "Task")),
    S.tasks.length ? h("div", { class: "ds-stack" }, S.tasks.map(taskCard)) : empty("No tasks yet.", "Add the jobs you do around the house and how often."),
  ];
}

function empty(title, text) {
  return h("div", { class: "ds-empty" }, h("div", { class: "ds-empty__title" }, title), text && h("p", { class: "ds-empty__text" }, text));
}

// ---------- files (receipts, photos) ----------
// Phone photos are 3-8 MB; shrink them in the browser before they go to the bucket.
function shrink(file) {
  if (!/^image\/(jpeg|png|webp)$/.test(file.type) || file.size < 1_500_000) return Promise.resolve(file);
  return new Promise(resolve => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, 1800 / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      c.toBlob(b => { URL.revokeObjectURL(url); resolve(b ? new File([b], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file); }, "image/jpeg", 0.85);
    };
    img.onerror = () => { URL.revokeObjectURL(url); resolve(file); };
    img.src = url;
  });
}

async function upload(kind, id, file) {
  if (!file) return;
  toast("Uploading...");
  try {
    const f = await shrink(file);
    await api(`${kind}/${id}/files?filename=${encodeURIComponent(f.name || "photo.jpg")}`,
      { method: "POST", headers: { "content-type": f.type || "application/octet-stream" }, body: f });
    toast("Saved");
    await load();
  } catch (e) { fail(e); }
}

function filePicker(kind, id) {
  const ready = S.storage_ready;
  const pick = (label, capture) => {
    const input = h("input", { type: "file", accept: "image/*,application/pdf", capture, hidden: true,
      onchange: () => upload(kind, id, input.files[0]) });
    return [input, h("button", { type: "button", class: "ds-btn ds-btn--small", disabled: !ready, onclick: () => input.click() }, label)];
  };
  return h("div", { class: "ds-actions" }, pick("Add file", null), pick("Take photo", "environment"),
    !ready && h("span", { class: "ds-muted ds-small" }, "Set the s3_* options to store files."));
}

function fileList(files) {
  if (!files || !files.length) return null;
  return h("div", { class: "files" }, files.map(f => h("span", {},
    h("a", { href: "api/files/" + f.id, target: "_blank", rel: "noopener" }, f.filename),
    h("button", { type: "button", class: "ds-btn ds-btn--icon ds-btn--small", title: "Remove", "aria-label": "Remove " + f.filename,
      onclick: () => confirmThen(`Remove ${f.filename}?`, "Remove", () => api("files/" + f.id, { method: "DELETE" })) }, icon("close")))));
}

// ---------- appliances ----------
const applianceFields = () => [
  { name: "name", label: "Appliance", required: true, hint: "Water heater" },
  { name: "brand", label: "Brand", half: true }, { name: "model", label: "Model", half: true },
  { name: "serial", label: "Serial number" },
  { name: "purchase_date", label: "Purchased", type: "date", half: true, nullable: true },
  { name: "warranty_end", label: "Warranty ends", type: "date", half: true, nullable: true },
  { name: "store", label: "Store", half: true }, { name: "price", label: "Price ($)", type: "number", step: "0.01", half: true, inputmode: "decimal" },
  { name: "lifespan_years", label: "Expected lifespan (years)", type: "number", step: "0.5", inputmode: "decimal" },
  { name: "notes", label: "Notes", type: "textarea" },
];

function editAppliance(a) {
  formSheet(a ? "Edit appliance" : "New appliance", applianceFields(), a, a ? "Save" : "Add",
    v => a ? api("appliances/" + a.id, { method: "PATCH", json: v }) : api("appliances", { json: v }));
}

function applianceCard(a) {
  const warranty = { none: null, active: ["Warranty ends " + fmtDate(a.warranty_end), "ok"],
    expiring: [`Warranty ends in ${plural(a.warranty_days_left, "day")}`, "soon"], expired: ["Warranty expired " + fmtDate(a.warranty_end), "bad"] }[a.warranty_status];
  const life = { unknown: null, ok: [`${a.age_years} of ${a.lifespan_years} years`, "ok"],
    aging: [`Aging: ${a.age_years} of ${a.lifespan_years} years`, "soon"], past: [`Past its ${a.lifespan_years} year lifespan`, "bad"] }[a.lifespan_status];
  const tasks = S.tasks.filter(t => t.appliance_id === a.id);
  return h("article", { class: "ds-card" },
    h("div", { class: "card-top" }, h("span", { class: "card-title" }, a.name), h("span", { class: "ds-muted ds-num" }, money(a.price))),
    h("div", { class: "ds-muted ds-small" }, [a.brand, a.model].filter(Boolean).join(" ") + (a.serial ? " · S/N " + a.serial : "")),
    h("div", { class: "ds-chips" }, warranty && badge(...warranty), life && badge(...life), a.purchase_date && badge("Bought " + fmtDate(a.purchase_date) + (a.store ? " at " + a.store : "")),
      tasks.map(t => badge(t.name + ": " + (t.status === "overdue" ? "overdue" : fmtDate(t.next_due)), t.status === "overdue" ? "bad" : ""))),
    a.notes && h("div", { class: "ds-muted ds-small" }, a.notes),
    fileList(a.files),
    filePicker("appliances", a.id),
    h("div", { class: "ds-actions" }, btn("Edit", () => editAppliance(a)),
      btn("Delete", () => confirmThen(`Delete "${a.name}" and its receipts? Linked tasks are kept.`, "Delete", () => api("appliances/" + a.id, { method: "DELETE" })), "ds-btn--danger")));
}

function appliancesView() {
  const soon = S.appliances.filter(a => a.warranty_status === "expiring").length;
  return [
    h("div", { class: "bar" }, h("span", { class: "ds-muted" }, soon ? plural(soon, "warranty") + " ending soon" : plural(S.appliances.length, "appliance")),
      h("button", { class: "ds-btn ds-btn--primary", type: "button", onclick: () => editAppliance(null) }, icon("plus"), "Appliance")),
    S.appliances.length ? h("div", { class: "ds-stack" }, S.appliances.map(applianceCard))
      : empty("No appliances yet", "Add one to track its warranty and receipt."),
  ];
}

// ---------- shutoffs ----------
const KIND_ICON = { water: "💧", gas: "🔥", electric: "⚡", other: "🔧" };
const shutoffFields = () => [
  { name: "kind", label: "Kind", type: "select", options: [["water", "Water"], ["gas", "Gas"], ["electric", "Electric"], ["other", "Other"]] },
  { name: "name", label: "Name", required: true, hint: "Main water shutoff" },
  { name: "location", label: "Where is it?", type: "textarea", hint: "Basement, behind the furnace, red handle" },
  { name: "notes", label: "Notes", type: "textarea" },
];

function editShutoff(s) {
  formSheet(s ? "Edit shutoff" : "New shutoff", shutoffFields(), s, s ? "Save" : "Add",
    v => s ? api("shutoffs/" + s.id, { method: "PATCH", json: v }) : api("shutoffs", { json: v }));
}

function shutoffsView() {
  return [
    h("div", { class: "bar" }, h("span", { class: "ds-muted" }, "Where to turn things off in an emergency"),
      h("button", { class: "ds-btn ds-btn--primary", type: "button", onclick: () => editShutoff(null) }, icon("plus"), "Shutoff")),
    S.shutoffs.length ? h("div", { class: "ds-stack" }, S.shutoffs.map(s => h("article", { class: "ds-card" },
      h("div", { class: "card-title" }, h("span", { class: "shutoff-kind", "aria-hidden": "true" }, KIND_ICON[s.kind] || ""), s.name),
      s.location && h("div", {}, s.location), s.notes && h("div", { class: "ds-muted ds-small" }, s.notes),
      fileList(s.files), filePicker("shutoffs", s.id),
      h("div", { class: "ds-actions" }, btn("Edit", () => editShutoff(s)),
        btn("Delete", () => confirmThen(`Delete "${s.name}"?`, "Delete", () => api("shutoffs/" + s.id, { method: "DELETE" })), "ds-btn--danger")))))
      : empty("No shutoffs yet", "Add your water, gas and electrical shutoffs with a photo of each."),
  ];
}

// ---------- toner ----------
async function pickSensors() {
  let sensors, cfg;
  try { [sensors, cfg] = await Promise.all([api("toner/sensors"), api("toner")]); } catch (e) { return fail(e); }
  const chosen = new Set(cfg.entities.map(e => e.entity_id));
  const list = h("div", { class: "picker" });
  const search = h("input", { class: "ds-input", type: "search", placeholder: "Filter sensors (try: toner, ink, black)", value: "toner" });
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    const shown = sensors.filter(s => chosen.has(s.entity_id) || !q || (s.entity_id + " " + s.name).toLowerCase().includes(q));
    list.replaceChildren(...(shown.length ? shown.map(s => h("label", { class: "ds-row" },
      h("span", { class: "ds-check" }, h("input", { type: "checkbox", checked: chosen.has(s.entity_id),
        onchange: ev => ev.target.checked ? chosen.add(s.entity_id) : chosen.delete(s.entity_id) }), h("span", { class: "ds-check__box", "aria-hidden": "true" })),
      h("span", { class: "ds-row__main" }, h("span", { class: "ds-row__title" }, s.name), h("span", { class: "ds-row__meta" }, `${s.entity_id} · ${s.state}`))))
      : [h("p", { class: "ds-muted ds-small", style: { padding: "12px" } }, "No sensors match.")]));
  };
  search.addEventListener("input", draw);
  draw();
  const threshold = h("input", { class: "ds-input", type: "number", min: 1, max: 90, value: String(cfg.threshold), inputmode: "numeric" });
  const model = h("input", { class: "ds-input", type: "text", value: cfg.printer_model || "", placeholder: "HP Color LaserJet Pro M255" });
  const err = h("p", { class: "ds-field__error", role: "alert" });
  const save = h("button", { class: "ds-btn ds-btn--primary", type: "button", onclick: async () => {
    save.setAttribute("aria-busy", "true");
    try {
      await api("toner", { method: "PUT", json: { entities: [...chosen], threshold: Number(threshold.value) || 15, printer_model: model.value } });
      await api("toner/check", { method: "POST" });
      s.close(); load();
    } catch (e) { err.textContent = e.message; } finally { save.removeAttribute("aria-busy"); }
  } }, "Save");
  const s = DS.sheet({ title: "Toner sensors", body: h("div", {},
    h("label", { class: "ds-field" }, h("span", { class: "ds-field__label" }, "Sensors to watch (percent left)"), search), list,
    h("div", { class: "ds-field-row" },
      h("label", { class: "ds-field" }, h("span", { class: "ds-field__label" }, "Alert below (%)"), threshold),
      h("label", { class: "ds-field" }, h("span", { class: "ds-field__label" }, "Printer model"), model)), err),
    foot: h("div", { class: "ds-actions ds-actions--end" }, h("button", { class: "ds-btn", type: "button", onclick: () => s.close() }, "Cancel"), save) });
}

async function checkToner() {
  try { await api("toner/check", { method: "POST" }); toast("Checked"); await load(); } catch (e) { fail(e); }
}

function tonerCard(e) {
  const low = e.status === "low";
  const kind = low ? "bad" : e.status === "ok" ? "ok" : "";
  return h("article", { class: "ds-card" },
    h("div", { class: "card-top" }, h("span", { class: "card-title" }, e.name || e.entity_id),
      badge(e.status === "unavailable" ? "Unavailable" : low ? "Low" : e.status === "ok" ? "OK" : "Not checked yet", kind)),
    e.level != null && [h("div", { class: "level" + (low ? " low" : ""), role: "img", "aria-label": `${Math.round(e.level)}% left` }, h("i", { style: { width: `${e.level}%` } })),
      h("div", { class: "ds-muted ds-small" }, `${Math.round(e.level)}%` + (e.status === "unavailable" ? " (last reading; the sensor is unavailable)" : ""))],
    e.status === "unavailable" && e.level == null && h("div", { class: "ds-muted ds-small" }, "The sensor is reporting unavailable. Check the printer integration in Home Assistant."),
    h("div", { class: "ds-muted ds-small" }, e.entity_id), low && e.alerted ? h("div", { class: "ds-muted ds-small" }, "On the shopping list.") : null);
}

function tonerView() {
  return [
    h("div", { class: "bar" }, h("span", { class: "ds-muted" }, "Alerts add the cartridge to the shopping list"),
      h("span", { class: "ds-actions" }, h("button", { class: "ds-btn", type: "button", onclick: checkToner }, "Check now"),
        h("button", { class: "ds-btn ds-btn--primary", type: "button", onclick: pickSensors }, "Choose sensors"))),
    S.toner.length ? h("div", { class: "ds-stack" }, S.toner.map(tonerCard)) : empty("No toner sensors chosen yet", "Tap Choose sensors."),
    h("section", { class: "ds-section" },
      h("h2", { class: "ds-section__title", style: { marginBottom: "var(--ds-space-3)" } }, "More"),
      h("div", { class: "ds-actions" },
        h("a", { class: "ds-btn", href: "api/calendar.ics", download: "home-maintenance.ics" }, icon("download"), "Download calendar (.ics)"),
        h("button", { class: "ds-btn", type: "button", onclick: () => api("test/reminder", { method: "POST" }).then(t => toast("Sent a test reminder for " + t.name)).catch(fail) }, "Send test reminder")),
      h("p", { class: "ds-muted ds-small ds-gap-top" }, "Version " + S.version)),
  ];
}

// ---------- shell ----------
const TABS = [
  { id: "tasks", label: "Tasks", icon: "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2", count: () => S.tasks.filter(t => t.due).length },
  { id: "appliances", label: "Appliances", icon: "M6 3h12v18H6zM6 9h12M9 6h.01M9 12v3", count: () => S.appliances.filter(a => a.warranty_status === "expiring").length },
  { id: "shutoffs", label: "Shutoffs", icon: "M12 3c3 4 6 7 6 11a6 6 0 0 1-12 0c0-4 3-7 6-11z", count: () => 0 },
  { id: "toner", label: "Toner", icon: "M7 9V4h10v5M6 18H4v-7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v7h-2M7 14h10v6H7z", count: () => S.toner.filter(e => e.status === "low").length },
];
const VIEWS = { tasks: tasksView, appliances: appliancesView, shutoffs: shutoffsView, toner: tonerView };
if (!VIEWS[tab]) tab = "tasks";

const bar = DS.tabbar(document.getElementById("tabs"), TABS.map(t => ({ ...t, count: 0 })), tab, id => {
  tab = id;
  try { localStorage.setItem("hm-tab", id); } catch { /* private mode */ }
  render();
});

function render() {
  const banner = document.getElementById("banner");
  banner.hidden = S.phone || !S.in_home_assistant;
  banner.textContent = "No phone found, so reminders cannot be sent. Install the Home Assistant companion app, or set Notify service in this add-on's Configuration tab.";
  bar.update(TABS.map(t => ({ ...t, count: t.count() })));
  bar.select(tab);
  view.replaceChildren(...VIEWS[tab]().flat().filter(Boolean));
}

load();
