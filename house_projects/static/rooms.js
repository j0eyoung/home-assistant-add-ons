/* House Projects: the Rooms tab (paint-chip cards), one room's page, and the item, room and decision sheets. */
(function () {
  "use strict";
  const { h, icon, api, toast, sheet, confirm, money } = DS;
  const OPEN = ["choose", "measure", "buy", "ordered"];

  /* ── Rooms list ─────────────────────────────────────────────────────────── */

  HP.views.rooms = view => {
    const s = HP.state;
    if (!s.rooms.length) {
      view.append(HP.empty({
        art: "house", title: "No rooms yet",
        text: "Import your list from the menu, or start with a sample house to see how it works.",
        actions: [
          h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: () => HP.dataSheet() }, icon("upload"), "Import your list"),
          h("button", { type: "button", class: "ds-btn", onclick: () => HP.loadSample() }, "Try the sample house"),
          h("button", { type: "button", class: "ds-btn ds-btn--quiet", onclick: () => roomSheet() }, icon("plus"), "Add a room"),
        ],
      }));
      return;
    }
    const t = s.totals;
    const pct = t.planned ? Math.min(100, Math.round(t.spent / t.planned * 100)) : 0;
    view.append(h("section", { class: "summary", "aria-label": "Money" },
      h("div", { class: "summary__nums" },
        h("span", {}, h("b", {}, money(t.planned, { whole: true })), " planned"),
        h("span", {}, h("b", {}, money(t.spent, { whole: true })), " spent"),
        h("span", {}, h("b", {}, money(t.left, { whole: true })), " left to buy")),
      h("div", { class: "ds-meter ds-meter--ok", role: "img", "aria-label": `${pct}% of the plan spent` },
        h("i", { style: { width: pct + "%" } }))));

    view.append(h("div", { class: "rooms" }, s.rooms.map(roomCard)));
    view.append(h("div", { class: "ds-actions ds-gap-top" },
      h("button", { type: "button", class: "ds-btn", onclick: () => roomSheet() }, icon("plus"), "Add a room")));
  };

  function roomCard(r) {
    const c = r.totals.counts;
    const active = HP.STATUS.filter(x => x !== "dropped").reduce((n, x) => n + c[x], 0);
    const done = c.bought + c.installed;
    const chips = OPEN.filter(x => c[x]).map(x => h("span", { class: `st st--${x}` }, `${c[x]} ${HP.LABEL[x].toLowerCase()}`));
    return h("button", {
      type: "button", class: "room", style: { "--chip": HP.chip(r) },
      onclick: () => HP.go({ tab: "rooms", room: r.id }),
    },
      h("span", { class: "room__chip", "aria-hidden": "true" }),
      h("span", { class: "room__body" },
        h("span", { class: "room__top" },
          h("span", { class: "room__name" }, r.name),
          r.totals.planned ? h("span", { class: "room__money" }, money(r.totals.planned, { whole: true })) : null),
        active ? h("span", { class: "ds-chips" }, chips.length ? chips : h("span", { class: "st st--installed" }, "All done")) :
          h("span", { class: "room__empty" }, "Nothing planned yet"),
        active ? h("span", { class: "room__progress" },
          h("span", { class: "ds-meter", "aria-hidden": "true" }, h("i", { style: { width: Math.round(done / active * 100) + "%" } })),
          h("span", { class: "ds-nowrap" }, `${done} of ${active} done`)) : null));
  }

  /* ── One room ───────────────────────────────────────────────────────────── */

  const showDropped = new Set();

  HP.views.room = (view, roomId) => {
    const r = HP.roomById.get(roomId);
    if (!r) {
      view.append(HP.empty({ art: "house", title: "That room is gone",
        actions: [h("button", { type: "button", class: "ds-btn", onclick: () => HP.go({ tab: "rooms" }) }, "All rooms")] }));
      return;
    }
    const items = HP.itemsIn(r.id);
    const t = r.totals;
    view.append(h("div", { class: "room-head", style: { "--chip": HP.chip(r) } },
      h("div", { class: "room-head__chip", "aria-hidden": "true" }),
      r.notes ? h("p", { class: "room-head__notes" }, r.notes) : null,
      h("div", { class: "ds-stats" },
        stat("Planned", money(t.planned, { whole: true }), t.unpriced ? `${t.unpriced} without a price` : null),
        stat("Spent", money(t.spent, { whole: true })),
        stat("Left to buy", money(t.left, { whole: true }))),
      h("div", { class: "ds-actions" },
        h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: () => HP.itemSheet(null, r.id) }, icon("plus"), "Add an item"),
        h("button", { type: "button", class: "ds-btn", onclick: () => roomSheet(r) }, icon("edit"), "Edit room"))));

    for (const st of HP.STATUS.filter(x => x !== "dropped")) {
      const its = items.filter(i => i.status === st);
      if (!its.length) continue;
      view.append(h("section", { class: "ds-section" },
        h("ul", { class: "ds-list" },
          h("li", { class: "ds-list__head" }, h("span", {}, HP.statusChip(st)), h("span", { class: "group-count" }, `${its.length}`)),
          its.map(it => h("li", {}, HP.itemRow(it))))));
    }
    const dropped = items.filter(i => i.status === "dropped");
    if (!items.length) {
      view.append(h("p", { class: "ds-muted ds-gap-top" }, "No items in this room yet."));
    }

    // Still to measure in this room
    const open = HP.state.measures.filter(m => m.room_id === r.id && !m.done_on);
    if (open.length) {
      view.append(h("section", { class: "ds-section" },
        h("div", { class: "ds-section__head" }, h("h2", { class: "ds-section__title" }, "To measure"),
          h("span", { class: "ds-section__meta" }, `${open.length}`)),
        h("div", { class: "ds-list" }, open.map(m => HP.measureRow(m)))));
    }

    // Decision log, newest first
    const decisions = HP.state.decisions.filter(d => d.room_id === r.id).slice().reverse();
    const text = h("textarea", { class: "ds-textarea", rows: 1, placeholder: "What did you decide?", "aria-label": "New decision" });
    const add = h("button", { type: "submit", class: "ds-btn" }, "Add");
    view.append(h("section", { class: "ds-section" },
      h("div", { class: "ds-section__head" }, h("h2", { class: "ds-section__title" }, "Decisions"),
        h("span", { class: "ds-section__meta" }, decisions.length ? `${decisions.length}` : "")),
      h("div", { class: "ds-card" },
        h("form", { class: "log-add", onsubmit: async e => {
          e.preventDefault();
          if (!text.value.trim()) { text.focus(); return; }
          add.setAttribute("aria-busy", "true");
          await HP.act(() => api(`api/rooms/${r.id}/decisions`, { method: "POST", body: { text: text.value.trim() } }), "Added to the log.");
          add.removeAttribute("aria-busy");
        } }, text, add),
        decisions.length ? h("ul", { class: "log" }, decisions.map(d => h("li", {},
          h("span", { class: "log__date" }, DS.date(d.date)),
          h("button", { type: "button", class: ["log__text", d.auto && "log__auto"], onclick: () => decisionSheet(d) }, d.text))))
          : h("p", { class: "ds-muted ds-small" }, "Nothing logged yet."))));

    if (dropped.length) {
      const shown = showDropped.has(r.id);
      view.append(h("section", { class: "ds-section" },
        h("button", { type: "button", class: "ds-btn ds-btn--quiet", "aria-expanded": String(shown),
          onclick: () => { shown ? showDropped.delete(r.id) : showDropped.add(r.id); HP.render(); } },
          shown ? "Hide dropped" : `Show dropped (${dropped.length})`),
        shown ? h("ul", { class: "ds-list ds-gap-top" }, dropped.map(it => h("li", {}, HP.itemRow(it)))) : null));
    }
  };

  function stat(label, value, note) {
    return h("div", { class: "ds-stat" }, h("div", { class: "ds-stat__label" }, label),
      h("div", { class: "ds-stat__value" }, value || "$0"), note ? h("div", { class: "ds-stat__note" }, note) : null);
  }

  /* ── Item sheet ─────────────────────────────────────────────────────────── */

  HP.itemSheet = (itemId, roomId) => {
    const orig = itemId ? HP.itemById.get(itemId) : null;
    if (itemId && !orig) { toast("That item is gone.", { kind: "bad" }); return; }
    const it = orig || { room_id: roomId, name: "", status: "buy", source: "buy", qty: 1, price: null, paid: null,
                         store: "", link: "", notes: "", alternates: [] };
    let status = it.status;
    let source = it.source;

    const name = h("textarea", { class: "ds-textarea", rows: 2, required: true, autofocus: !orig,
      placeholder: "e.g. Matte black flush light, 13 in, two E26 sockets" }, it.name);
    name.value = it.name;
    const statusBtns = HP.STATUS.map(s => h("button", { type: "button", class: `st--${s}`, "aria-pressed": String(s === status),
      onclick: () => { status = s; statusBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.s === s))); },
      dataset: { s } }, HP.LABEL[s]));
    const sourceBtns = Object.entries(HP.SOURCE).map(([k, label]) => h("button", { type: "button", class: "ds-segmented__opt",
      "aria-pressed": String(k === source), dataset: { k },
      onclick: () => { source = k; sourceBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.k === k))); } }, label));
    const qty = h("input", { class: "ds-input", type: "number", inputmode: "numeric", min: 1, max: 999, value: String(it.qty) });
    const price = HP.moneyInput(it.price);
    const paid = HP.moneyInput(it.paid, { placeholder: "Price × qty" });
    const storeList = "hp-stores";
    const store = h("input", { class: "ds-input", list: storeList, value: it.store, autocomplete: "off", placeholder: "e.g. Home Depot" });
    const datalist = h("datalist", { id: storeList }, HP.stores().map(s => h("option", { value: s })));
    const link = h("input", { class: "ds-input", type: "url", inputmode: "url", value: it.link, placeholder: "https://", autocomplete: "off" });
    const openLink = h("a", { class: "ds-btn", href: it.link || "#", target: "_blank", rel: "noopener noreferrer",
      "aria-label": "Open the link", hidden: !it.link }, icon("link"));
    link.addEventListener("input", () => { openLink.hidden = !/^https?:\/\//i.test(link.value.trim()); openLink.href = link.value.trim(); });
    const room = h("select", { class: "ds-select" }, HP.state.rooms.map(r => h("option", { value: String(r.id), selected: r.id === it.room_id }, r.name)));
    const notes = h("textarea", { class: "ds-textarea", rows: 3, placeholder: "Sizes, colour to pick, what to check" });
    notes.value = it.notes;
    const err = h("p", { class: "ds-field__error", role: "alert", hidden: true });

    const body = h("div", {},
      HP.field("What", name),
      HP.group("Status", h("div", { class: "status-pick" }, statusBtns)),
      h("div", { class: "ds-field-row" },
        HP.field("Price each", price), HP.field("How many", qty), HP.field("Paid in all", paid, "Only if it differs")),
      HP.field("Store", store), datalist,
      HP.field("Link", h("div", { class: "link-row" }, link, openLink)),
      HP.group("Who pays", h("div", { class: "ds-chips" }, sourceBtns), "Gifts and things you already have are left out of your spending."),
      HP.field("Room", room),
      HP.field("Notes", notes),
      err);

    if (orig) {
      const measBox = h("div", {});
      const optBox = h("div", {});
      body.append(
        h("section", { class: "sheet-section" }, h("h3", {}, "Measure first"), measBox),
        h("section", { class: "sheet-section" }, h("h3", {}, "Options"),
          h("p", { class: "ds-muted ds-small" }, "Other picks you looked at. Use one instead and this pick becomes an option."), optBox));
      renderMeasures(measBox, orig, s => {
        status = s;
        statusBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.s === s)));
        orig.status = s;
      });
      renderOptions(optBox, orig, () => sh.close());
    }

    const save = h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: () => submit() }, orig ? "Save" : "Add item");
    const foot = h("div", { class: "ds-actions ds-actions--end" },
      orig ? h("button", { type: "button", class: "ds-btn ds-btn--danger", style: { marginRight: "auto" }, onclick: () => remove() }, icon("trash"), "Delete") : null,
      h("button", { type: "button", class: "ds-btn", onclick: () => sh.close() }, "Cancel"),
      save);
    const sh = sheet({ title: orig ? "Item" : "New item", body, foot });

    async function submit() {
      err.hidden = true;
      const f = {
        name: name.value.trim(), status, source, qty: Number(qty.value), price: HP.parseMoney(price.value),
        paid: HP.parseMoney(paid.value), store: store.value.trim(), link: link.value.trim(), notes: notes.value.trim(),
        room_id: Number(room.value),
      };
      const problem = !f.name ? "Give it a name." :
        !Number.isInteger(f.qty) || f.qty < 1 || f.qty > 999 ? "How many should be a whole number from 1 to 999." :
        Number.isNaN(f.price) ? "Price should be a number, like 48.97." :
        Number.isNaN(f.paid) ? "Paid should be a number, like 48.97." :
        f.link && !/^https?:\/\//i.test(f.link) ? "A link starts with https://." : "";
      if (problem) { err.textContent = problem; err.hidden = false; return; }
      save.setAttribute("aria-busy", "true");
      try {
        if (orig) {
          const changed = Object.fromEntries(Object.entries(f).filter(([k, v]) => v !== orig[k]));
          if (Object.keys(changed).length) await api(`api/items/${orig.id}`, { method: "PATCH", body: changed });
        } else {
          await api("api/items", { method: "POST", body: f });
        }
        sh.close();
        await HP.refresh();
        toast(orig ? "Saved." : "Added.");
      } catch (e) {
        err.textContent = e.message; err.hidden = false;
      } finally {
        save.removeAttribute("aria-busy");
      }
    }

    async function remove() {
      if (!(await confirm({ title: "Delete this item?", text: `${orig.name} and its options and measurements are deleted. To keep it in the history, set it to Dropped instead.`, ok: "Delete", danger: true }))) return;
      sh.close();
      await HP.act(() => api(`api/items/${orig.id}`, { method: "DELETE" }), "Deleted.");
    }
  };

  function renderMeasures(box, item, onMoved) {
    const draw = () => {
      const ms = HP.state.measures.filter(m => m.item_id === item.id);
      const what = h("input", { class: "ds-input", placeholder: "What to measure", "aria-label": "What to measure", autocomplete: "off" });
      box.replaceChildren(
        ms.length ? h("div", { class: "ds-list" }, ms.map(m => HP.measureRow(m, { showItem: false, onSaved: r => {
          if (r.moved) onMoved("buy");
          draw();
        } }))) : h("p", { class: "ds-muted ds-small" }, "Nothing to measure for this item."),
        h("form", { class: "measure__form ds-gap-top", onsubmit: async e => {
          e.preventDefault();
          if (!what.value.trim()) { what.focus(); return; }
          const r = await HP.act(() => api("api/measures", { method: "POST", body: { room_id: item.room_id, item_id: item.id, what: what.value.trim() } }));
          if (r) draw();
        } }, what, h("button", { type: "submit", class: "ds-btn" }, icon("plus"), "Add")));
    };
    draw();
  }

  function renderOptions(box, item, closeSheet) {
    const draw = alts => {
      box.replaceChildren(
        ...alts.map(a => h("div", { class: "opt" },
          h("div", { class: "opt__name" }, a.name),
          h("div", { class: "opt__meta" }, [a.price !== null ? money(a.price) : "No price", a.store].filter(Boolean).join(" · "),
            a.link ? [" · ", h("a", { href: a.link, target: "_blank", rel: "noopener noreferrer" }, "Open link")] : null),
          a.notes ? h("div", { class: "opt__notes" }, a.notes) : null,
          h("div", { class: "ds-actions" },
            h("button", { type: "button", class: "ds-btn ds-btn--small ds-btn--primary", onclick: () => useOption(a) }, "Use this instead"),
            h("button", { type: "button", class: "ds-btn ds-btn--small", onclick: () => optionSheet(item, a, draw) }, "Edit"),
            h("button", { type: "button", class: "ds-btn ds-btn--small ds-btn--danger", onclick: async () => {
              if (!(await confirm({ title: "Remove this option?", text: a.name, ok: "Remove", danger: true }))) return;
              const r = await HP.act(() => api(`api/alternates/${a.id}`, { method: "DELETE" }), "Option removed.");
              if (r) draw(r.alternates);
            } }, "Remove")))),
        h("button", { type: "button", class: "ds-btn ds-gap-top", onclick: () => optionSheet(item, null, draw) }, icon("plus"), "Add an option"));
    };
    async function useOption(a) {
      const r = await HP.act(() => api(`api/items/${item.id}/use-alternate`, { method: "POST", body: { alternate_id: a.id } }));
      if (!r) return;
      closeSheet();
      const moved = r.item.status !== r.prev_status ? ` It is now ${HP.LABEL[r.item.status]}.` : "";
      toast(`Picked ${r.item.name}.${moved}`, { action: "Undo", onAction: () => HP.act(() => api(`api/items/${item.id}/use-alternate`, {
        method: "POST", body: { alternate_id: a.id, status: r.prev_status, remove_decision: r.decision_id } }), "Undone.") });
    }
    draw(item.alternates);
  }

  function optionSheet(item, a, redraw) {
    const name = h("textarea", { class: "ds-textarea", rows: 2, autofocus: true });
    name.value = a ? a.name : "";
    const price = HP.moneyInput(a ? a.price : null);
    const store = h("input", { class: "ds-input", list: "hp-stores-opt", value: a ? a.store : "", autocomplete: "off" });
    const link = h("input", { class: "ds-input", type: "url", inputmode: "url", value: a ? a.link : "", placeholder: "https://" });
    const notes = h("textarea", { class: "ds-textarea", rows: 2 });
    notes.value = a ? a.notes : "";
    const err = h("p", { class: "ds-field__error", role: "alert", hidden: true });
    const save = h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: async () => {
      const f = { name: name.value.trim(), price: HP.parseMoney(price.value), store: store.value.trim(), link: link.value.trim(), notes: notes.value.trim() };
      const problem = !f.name ? "Give it a name." : Number.isNaN(f.price) ? "Price should be a number." :
        f.link && !/^https?:\/\//i.test(f.link) ? "A link starts with https://." : "";
      if (problem) { err.textContent = problem; err.hidden = false; return; }
      try {
        const r = a ? await api(`api/alternates/${a.id}`, { method: "PATCH", body: f })
                    : await api(`api/items/${item.id}/alternates`, { method: "POST", body: f });
        s.close();
        await HP.load();
        redraw(r.alternates);
        toast(a ? "Option saved." : "Option added.");
      } catch (e) { err.textContent = e.message; err.hidden = false; }
    } }, a ? "Save" : "Add option");
    const s = sheet({
      title: a ? "Option" : "New option",
      body: h("div", {}, HP.field("What", name), h("div", { class: "ds-field-row" }, HP.field("Price", price), HP.field("Store", store)),
        h("datalist", { id: "hp-stores-opt" }, HP.stores().map(x => h("option", { value: x }))),
        HP.field("Link", link), HP.field("Notes", notes), err),
      foot: h("div", { class: "ds-actions ds-actions--end" }, h("button", { type: "button", class: "ds-btn", onclick: () => s.close() }, "Cancel"), save),
    });
  }

  /* ── Room and decision sheets ──────────────────────────────────────────── */

  function roomSheet(r) {
    const name = h("input", { class: "ds-input", value: r ? r.name : "", autofocus: true, placeholder: "e.g. Primary bedroom", autocomplete: "off" });
    const notes = h("textarea", { class: "ds-textarea", rows: 3, placeholder: "The brief for this room" });
    notes.value = r ? r.notes : "";
    const err = h("p", { class: "ds-field__error", role: "alert", hidden: true });
    const save = h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: async () => {
      if (!name.value.trim()) { err.textContent = "Give the room a name."; err.hidden = false; return; }
      try {
        const res = r ? await api(`api/rooms/${r.id}`, { method: "PATCH", body: { name: name.value.trim(), notes: notes.value.trim() } })
                      : await api("api/rooms", { method: "POST", body: { name: name.value.trim(), notes: notes.value.trim() } });
        s.close();
        await HP.refresh();
        if (!r) HP.go({ tab: "rooms", room: res.id });
        toast(r ? "Saved." : "Room added.");
      } catch (e) { err.textContent = e.message; err.hidden = false; }
    } }, r ? "Save" : "Add room");
    const del = r ? h("button", { type: "button", class: "ds-btn ds-btn--danger", style: { marginRight: "auto" }, onclick: async () => {
      const n = HP.itemsIn(r.id).length;
      if (!(await confirm({ title: `Delete ${r.name}?`, text: n ? `Its ${n} items, measurements and decisions are deleted too. Download a backup from the menu first if you might want them.` : "", ok: "Delete room", danger: true }))) return;
      s.close();
      await HP.act(() => api(`api/rooms/${r.id}`, { method: "DELETE" }), "Room deleted.");
      HP.go({ tab: "rooms" });
    } }, icon("trash"), "Delete") : null;
    const s = sheet({
      title: r ? "Edit room" : "New room",
      body: h("div", {}, HP.field("Name", name), HP.field("Notes", notes), err),
      foot: h("div", { class: "ds-actions ds-actions--end" }, del, h("button", { type: "button", class: "ds-btn", onclick: () => s.close() }, "Cancel"), save),
    });
  }
  HP.roomSheet = roomSheet;

  function decisionSheet(d) {
    const text = h("textarea", { class: "ds-textarea", rows: 4, autofocus: true });
    text.value = d.text;
    const date = h("input", { class: "ds-input", type: "date", value: d.date });
    const err = h("p", { class: "ds-field__error", role: "alert", hidden: true });
    const s = sheet({
      title: "Decision",
      body: h("div", {}, HP.field("Date", date), HP.field("What was decided", text), err),
      foot: h("div", { class: "ds-actions ds-actions--end" },
        h("button", { type: "button", class: "ds-btn ds-btn--danger", style: { marginRight: "auto" }, onclick: async () => {
          if (!(await confirm({ title: "Delete this decision?", text: d.text, ok: "Delete", danger: true }))) return;
          s.close();
          await HP.act(() => api(`api/decisions/${d.id}`, { method: "DELETE" }), "Deleted.");
        } }, icon("trash"), "Delete"),
        h("button", { type: "button", class: "ds-btn", onclick: () => s.close() }, "Cancel"),
        h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: async () => {
          if (!text.value.trim()) { err.textContent = "Write the decision."; err.hidden = false; return; }
          try {
            await api(`api/decisions/${d.id}`, { method: "PATCH", body: { text: text.value.trim(), date: date.value || d.date } });
            s.close();
            await HP.refresh();
            toast("Saved.");
          } catch (e) { err.textContent = e.message; err.hidden = false; }
        } }, "Save")),
    });
  }
})();
