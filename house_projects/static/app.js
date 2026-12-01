/* House Projects: start-up, the tab bar and the hash router (#rooms, #room/5, #shop, #measure, #auctions, #money). */
(function () {
  "use strict";
  const { h, icon } = DS;
  const view = document.getElementById("view");
  const back = document.getElementById("back");
  const title = document.getElementById("title");
  const menu = document.getElementById("menu");

  const TABS = [
    { id: "rooms", label: "Rooms", icon: "house" },
    { id: "shop", label: "Shop", icon: "bag" },
    { id: "measure", label: "Measure", icon: "ruler" },
    { id: "auctions", label: "Auctions", icon: "gavel" },
    { id: "money", label: "Money", icon: "chart" },
  ];

  back.append(icon("back"));
  menu.append(icon("more"));
  back.addEventListener("click", () => HP.go({ tab: "rooms" }));
  menu.addEventListener("click", () => HP.state && HP.dataSheet());

  function parse() {
    const m = location.hash.match(/^#room\/(\d+)$/);
    if (m) return { tab: "rooms", room: Number(m[1]) };
    const t = location.hash.slice(1);
    return { tab: TABS.some(x => x.id === t) ? t : "rooms", room: null };
  }

  HP.go = route => {
    const hash = route.room ? `#room/${route.room}` : `#${route.tab}`;
    if (location.hash !== hash) location.hash = hash;
    else { HP.route = route; HP.render(); }
  };

  function tabs() {
    const s = HP.state;
    return TABS.map(t => ({ ...t, count: !s ? 0 : t.id === "shop" ? HP.shopCount() : t.id === "measure" ? HP.measureCount()
      : t.id === "auctions" ? HP.auctionCount() : 0 }));
  }
  const bar = DS.tabbar(document.getElementById("tabs"), tabs(), HP.route.tab, id => HP.go({ tab: id }));

  let lastKey = "";
  HP.render = () => {
    if (!HP.state) return;
    const r = HP.route;
    const key = r.room ? `room/${r.room}` : r.tab;
    const y = key === lastKey ? window.scrollY : 0;
    const room = r.room ? HP.roomById.get(r.room) : null;
    back.hidden = !r.room;
    const t = HP.state.totals;
    const toBuy = HP.shopCount();
    title.replaceChildren(room ? room.name : "House Projects",
      h("span", { class: "ds-header__sub", id: "subtitle" },
        room ? `${HP.itemsIn(room.id).filter(i => i.status !== "dropped").length} items` :
        HP.state.rooms.length ? `${toBuy} to buy · ${DS.money(t.left, { whole: true }) || "$0"} left` : ""));
    document.title = room ? `${room.name} · House Projects` : "House Projects";
    bar.update(tabs());
    bar.select(r.tab);
    const fresh = h("div", {});
    if (r.room) HP.views.room(fresh, r.room);
    else HP.views[r.tab](fresh);
    view.replaceChildren(...fresh.childNodes);
    HP.tripbar();
    if (key !== lastKey) view.focus({ preventScroll: true });
    lastKey = key;
    window.scrollTo(0, y);
  };

  window.addEventListener("hashchange", () => { HP.route = parse(); HP.render(); });

  async function start() {
    HP.route = parse();
    try {
      await HP.load();
      HP.render();
      HP.flush();
    } catch (e) {
      view.replaceChildren(HP.empty({ art: "house", title: "Can't reach House Projects", text: e.message,
        actions: [h("button", { type: "button", class: "ds-btn ds-btn--primary", onclick: start }, "Try again")] }));
    }
  }
  start();
})();
