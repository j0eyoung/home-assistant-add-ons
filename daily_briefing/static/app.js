(function () {
  "use strict";
  var grid = document.getElementById("grid");
  var statusEl = document.getElementById("status");
  var dateEl = document.getElementById("date");
  var buttons = document.querySelectorAll("[data-view]");
  // Today or Week; the address keeps it (#week), so a bookmark or a reload opens the same view
  var view = location.hash === "#week" ? "week" : "today";

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function card(s) {
    var c = el("section", "card " + s.status);
    c.appendChild(el("h2", null, s.title));
    c.appendChild(el("div", "head", s.headline));
    var ul = el("ul");
    // the first line repeats the headline for most sections; Today's first line is the date, shown in the page header
    (s.lines || []).forEach(function (l, i) {
      if (i === 0 && (s.key === "today" || (l && s.headline.indexOf(l) === 0))) return;
      var li = el("li", l ? null : "gap", l);
      ul.appendChild(li);
    });
    c.appendChild(ul);
    return c;
  }

  function updated(d) {
    var t = new Date(d.updated);
    return "Updated " + (isNaN(t) ? d.updated : t.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
  }

  function render(d) {
    if (view === "week") {
      dateEl.textContent = d.label;
      statusEl.textContent = "This week · " + updated(d);
    } else {
      dateEl.textContent = d.date;
      statusEl.textContent = updated(d);
    }
    grid.textContent = "";
    d.sections.forEach(function (s) { grid.appendChild(card(s)); });
  }

  var asked = 0;
  function load() {
    var mine = ++asked, want = view;
    fetch(want === "week" ? "api/week" : "api/briefing", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { if (mine === asked) render(d); })   // a switch while this was loading wins
      .catch(function () { if (mine === asked) statusEl.textContent = "Cannot reach the add-on. Retrying…"; });
  }

  function show(v) {
    view = v;
    buttons.forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.view === v)); });
    if (history.replaceState) history.replaceState(null, "", v === "week" ? "#week" : location.pathname + location.search);
    grid.textContent = "";
    statusEl.textContent = "Loading…";
    load();
  }

  buttons.forEach(function (b) {
    b.addEventListener("click", function () { if (b.dataset.view !== view) show(b.dataset.view); });
  });
  show(view);
  setInterval(load, 30000);

  document.getElementById("copy").addEventListener("click", function () {
    fetch("api/dashboard.yaml").then(function (r) { return r.text(); }).then(function (txt) {
      return navigator.clipboard.writeText(txt);
    }).then(function () {
      var c = document.getElementById("copied");
      c.hidden = false;
      setTimeout(function () { c.hidden = true; }, 2500);
    }).catch(function () { statusEl.textContent = "Could not copy. Open api/dashboard.yaml and copy it by hand."; });
  });
})();
