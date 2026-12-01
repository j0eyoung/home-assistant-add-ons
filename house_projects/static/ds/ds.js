/*! Add-on design system 1.0.0 | source: design/ds.js in j0eyoung/home-assistant-add-ons
    Copied into each add-on by scripts/sync_design.py. Edit design/ds.js, never the copy. */

/* Small helpers that go with ds.css: safe element building, the JSON API call every add-on makes through
   Home Assistant ingress (relative URLs only), toasts with Undo, bottom sheets, a confirm sheet, the tab bar
   and money/date formatting. Plain script, no build step: it sets window.DS. */
(function () {
  "use strict";

  const VERSION = "1.0.0";

  /* ── Elements ────────────────────────────────────────────────────────────── */

  /** h("button", {class: "ds-btn", onclick: fn, dataset: {id: 3}}, "Save", icon("check"))
   *  Strings become text nodes (never HTML), so data from the server is always safe to pass. null/false are skipped. */
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = Array.isArray(v) ? v.filter(Boolean).join(" ") : v;
      else if (k === "text") el.textContent = v;
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k === "style" && typeof v === "object") {
        // setProperty so custom properties ({"--chip": "#8a9a86"}) work too
        for (const [p, val] of Object.entries(v)) {
          if (val === null || val === undefined) continue;
          el.style.setProperty(p.startsWith("--") ? p : p.replace(/[A-Z]/g, c => "-" + c.toLowerCase()), String(val));
        }
      }
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k in el && typeof v !== "string" && k !== "list") el[k] = v;
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    append(el, kids);
    return el;
  }

  function append(el, kids) {
    for (const k of kids.flat(Infinity)) {
      if (k === null || k === undefined || k === false || k === "") continue;
      el.append(k instanceof Node ? k : document.createTextNode(String(k)));
    }
    return el;
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  /* ── Icons: 24 px line icons drawn with the text colour ──────────────────── */

  const icons = {
    close: "M6 6l12 12M18 6L6 18",
    check: "M5 12.5l4.5 4.5L19 7",
    plus: "M12 5v14M5 12h14",
    chevron: "M9 6l6 6-6 6",
    back: "M15 6l-6 6 6 6",
    trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
    edit: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
    link: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
    undo: "M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3",
    more: "M5 12h.01M12 12h.01M19 12h.01",
    search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
    download: "M12 4v12M7 11l5 5 5-5M5 20h14",
    upload: "M12 16V4M7 9l5-5 5 5M5 20h14",
    info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8h.01",
  };

  /** icon("check") or icon("M4 4h16") (your own path). Optional extra class. */
  function icon(name, cls) {
    const d = icons[name] || name;
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("class", "ds-ic" + (cls ? " " + cls : ""));
    s.setAttribute("aria-hidden", "true");
    const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    p.setAttribute("d", d);
    if (name === "more") p.setAttribute("stroke-width", "3");
    s.append(p);
    return s;
  }

  /* ── API: relative URLs only (ingress serves every add-on under its own path) ── */

  /** await api("api/rooms", {method: "POST", body: {...}}). Throws Error(message) with .status, or .offline. */
  async function api(path, opts = {}) {
    const { method = "GET", body, headers = {}, signal } = opts;
    const init = { method, headers: { ...headers }, cache: "no-store", signal };
    if (body !== undefined) {
      if (body instanceof FormData || body instanceof Blob) init.body = body;
      else { init.body = JSON.stringify(body); init.headers["Content-Type"] = "application/json"; }
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch (e) {
      if (e && e.name === "AbortError") throw e;
      const err = new Error("No connection to Home Assistant. Try again when you have signal.");
      err.offline = true;
      throw err;
    }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (!res.ok) {
      let msg = `Something went wrong (${res.status}).`;
      const d = data && data.detail;
      if (typeof d === "string") msg = d;
      else if (Array.isArray(d) && d.length) msg = d.map(x => (x.loc ? x.loc.slice(1).join(" ") + ": " : "") + x.msg).join("; ");
      const err = new Error(msg);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  /* ── Toasts ──────────────────────────────────────────────────────────────── */

  let toastBox = null;

  /** toast("Saved") / toast("Item removed", {action: "Undo", onAction: fn}) / toast(err.message, {kind: "bad"}) */
  function toast(message, opts = {}) {
    if (!toastBox) {
      toastBox = h("div", { class: "ds-toasts", role: "status", "aria-live": "polite" });
      document.body.append(toastBox);
    }
    const el = h("div", { class: ["ds-toast", opts.kind === "bad" && "ds-toast--bad"] },
      h("span", { class: "ds-toast__msg" }, message));
    let timer = null;
    const close = () => {
      clearTimeout(timer);
      if (!el.isConnected) return;
      el.classList.add("is-leaving");
      setTimeout(() => el.remove(), 220);
    };
    if (opts.action) {
      el.append(h("button", {
        type: "button", class: "ds-toast__action",
        onclick: () => { close(); opts.onAction && opts.onAction(); },
      }, opts.action));
    }
    // Keep at most three on screen
    while (toastBox.children.length >= 3) toastBox.firstElementChild.remove();
    toastBox.append(el);
    timer = setTimeout(close, opts.duration || (opts.action ? 7000 : opts.kind === "bad" ? 6000 : 3500));
    return { close, el };
  }

  /* ── Sheets ──────────────────────────────────────────────────────────────── */

  let openSheets = 0;
  let seq = 0;

  /** const s = sheet({title: "Edit item", body: node, foot: node, onClose}); s.close();
   *  Bottom sheet on a phone, centred dialog on wider screens. Esc and a tap on the backdrop close it. */
  function sheet({ title, body, foot, onClose, className } = {}) {
    const id = "ds-sheet-title-" + (++seq);
    const bodyEl = h("div", { class: "ds-sheet__body" }, body);
    const d = h("dialog", { class: ["ds-sheet", className], "aria-labelledby": id },
      h("div", { class: "ds-sheet__grab", "aria-hidden": "true" }),
      h("div", { class: "ds-sheet__head" },
        h("h2", { class: "ds-sheet__title", id }, title || ""),
        h("button", { type: "button", class: "ds-btn ds-btn--icon", "aria-label": "Close", onclick: () => close() }, icon("close"))),
      bodyEl,
      foot ? h("div", { class: "ds-sheet__foot" }, foot) : null);
    let closed = false;
    function close(result) {
      if (closed) return;
      closed = true;
      d.returnValue = result === undefined ? "" : String(result);
      if (d.open) d.close(); else finish();
    }
    function finish() {
      d.remove();
      openSheets = Math.max(0, openSheets - 1);
      if (!openSheets) document.body.classList.remove("ds-locked");
      onClose && onClose(d.returnValue);
    }
    d.addEventListener("close", () => { closed = true; finish(); });
    d.addEventListener("cancel", e => { e.preventDefault(); close(); });
    // A press that starts and ends on the backdrop (the dialog box itself, outside its children) closes it.
    let downOnBackdrop = false;
    d.addEventListener("pointerdown", e => { downOnBackdrop = e.target === d; });
    d.addEventListener("click", e => { if (e.target === d && downOnBackdrop) close(); });
    document.body.append(d);
    openSheets += 1;
    document.body.classList.add("ds-locked");
    d.showModal();
    const first = bodyEl.querySelector("[autofocus]");
    if (first) first.focus();
    return { el: d, body: bodyEl, close };
  }

  /** if (await confirm({title: "Delete this room?", text: "...", ok: "Delete", danger: true})) ... */
  function confirm({ title = "Are you sure?", text = "", ok = "OK", cancel = "Cancel", danger = false } = {}) {
    return new Promise(resolve => {
      let answer = false;
      const yes = h("button", { type: "button", class: ["ds-btn ds-btn--primary", danger && "ds-btn--danger"],
        onclick: () => { answer = true; s.close(); } }, ok);
      const no = h("button", { type: "button", class: "ds-btn", onclick: () => s.close() }, cancel);
      const s = sheet({
        title, body: text ? h("p", { class: "ds-muted" }, text) : null,
        foot: h("div", { class: "ds-actions ds-actions--end" }, no, yes),
        onClose: () => resolve(answer),
      });
      yes.focus();
    });
  }

  /* ── Tab bar ─────────────────────────────────────────────────────────────── */

  /** tabbar(navEl, [{id, label, icon, count}], "rooms", id => show(id))
   *  Renders into <nav class="ds-tabbar">. Arrow keys move between tabs. Returns {select(id), update(tabs)}. */
  function tabbar(nav, tabs, current, onSelect) {
    nav.classList.add("ds-tabbar");
    nav.setAttribute("role", "tablist");
    const inner = h("div", { class: "ds-tabbar__in" });
    nav.replaceChildren(inner);
    let list = tabs;
    function render() {
      inner.replaceChildren(...list.map(t => h("button", {
        type: "button", role: "tab", class: "ds-tabbar__tab", id: "tab-" + t.id,
        "aria-selected": String(t.id === current), tabindex: t.id === current ? "0" : "-1",
        dataset: { tab: t.id }, onclick: () => select(t.id, true),
      }, t.icon ? icon(t.icon) : null, h("span", {}, t.label),
         t.count ? h("span", { class: "ds-count", "aria-label": `${t.count} to do` }, String(t.count)) : null)));
    }
    function select(id, fire) {
      current = id;
      render();
      if (fire) onSelect && onSelect(id);
    }
    nav.addEventListener("keydown", e => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const i = list.findIndex(t => t.id === current);
      const next = list[(i + (e.key === "ArrowRight" ? 1 : list.length - 1)) % list.length];
      select(next.id, true);
      nav.querySelector(`[data-tab="${next.id}"]`).focus();
    });
    render();
    return { select: id => select(id, false), update: t => { list = t; render(); } };
  }

  /* ── Formatting ──────────────────────────────────────────────────────────── */

  const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
  const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

  /** money(1234.5) -> "$1,234.50"; money(1234.5, {whole: true}) -> "$1,235"; null -> "" */
  function money(n, { whole = false } = {}) {
    if (n === null || n === undefined || n === "" || isNaN(n)) return "";
    return (whole ? usd0 : usd).format(Number(n));
  }

  /** date("2026-11-30") -> "Nov 30" (this year) or "Nov 30, 2025" */
  function date(iso, { weekday = false } = {}) {
    if (!iso) return "";
    const d = new Date(String(iso).length === 10 ? iso + "T12:00:00" : iso);
    if (isNaN(d)) return String(iso);
    const opts = { month: "short", day: "numeric" };
    if (d.getFullYear() !== new Date().getFullYear()) opts.year = "numeric";
    if (weekday) opts.weekday = "short";
    return d.toLocaleDateString("en-US", opts);
  }

  function today() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function debounce(fn, ms = 300) {
    let t;
    return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  }

  window.DS = { VERSION, h, append, esc, icon, icons, api, toast, sheet, confirm, tabbar, money, date, today, debounce };
})();
