/* House Projects: shared state, sync with the server and the small renderers every view uses. */
(function () {
  "use strict";
  const { h, icon, api, toast, money } = DS;

  const HP = (window.HP = { state: null, route: { tab: "rooms", room: null }, views: {}, render: () => {} });

  HP.STATUS = ["choose", "measure", "buy", "ordered", "bought", "installed", "dropped"];
  HP.LABEL = { choose: "To choose", measure: "Measure first", buy: "To buy", ordered: "Ordered",
               bought: "Bought", installed: "Installed", dropped: "Dropped" };
  HP.SOURCE = { buy: "Buying it", gift: "Gift", have: "Already have" };

  Object.assign(DS.icons, {
    house: "M3 11l9-7 9 7M5 9.5V20h14V9.5M10 20v-6h4v6",
    bag: "M5 8h14l-1 12H6L5 8zM9 8V7a3 3 0 0 1 6 0v1",
    ruler: "M3 8h18v8H3zM7 8v3M11 8v4M15 8v3M19 8v4",
    gavel: "M13.5 3.5l5 5M10.5 6.5l5 5M12 5l-4 4 5 5 4-4M10.5 11.5L4 18l2 2 6.5-6.5M13 21h7",
    chart: "M4 4v16h16M8 16v-5M12 16V8M16 16v-8",
    gift: "M4 10h16v10H4zM3 7h18v3H3zM12 7v13M12 7c-2-4-6-3-5 0M12 7c2-4 6-3 5 0",
    truck: "M3 7h11v9H3zM14 10h4l3 3v3h-7M7 19a2 2 0 1 0 0-.01M17 19a2 2 0 1 0 0-.01",
  });

  // Muted wall colours for the room chips, picked by room id so a room keeps its colour.
  const CHIPS = ["#8a9a86", "#b8876b", "#6f8197", "#c9b58f", "#9c6b5e", "#7f8f6a",
                 "#a3a19a", "#5e7469", "#c49a6c", "#8d7f9c", "#6b8a8f", "#b5a18a"];
  HP.chip = room => CHIPS[(room.id - 1) % CHIPS.length];

  /* ── State ──────────────────────────────────────────────────────────────── */

  function index() {
    const s = HP.state;
    HP.roomById = new Map(s.rooms.map(r => [r.id, r]));
    HP.itemById = new Map(s.items.map(i => [i.id, i]));
    // Ticks still waiting to reach the server win over what the server last said
    for (const q of HP.queue) {
      const it = HP.itemById.get(q.item_id);
      if (it) it.in_cart = q.in_cart;
    }
  }

  HP.load = async () => {
    HP.state = await api("api/state");
    index();
  };

  HP.refresh = async ({ quiet = false } = {}) => {
    try {
      await HP.load();
      HP.render();
    } catch (e) {
      if (!quiet) toast(e.message, { kind: "bad" });
    }
  };

  /** Run a change, reload the state and redraw. Returns the API result, or undefined when it failed (toasted). */
  HP.act = async (fn, done) => {
    try {
      const r = await fn();
      await HP.load();
      HP.render();
      if (done) typeof done === "function" ? done(r) : toast(done);
      return r;
    } catch (e) {
      toast(e.message, { kind: "bad" });
      return undefined;
    }
  };

  HP.itemsIn = roomId => HP.state.items.filter(i => i.room_id === roomId);
  HP.roomName = id => (HP.roomById.get(id) || {}).name || "";
  HP.stores = () => [...new Set(HP.state.items.map(i => i.store.trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  HP.storeKey = s => (s || "").trim().replace(/\s+/g, " ").toLowerCase();

  /* ── Shopping-list ticks: kept on the phone until the server has them ───── */

  HP.queue = (() => { try { return JSON.parse(localStorage.getItem("hp-ticks") || "[]"); } catch { return []; } })();
  const saveQueue = () => localStorage.setItem("hp-ticks", JSON.stringify(HP.queue));
  let flushing = false;

  HP.queueTick = (itemId, inCart) => {
    HP.queue = HP.queue.filter(q => q.item_id !== itemId);
    HP.queue.push({ item_id: itemId, in_cart: inCart });
    saveQueue();
    const it = HP.itemById.get(itemId);
    if (it) it.in_cart = inCart;
    HP.flush();
  };

  HP.flush = async () => {
    if (flushing || !HP.queue.length) return;
    flushing = true;
    try {
      while (HP.queue.length) {
        const q = HP.queue[0];
        try {
          await api("api/shop/tick", { method: "POST", body: q });
        } catch (e) {
          if (e.offline) break;              // try again when signal is back
          toast(e.message, { kind: "bad" }); // gone or no longer on the list: drop it
        }
        HP.queue.shift();
        saveQueue();
      }
    } finally {
      flushing = false;
      document.dispatchEvent(new CustomEvent("hp:queue"));
    }
  };

  /* ── Keep phone and laptop in step: poll the change counter ───────────── */

  const busy = () => document.querySelector("dialog[open]") ||
    (document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName));

  HP.check = async () => {
    if (document.hidden || !HP.state) return;
    await HP.flush();
    try {
      const { rev } = await api("api/rev");
      if (rev !== HP.state.rev && !busy()) await HP.refresh({ quiet: true });
    } catch { /* offline: try again next time */ }
  };
  setInterval(HP.check, 12000);
  document.addEventListener("visibilitychange", HP.check);
  window.addEventListener("online", HP.check);

  /* ── Small renderers ────────────────────────────────────────────────────── */

  HP.statusChip = s => h("span", { class: `st st--${s}` }, HP.LABEL[s]);

  HP.lineCost = it => (it.price === null || it.price === undefined ? null : Math.round(it.price * it.qty * 100) / 100);

  HP.priceText = it => {
    if (it.price === null || it.price === undefined) return "";
    return it.qty > 1 ? `${money(it.price)} × ${it.qty}` : money(it.price);
  };

  HP.sourceTag = it => it.source === "gift" ? h("span", { class: "src" }, "Gift")
    : it.source === "have" ? h("span", { class: "src" }, "Already have") : null;

  /** One item as a tappable row: name, price, store, (room), and the tags that matter. */
  HP.itemRow = (it, { showRoom = false, showStatus = false, onClick } = {}) => {
    const cost = HP.lineCost(it);
    return h("button", {
      type: "button", class: ["ds-row item-row", it.status === "dropped" && "item-row--dropped"],
      onclick: onClick || (() => HP.itemSheet(it.id)),
    },
      h("span", { class: "ds-row__main" },
        h("span", { class: "ds-row__title" }, it.name),
        h("span", { class: "ds-row__meta" },
          showStatus ? HP.statusChip(it.status) : null,
          HP.sourceTag(it),
          it.qty > 1 && it.price !== null ? h("span", { class: "ds-nowrap" }, HP.priceText(it)) : null,
          it.store ? h("span", {}, it.store) : null,
          showRoom ? h("span", {}, HP.roomName(it.room_id)) : null,
          it.price === null && it.source === "buy" && it.status !== "dropped" ? h("span", {}, "No price yet") : null)),
      h("span", { class: "ds-row__end" },
        cost !== null ? h("span", { class: "item-row__price" }, money(it.paid ?? cost)) : null,
        icon("chevron", "ds-chev")));
  };

  HP.field = (label, control, hint) => h("label", { class: "ds-field" },
    h("span", { class: "ds-field__label" }, label), control,
    hint ? h("span", { class: "ds-field__hint" }, hint) : null);

  HP.group = (label, control, hint) => h("div", { class: "ds-field", role: "group", "aria-label": label },
    h("span", { class: "ds-field__label" }, label), control,
    hint ? h("span", { class: "ds-field__hint" }, hint) : null);

  /** "$1,234.50" or "1234.5" -> 1234.5; "" -> null; anything else -> NaN */
  HP.parseMoney = v => {
    const t = String(v ?? "").replace(/[$,\s]/g, "");
    if (!t) return null;
    return /^\d+(\.\d{0,2})?$/.test(t) ? Number(t) : NaN;
  };

  HP.moneyInput = (value, attrs = {}) => h("input", {
    class: "ds-input", inputmode: "decimal", autocomplete: "off", placeholder: "$0.00",
    value: value === null || value === undefined ? "" : String(value), ...attrs,
  });

  /** Open measure: a result box and Save. Done: the result, and Change. */
  HP.measureRow = (m, { showItem = true, onSaved } = {}) => {
    const it = m.item_id ? HP.itemById.get(m.item_id) : null;
    const row = h("div", { class: "measure" });
    const head = h("div", {},
      h("div", { class: "measure__what" }, m.what),
      showItem && it ? h("div", { class: "measure__for" }, "For ", it.name) : null);

    function openForm(value) {
      const input = h("input", { class: "ds-input", value: value || "", placeholder: "e.g. 41.25 in",
        "aria-label": `Result for ${m.what}`, autocomplete: "off", enterkeyhint: "done" });
      const save = h("button", { type: "submit", class: "ds-btn ds-btn--primary" }, icon("check"), "Save");
      const form = h("form", { class: "measure__form", onsubmit: async e => {
        e.preventDefault();
        if (!input.value.trim()) { input.focus(); return; }
        save.setAttribute("aria-busy", "true");
        const r = await HP.act(() => api(`api/measures/${m.id}`, { method: "PATCH", body: { result: input.value.trim() } }));
        save.removeAttribute("aria-busy");
        if (!r) return;
        if (r.moved) {
          const moved = HP.itemById.get(r.moved.item_id);
          toast(`Measured. ${moved ? moved.name : "The item"} is now To buy.`, {
            action: "Undo",
            onAction: () => HP.act(() => api(`api/items/${r.moved.item_id}`, { method: "PATCH", body: { status: "measure" } }), "Back to Measure first."),
          });
        } else toast("Saved.");
        onSaved && onSaved(r);
      } }, input, save);
      row.replaceChildren(head, form);
      return input;
    }

    if (m.done_on) {
      row.append(head, h("div", { class: "measure__done" },
        h("span", {}, h("span", { class: "measure__result" }, m.result), h("span", { class: "ds-muted ds-small" }, " · ", DS.date(m.done_on))),
        h("button", { type: "button", class: "ds-btn ds-btn--small ds-btn--quiet", onclick: () => openForm(m.result).focus() }, "Change")));
    } else {
      openForm("");
    }
    return row;
  };

  HP.empty = ({ art, title, text, actions = [] }) => h("div", { class: "ds-empty" },
    art ? h("div", { class: "ds-empty__art" }, icon(art)) : null,
    h("div", { class: "ds-empty__title" }, title),
    text ? h("p", { class: "ds-empty__text" }, text) : null,
    actions.length ? h("div", { class: "ds-actions" }, actions) : null);
})();
