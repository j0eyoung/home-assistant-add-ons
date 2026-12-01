/* House Projects: planned against spent, for the house, each room and each store. */
(function () {
  "use strict";
  const { h, money } = DS;

  HP.views.money = view => {
    const s = HP.state;
    const t = s.totals;
    if (!s.rooms.length) {
      view.append(HP.empty({ art: "chart", title: "No money to show yet", text: "Add rooms and items with prices first." }));
      return;
    }
    const pct = t.planned ? Math.min(100, Math.round(t.spent / t.planned * 100)) : 0;
    view.append(h("div", { class: "ds-stats" },
      stat("Planned", t.planned, t.unpriced ? `At least: ${t.unpriced} without a price` : "All your picks"),
      stat("Spent", t.spent, "Ordered or bought"),
      stat("Left to buy", t.left, "Still to get")));
    view.append(h("div", { class: "ds-meter ds-meter--ok ds-gap-top", role: "img", "aria-label": `${pct}% of the plan spent` },
      h("i", { style: { width: pct + "%" } })));
    if (t.gifts) view.append(h("p", { class: "ds-muted ds-small ds-gap-top" }, `Gifts on the way or received: about ${money(t.gifts)} (not counted above).`));

    // By room
    const rows = s.rooms.filter(r => r.totals.planned || r.totals.spent);
    view.append(h("section", { class: "ds-section" },
      h("div", { class: "ds-section__head" }, h("h2", { class: "ds-section__title" }, "By room")),
      h("div", { class: "ds-card", style: { padding: 0, overflowX: "auto" } },
        h("table", { class: "ds-table" },
          h("thead", {}, h("tr", {}, h("th", {}, "Room"), h("th", { class: "ds-num" }, "Planned"), h("th", { class: "ds-num" }, "Spent"), h("th", { class: "ds-num" }, "Left"))),
          h("tbody", {}, rows.map(r => h("tr", {},
            h("td", { class: "money-room" }, h("a", { href: `#room/${r.id}` }, r.name), r.totals.unpriced ? h("div", { class: "ds-xs ds-muted" }, `${r.totals.unpriced} unpriced`) : null),
            h("td", { class: "ds-num" }, money(r.totals.planned, { whole: true })),
            h("td", { class: "ds-num" }, money(r.totals.spent, { whole: true })),
            h("td", { class: "ds-num" }, money(r.totals.left, { whole: true }))))),
          h("tfoot", {}, h("tr", {}, h("td", {}, "House"), h("td", { class: "ds-num" }, money(t.planned, { whole: true })),
            h("td", { class: "ds-num" }, money(t.spent, { whole: true })), h("td", { class: "ds-num" }, money(t.left, { whole: true }))))))));

    // Still to buy, by store
    const map = new Map();
    for (const it of s.items.filter(i => i.source === "buy" && ["choose", "measure", "buy"].includes(i.status))) {
      const key = HP.storeKey(it.store) || "~";
      const g = map.get(key) || { name: it.store.trim() || "No store yet", n: 0, sum: 0, key };
      g.n += 1;
      g.sum += HP.lineCost(it) || 0;
      map.set(key, g);
    }
    const stores = [...map.values()].sort((a, b) => (a.key === "~") - (b.key === "~") || b.sum - a.sum);
    if (stores.length) {
      view.append(h("section", { class: "ds-section" },
        h("div", { class: "ds-section__head" }, h("h2", { class: "ds-section__title" }, "Left to buy, by store"),
          h("span", { class: "ds-section__meta" }, "Including picks still to choose or measure")),
        h("div", { class: "ds-card", style: { padding: 0, overflowX: "auto" } },
          h("table", { class: "ds-table" },
            h("thead", {}, h("tr", {}, h("th", {}, "Store"), h("th", { class: "ds-num" }, "Items"), h("th", { class: "ds-num" }, "Total"))),
            h("tbody", {}, stores.map(g => h("tr", {}, h("td", {}, g.name), h("td", { class: "ds-num" }, String(g.n)),
              h("td", { class: "ds-num" }, money(g.sum, { whole: true })))))))));
    }
  };

  function stat(label, value, note) {
    return h("div", { class: "ds-stat" }, h("div", { class: "ds-stat__label" }, label),
      h("div", { class: "ds-stat__value" }, money(value, { whole: true }) || "$0"), h("div", { class: "ds-stat__note" }, note));
  }
})();
