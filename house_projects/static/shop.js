/* House Projects: the shopping list by store. Ticks are saved on the server (so phone and laptop agree) and kept on
   the phone until the server has them, for stores with no signal. Finish trip turns the ticked items into Bought. */
(function () {
  "use strict";
  const { h, icon, api, toast, money } = DS;
  const NO_STORE = "No store yet";

  function groups() {
    const items = HP.state.items.filter(i => i.status === "buy" && i.source === "buy");
    const map = new Map();
    for (const it of items) {
      const key = HP.storeKey(it.store) || "~";
      if (!map.has(key)) map.set(key, { key, name: it.store.trim() || NO_STORE, items: [] });
      map.get(key).items.push(it);
    }
    return [...map.values()].sort((a, b) => (a.key === "~") - (b.key === "~") || b.items.length - a.items.length || a.name.localeCompare(b.name));
  }

  HP.shopCount = () => HP.state.items.filter(i => i.status === "buy" && i.source === "buy").length;

  HP.views.shop = view => {
    const gs = groups();
    let pick = localStorage.getItem("hp-shop-store") || "all";
    if (pick !== "all" && !gs.some(g => g.key === pick)) pick = "all";
    const shown = pick === "all" ? gs : gs.filter(g => g.key === pick);

    if (!gs.length) {
      view.append(HP.empty({ art: "bag", title: "Nothing to buy right now",
        text: "Items set to To buy show up here, grouped by store." }));
    } else {
      const total = gs.reduce((n, g) => n + g.items.length, 0);
      view.append(h("div", { class: "ds-segmented", role: "tablist", "aria-label": "Stores" },
        h("button", { type: "button", role: "tab", class: "ds-segmented__opt", "aria-selected": String(pick === "all"),
          onclick: () => choose("all") }, "All stores", h("span", { class: "ds-count" }, String(total))),
        gs.map(g => h("button", { type: "button", role: "tab", class: "ds-segmented__opt", "aria-selected": String(pick === g.key),
          onclick: () => choose(g.key) }, g.name, h("span", { class: "ds-count" }, String(g.items.length))))));
      for (const g of shown) view.append(storeList(g));
    }

    const ordered = HP.state.items.filter(i => i.status === "ordered");
    if (ordered.length) {
      view.append(h("section", { class: "ds-section" },
        h("div", { class: "ds-section__head" }, h("h2", { class: "ds-section__title" }, "On the way"),
          h("span", { class: "ds-section__meta" }, "Ordered, and gifts someone is getting you")),
        h("ul", { class: "ds-list" }, ordered.map(it => h("li", { class: "ds-row" },
          h("span", { class: "ds-row__main" },
            h("span", { class: "ds-row__title" }, it.name),
            h("span", { class: "ds-row__meta" }, [HP.roomName(it.room_id), it.store, it.source === "gift" ? "Gift" : ""].filter(Boolean).join(" · "))),
          h("span", { class: "ds-row__end" },
            h("button", { type: "button", class: "ds-btn ds-btn--small", onclick: () => arrived(it) }, "It's here")))))));
    }
    tripbar(shown);
  };

  function choose(key) {
    localStorage.setItem("hp-shop-store", key);
    HP.render();
  }

  function storeList(g) {
    const sum = g.items.reduce((n, i) => n + (HP.lineCost(i) || 0), 0);
    const unpriced = g.items.filter(i => i.price === null).length;
    return h("section", { class: "ds-section" },
      h("ul", { class: "ds-list" },
        h("li", { class: "ds-list__head" }, h("span", {}, g.name),
          h("span", { class: "ds-nowrap" }, `${g.items.length} · ${money(sum)}${unpriced ? ` + ${unpriced} unpriced` : ""}`)),
        g.items.map(shopRow)));
  }

  function shopRow(it) {
    const box = h("input", { type: "checkbox", checked: !!it.in_cart, "aria-label": `In the cart: ${it.name}` });
    const li = h("li", { class: ["shop-row", it.in_cart && "is-ticked"] },
      h("label", { class: "ds-check" }, box, h("span", { class: "ds-check__box", "aria-hidden": "true" })),
      h("button", { type: "button", class: "shop-row__main",
        onclick: () => HP.itemSheet(it.id) },
        h("div", { class: "shop-row__name" }, it.name),
        h("div", { class: "shop-row__meta" }, [HP.roomName(it.room_id), it.qty > 1 ? `${it.qty} × ${money(it.price) || "?"}` : ""].filter(Boolean).join(" · ")),
        HP.queue.some(q => q.item_id === it.id) ? h("div", { class: "shop-row__pending" }, "Saved on this phone, sending when there's signal") : null),
      h("span", { class: "shop-row__end" },
        HP.lineCost(it) !== null ? h("span", { class: "shop-row__price" }, money(HP.lineCost(it))) : null,
        it.link ? h("a", { class: "ds-btn ds-btn--icon", href: it.link, target: "_blank", rel: "noopener noreferrer",
          "aria-label": `Open the link for ${it.name}` }, icon("link")) : null));
    box.addEventListener("change", () => {
      li.classList.toggle("is-ticked", box.checked);
      HP.queueTick(it.id, box.checked);
      tripbar(currentGroups());
      if (navigator.vibrate) try { navigator.vibrate(12); } catch { /* not allowed */ }
    });
    return li;
  }

  function currentGroups() {
    const pick = localStorage.getItem("hp-shop-store") || "all";
    const gs = groups();
    return pick === "all" ? gs : gs.filter(g => g.key === pick);
  }

  function tripbar(shown) {
    document.querySelector(".tripbar")?.remove();
    const ticked = shown.flatMap(g => g.items).filter(i => i.in_cart);
    document.body.classList.toggle("has-tripbar", ticked.length > 0 && HP.route.tab === "shop");
    if (!ticked.length || HP.route.tab !== "shop") return;
    const sum = ticked.reduce((n, i) => n + (HP.lineCost(i) || 0), 0);
    const one = shown.length === 1 && (localStorage.getItem("hp-shop-store") || "all") !== "all" ? shown[0] : null;
    const btn = h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: () => finish(one, btn) },
      icon("check"), one ? `Finish ${one.name} trip` : "Finish trip");
    document.body.append(h("div", { class: "tripbar", role: "region", "aria-label": "In the cart" },
      h("div", { class: "tripbar__in" },
        h("div", { class: "tripbar__sum" }, h("b", {}, `${ticked.length} in the cart`), " · ", money(sum)),
        btn)));
  }
  HP.tripbar = () => (HP.route.tab === "shop" ? tripbar(currentGroups()) : tripbar([]));

  async function finish(group, btn) {
    btn.setAttribute("aria-busy", "true");
    await HP.flush();
    if (HP.queue.length) {
      btn.removeAttribute("aria-busy");
      toast("No connection yet. Your ticks are saved; finish the trip when you have signal.", { kind: "bad" });
      return;
    }
    const r = await HP.act(() => api("api/shop/finish", { method: "POST", body: { store: group ? (group.key === "~" ? "" : group.name) : null } }));
    if (!r) return;
    toast(`${r.ids.length} ${r.ids.length === 1 ? "item is" : "items are"} now Bought.`, {
      action: "Undo", onAction: () => HP.act(() => api("api/shop/undo-finish", { method: "POST", body: { ids: r.ids } }), "Back on the list."),
    });
  }

  async function arrived(it) {
    const prev = it.status;
    const r = await HP.act(() => api(`api/items/${it.id}`, { method: "PATCH", body: { status: "bought" } }));
    if (r) toast(`${it.name} is Bought.`, { action: "Undo",
      onAction: () => HP.act(() => api(`api/items/${it.id}`, { method: "PATCH", body: { status: prev } }), "Undone.") });
  }

  document.addEventListener("hp:queue", () => { if (HP.route.tab === "shop" && !document.querySelector("dialog[open]")) HP.render(); });
})();
