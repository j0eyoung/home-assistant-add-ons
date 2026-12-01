/* House Projects: the measure-first list. Everything still to measure, by room; writing a result marks it done,
   and an item waiting on its last measurement moves to To buy. */
(function () {
  "use strict";
  const { h, icon, api, sheet, toast } = DS;
  let showDone = false;

  HP.measureCount = () => HP.state.measures.filter(m => !m.done_on).length;

  HP.views.measure = view => {
    const ms = HP.state.measures;
    const open = ms.filter(m => !m.done_on);
    const done = ms.filter(m => m.done_on);
    view.append(h("div", { class: "tape", "aria-hidden": "true" }));
    view.append(h("div", { class: "ds-actions", style: { marginBottom: "var(--ds-space-4)" } },
      h("button", { type: "button", class: "ds-btn", onclick: () => addSheet() }, icon("plus"), "Add a measurement")));

    if (!open.length) {
      view.append(HP.empty({ art: "ruler", title: "Nothing left to measure",
        text: done.length ? "Every measurement is in. The results are below." : "Add what to measure before buying, room by room." }));
    }
    for (const r of HP.state.rooms) {
      const mine = open.filter(m => m.room_id === r.id);
      if (!mine.length) continue;
      view.append(h("section", { class: "ds-section" },
        h("div", { class: "ds-list" },
          h("div", { class: "ds-list__head" }, h("span", {}, r.name), h("span", {}, String(mine.length))),
          mine.map(m => HP.measureRow(m)))));
    }

    if (done.length) {
      view.append(h("section", { class: "ds-section" },
        h("button", { type: "button", class: "ds-btn ds-btn--quiet", "aria-expanded": String(showDone),
          onclick: () => { showDone = !showDone; HP.render(); } }, showDone ? "Hide done" : `Done (${done.length})`),
        showDone ? h("div", { class: "ds-list ds-gap-top" }, done.map(m => h("div", { class: "measure" },
          h("div", { class: "measure__done" },
            h("span", {}, h("span", { class: "measure__what" }, m.what), h("span", { class: "ds-muted ds-small" }, " · ", HP.roomName(m.room_id))),
            h("span", { class: "measure__result" }, m.result)),
          h("div", { class: "measure__done" },
            h("span", { class: "ds-muted ds-small" }, m.item_id && HP.itemById.get(m.item_id) ? `For ${HP.itemById.get(m.item_id).name} · ` : "", DS.date(m.done_on)),
            h("span", { class: "ds-actions" },
              h("button", { type: "button", class: "ds-btn ds-btn--small ds-btn--quiet", onclick: () => reopen(m) }, "Measure again"),
              h("button", { type: "button", class: "ds-btn ds-btn--small ds-btn--quiet", onclick: () => remove(m) }, "Remove")))))) : null));
    }
  };

  async function reopen(m) {
    await HP.act(() => api(`api/measures/${m.id}`, { method: "PATCH", body: { result: "" } }), "Back on the list.");
  }

  async function remove(m) {
    if (!(await DS.confirm({ title: "Remove this measurement?", text: `${m.what}: ${m.result}`, ok: "Remove", danger: true }))) return;
    await HP.act(() => api(`api/measures/${m.id}`, { method: "DELETE" }), "Removed.");
  }

  function addSheet() {
    if (!HP.state.rooms.length) { toast("Add a room first."); return; }
    const room = h("select", { class: "ds-select" }, HP.state.rooms.map(r => h("option", { value: String(r.id) }, r.name)));
    const item = h("select", { class: "ds-select" });
    const fill = () => item.replaceChildren(h("option", { value: "" }, "The whole room"),
      ...HP.itemsIn(Number(room.value)).filter(i => i.status !== "dropped").map(i => h("option", { value: String(i.id) }, i.name)));
    room.addEventListener("change", fill);
    if (HP.route.room) room.value = String(HP.route.room);
    fill();
    const what = h("input", { class: "ds-input", autofocus: true, autocomplete: "off", placeholder: "e.g. Ceiling height" });
    const err = h("p", { class: "ds-field__error", role: "alert", hidden: true });
    const s = sheet({
      title: "Add a measurement",
      body: h("div", {}, HP.field("What to measure", what), HP.field("Room", room), HP.field("For", item, "Pick an item and it moves to To buy once its measurements are in."), err),
      foot: h("div", { class: "ds-actions ds-actions--end" },
        h("button", { type: "button", class: "ds-btn", onclick: () => s.close() }, "Cancel"),
        h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: async () => {
          if (!what.value.trim()) { err.textContent = "Say what to measure."; err.hidden = false; return; }
          try {
            await api("api/measures", { method: "POST", body: { room_id: Number(room.value), item_id: item.value ? Number(item.value) : null, what: what.value.trim() } });
            s.close();
            await HP.refresh();
            toast("Added.");
          } catch (e) { err.textContent = e.message; err.hidden = false; }
        } }, "Add")),
    });
  }
})();
