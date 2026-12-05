/* House Projects: the auction watch list. Every bid is shown with what it really costs (buyer's premium plus
   tax), sorted by when it closes. */
(function () {
  "use strict";
  const { h, icon, api, sheet, toast, confirm, money } = DS;
  const LABEL = { watching: "Watching", bid: "Bid placed", won: "Won", lost: "Lost", passed: "Passed" };
  const TONE = { watching: "ds-chip", bid: "ds-chip ds-chip--accent", won: "ds-chip ds-chip--ok", lost: "ds-chip ds-chip--bad", passed: "ds-chip" };
  let showPast = false;

  HP.auctionCount = () => HP.state.auctions.filter(a => a.status === "watching" || a.status === "bid").length;

  function when(a) {
    if (!a.closes_at) return null;
    const d = new Date(a.closes_at);
    if (isNaN(d)) return a.closes_at;
    const ms = d - Date.now();
    const label = d.toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    if (ms < 0) return { text: `Closed ${label}`, soon: false };
    const hrs = ms / 36e5;
    const rel = hrs < 1 ? `in ${Math.max(1, Math.round(ms / 6e4))} min` : hrs < 48 ? `in ${Math.round(hrs)} h` : `in ${Math.round(hrs / 24)} days`;
    return { text: `Closes ${label} · ${rel}`, soon: hrs < 24 };
  }

  HP.views.auctions = view => {
    const s = HP.state;
    const active = s.auctions.filter(a => a.status === "watching" || a.status === "bid");
    const past = s.auctions.filter(a => !(a.status === "watching" || a.status === "bid"));
    view.append(h("p", { class: "ds-muted ds-small", style: { marginBottom: "var(--ds-space-3)" } },
      s.settings.tax_pct
        ? `Totals add the ${s.settings.premium_pct}% buyer's premium and ${s.settings.tax_pct}% tax. Change them in the menu.`
        : `Totals add the ${s.settings.premium_pct}% buyer's premium but no sales tax yet: set your local rate under Auction fees in the menu.`));
    view.append(h("div", { class: "ds-actions", style: { marginBottom: "var(--ds-space-4)" } },
      h("button", { type: "button", class: "ds-btn", onclick: () => auctionSheet(null) }, icon("plus"), "Watch a lot")));
    if (!active.length) {
      view.append(HP.empty({ art: "gavel", title: "Nothing on the watch list",
        text: "Add auction lots you're thinking of bidding on, with the most you'd pay." }));
    }
    for (const a of active) view.append(card(a));
    if (past.length) {
      view.append(h("section", { class: "ds-section" },
        h("button", { type: "button", class: "ds-btn ds-btn--quiet", "aria-expanded": String(showPast),
          onclick: () => { showPast = !showPast; HP.render(); } }, showPast ? "Hide past lots" : `Past lots (${past.length})`),
        showPast ? h("div", { class: "ds-gap-top" }, past.map(card)) : null));
    }
  };

  function card(a) {
    const w = when(a);
    const forWhat = a.item_id && HP.itemById.get(a.item_id) ? HP.itemById.get(a.item_id).name : a.for_item;
    const bid = h("input", { class: "ds-input", inputmode: "decimal", placeholder: "New bid", "aria-label": `New current bid for ${a.title}`, autocomplete: "off" });
    const live = a.status === "watching" || a.status === "bid";
    return h("article", { class: "ds-card auction" },
      h("div", { class: "auction__top" },
        h("div", {},
          a.url ? h("a", { class: "auction__title", href: a.url, target: "_blank", rel: "noopener noreferrer" }, a.title)
                : h("div", { class: "auction__title" }, a.title),
          h("div", { class: "auction__meta" }, [a.house, a.lot ? `Lot ${a.lot}` : "", a.room_id ? HP.roomName(a.room_id) : ""].filter(Boolean).join(" · "))),
        h("span", { class: TONE[a.status] }, LABEL[a.status])),
      forWhat ? h("div", { class: "ds-small" }, "For ", h("b", {}, forWhat)) : null,
      w ? h("div", { class: ["auction__when", w.soon && live && "auction__when--soon"] }, w.text) : null,
      h("div", { class: "bids" },
        bidBox("Current bid", a.current_bid, a.total_now),
        bidBox("Most you'll bid", a.max_bid, a.total_at_max)),
      a.notes ? h("p", { class: "ds-small", style: { whiteSpace: "pre-wrap" } }, a.notes) : null,
      live ? h("form", { class: "bid-form", onsubmit: async e => {
        e.preventDefault();
        const v = HP.parseMoney(bid.value);
        if (v === null || Number.isNaN(v)) { bid.focus(); toast("Type the bid as a number.", { kind: "bad" }); return; }
        await HP.act(() => api(`api/auctions/${a.id}`, { method: "PATCH", body: { current_bid: v } }),
          a.max_bid !== null && v > a.max_bid ? "Saved. That's over your max." : "Bid updated.");
      } }, bid, h("button", { type: "submit", class: "ds-btn" }, "Update")) : null,
      h("div", { class: "ds-actions" },
        live ? h("button", { type: "button", class: "ds-btn ds-btn--small ds-btn--primary", onclick: () => won(a) }, "Won it") : null,
        h("button", { type: "button", class: "ds-btn ds-btn--small", onclick: () => auctionSheet(a) }, icon("edit"), "Edit")));
  }

  function bidBox(label, v, total) {
    return h("div", { class: "bid" },
      h("div", { class: "bid__label" }, label),
      h("div", { class: "bid__value" }, v === null ? "—" : money(v)),
      total !== null ? h("div", { class: "bid__total" }, `${money(total)} with fees`) : null);
  }

  async function won(a) {
    const total = a.total_now;
    const it = a.item_id ? HP.itemById.get(a.item_id) : null;
    const ok = await confirm({ title: "Mark as won?", ok: "Won it",
      text: `Winning bid ${money(a.current_bid) || "not entered"}${total !== null ? `, about ${money(total)} with the premium and tax` : ""}.` +
            (it ? ` ${it.name} will be set to Bought at that total.` : "") });
    if (!ok) return;
    await HP.act(async () => {
      await api(`api/auctions/${a.id}`, { method: "PATCH", body: { status: "won" } });
      if (it) await api(`api/items/${it.id}`, { method: "PATCH", body: { status: "bought", paid: total, store: a.house || it.store } });
    }, it ? `Won. ${it.name} is Bought.` : "Marked as won.");
  }

  function auctionSheet(a) {
    const v = a || { title: "", url: "", house: "", lot: "", closes_at: null, current_bid: null, max_bid: null, room_id: HP.route.room || null,
                     item_id: null, for_item: "", status: "watching", notes: "" };
    const title = h("textarea", { class: "ds-textarea", rows: 2, autofocus: !a, placeholder: "e.g. Bookcase, 5 shelves, oak" });
    title.value = v.title;
    const url = h("input", { class: "ds-input", type: "url", inputmode: "url", value: v.url, placeholder: "https://" });
    const house = h("input", { class: "ds-input", value: v.house, placeholder: "e.g. Sample Auction House", autocomplete: "off" });
    const lot = h("input", { class: "ds-input", value: v.lot, autocomplete: "off" });
    const closes = h("input", { class: "ds-input", type: "datetime-local", value: v.closes_at || "" });
    const cur = HP.moneyInput(v.current_bid);
    const max = HP.moneyInput(v.max_bid);
    const room = h("select", { class: "ds-select" }, h("option", { value: "" }, "No room"),
      HP.state.rooms.map(r => h("option", { value: String(r.id), selected: r.id === v.room_id }, r.name)));
    const item = h("select", { class: "ds-select" });
    const fill = () => {
      const keep = item.value || (v.item_id ? String(v.item_id) : "");
      item.replaceChildren(h("option", { value: "" }, "Not one of my items"),
        ...(room.value ? HP.itemsIn(Number(room.value)).filter(i => i.status !== "dropped") : []).map(i => h("option", { value: String(i.id) }, i.name)));
      item.value = [...item.options].some(o => o.value === keep) ? keep : "";
    };
    room.addEventListener("change", fill);
    fill();
    const forItem = h("input", { class: "ds-input", value: v.for_item, placeholder: "What it would replace", autocomplete: "off" });
    const status = h("select", { class: "ds-select" }, Object.entries(LABEL).map(([k, l]) => h("option", { value: k, selected: k === v.status }, l)));
    const notes = h("textarea", { class: "ds-textarea", rows: 3, placeholder: "Condition, pick-up, what to check" });
    notes.value = v.notes;
    const err = h("p", { class: "ds-field__error", role: "alert", hidden: true });

    const save = h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: async () => {
      const f = { title: title.value.trim(), url: url.value.trim(), house: house.value.trim(), lot: lot.value.trim(),
                  closes_at: closes.value || null, current_bid: HP.parseMoney(cur.value), max_bid: HP.parseMoney(max.value),
                  room_id: room.value ? Number(room.value) : null, item_id: item.value ? Number(item.value) : null,
                  for_item: forItem.value.trim(), status: status.value, notes: notes.value.trim() };
      const problem = !f.title ? "Give the lot a name." : Number.isNaN(f.current_bid) || Number.isNaN(f.max_bid) ? "Bids should be numbers." :
        f.url && !/^https?:\/\//i.test(f.url) ? "A link starts with https://." : "";
      if (problem) { err.textContent = problem; err.hidden = false; return; }
      try {
        await api(a ? `api/auctions/${a.id}` : "api/auctions", { method: a ? "PATCH" : "POST", body: f });
        s.close();
        await HP.refresh();
        toast(a ? "Saved." : "On the watch list.");
      } catch (e) { err.textContent = e.message; err.hidden = false; }
    } }, a ? "Save" : "Watch it");

    const s = sheet({
      title: a ? "Auction lot" : "Watch a lot",
      body: h("div", {},
        HP.field("Lot", title), HP.field("Link", url),
        h("div", { class: "ds-field-row" }, HP.field("Auction house", house), HP.field("Lot number", lot)),
        HP.field("Closes", closes),
        h("div", { class: "ds-field-row" }, HP.field("Current bid", cur), HP.field("Most you'll bid", max)),
        HP.field("Room", room), HP.field("For item", item), HP.field("Or describe it", forItem),
        HP.field("Status", status), HP.field("Notes", notes), err),
      foot: h("div", { class: "ds-actions ds-actions--end" },
        a ? h("button", { type: "button", class: "ds-btn ds-btn--danger", style: { marginRight: "auto" }, onclick: async () => {
          if (!(await confirm({ title: "Remove this lot?", text: a.title, ok: "Remove", danger: true }))) return;
          s.close();
          await HP.act(() => api(`api/auctions/${a.id}`, { method: "DELETE" }), "Removed.");
        } }, icon("trash"), "Remove") : null,
        h("button", { type: "button", class: "ds-btn", onclick: () => s.close() }, "Cancel"), save),
    });
  }
})();
