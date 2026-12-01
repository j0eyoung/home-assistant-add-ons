/* House Projects: the menu sheet. Import (preview first, then add what's new or replace everything), a backup
   download, the sample house, and the auction fee settings. */
(function () {
  "use strict";
  const { h, icon, api, sheet, toast, confirm } = DS;

  HP.loadSample = async () => {
    await HP.act(() => api("api/sample", { method: "POST" }), r => toast(`Sample house added: ${r.rooms_new} rooms, ${r.items_new} items.`));
  };

  const n = (count, one, many) => `${count} ${count === 1 ? one : many}`;

  HP.dataSheet = () => {
    let data = null;
    let mode = "merge";
    const file = h("input", { type: "file", accept: ".json,application/json", class: "ds-sr-only", id: "hp-file" });
    const fileName = h("span", { class: "ds-muted ds-small" }, "No file chosen");
    const paste = h("textarea", { class: "ds-textarea", rows: 3, placeholder: "…or paste the file's text here", "aria-label": "Paste the import file" });
    const out = h("div", { "aria-live": "polite" });
    const doImport = h("button", { type: "button", class: "ds-btn ds-btn--primary", disabled: true, onclick: () => run() }, "Import");
    const radios = [
      ["merge", "Add what's new", "Rooms and items already here stay exactly as they are."],
      ["replace", "Replace everything", "Deletes what's here and loads the file. A backup is saved first."],
    ].map(([k, label, sub]) => h("label", { class: "radio" },
      h("input", { type: "radio", name: "hp-mode", value: k, checked: k === mode, onchange: () => { mode = k; preview(); } }),
      h("span", {}, label, h("small", {}, sub))));

    file.addEventListener("change", async () => {
      const f = file.files[0];
      if (!f) return;
      fileName.textContent = f.name;
      paste.value = "";
      try { read(await f.text()); } catch (e) { show([`Couldn't read the file: ${e.message}`]); }
    });
    paste.addEventListener("input", DS.debounce(() => { if (paste.value.trim()) read(paste.value); }, 400));

    function read(text) {
      try { data = JSON.parse(text); } catch { data = null; show(["That isn't valid JSON. Export from House Projects, or check the file."]); return; }
      preview();
    }

    function show(problems, more = 0) {
      doImport.disabled = true;
      out.replaceChildren(h("div", { class: "ds-banner ds-banner--bad plan" },
        h("div", {}, h("b", {}, "Can't import this file yet"), h("ul", { class: "problems" }, problems.map(p => h("li", {}, p)),
          more ? h("li", {}, `…and ${more} more`) : null))));
    }

    async function preview() {
      if (!data) return;
      try {
        const r = await api("api/import/preview", { method: "POST", body: { data, mode } });
        if (!r.ok) { show(r.problems, r.more); return; }
        const p = r.plan;
        const lines = mode === "replace"
          ? [`Removes what's here now: ${n(p.will_remove.rooms, "room", "rooms")}, ${n(p.will_remove.items, "item", "items")}, ${n(p.will_remove.auctions, "auction lot", "auction lots")}.`,
             `Loads ${n(p.rooms_new, "room", "rooms")}, ${n(p.items_new, "item", "items")}, ${n(p.measures_new, "measurement", "measurements")}, ${n(p.decisions_new, "decision", "decisions")} and ${n(p.auctions_new, "auction lot", "auction lots")}.`]
          : [`${n(p.rooms_new, "new room", "new rooms")}${p.rooms_matched ? `, ${p.rooms_matched} already here` : ""}.`,
             `${n(p.items_new, "new item", "new items")}${p.items_skipped ? `; ${p.items_skipped} already here ${p.items_skipped === 1 ? "is" : "are"} left alone` : ""}.`,
             `${n(p.measures_new, "measurement", "measurements")}, ${n(p.decisions_new, "decision", "decisions")}${p.decisions_skipped ? ` (${p.decisions_skipped} already logged)` : ""}.`,
             `${n(p.auctions_new, "auction lot", "auction lots")}${p.auctions_skipped ? ` (${p.auctions_skipped} already watched)` : ""}.`];
        out.replaceChildren(h("div", { class: ["ds-banner plan", mode === "replace" ? "ds-banner--warn" : "ds-banner--ok"] },
          h("div", {}, h("b", {}, "Ready to import"), h("ul", { class: "problems", style: { color: "inherit" } }, lines.map(l => h("li", {}, l))))));
        doImport.disabled = false;
        doImport.textContent = mode === "replace" ? "Replace everything" : "Import";
        doImport.classList.toggle("ds-btn--danger", mode === "replace");
      } catch (e) { show([e.message]); }
    }

    async function run() {
      if (mode === "replace" && !(await confirm({ title: "Replace everything?", text: "What's in the app now is deleted. A backup is saved in the add-on's folder first.", ok: "Replace", danger: true }))) return;
      doImport.setAttribute("aria-busy", "true");
      try {
        const r = await api("api/import", { method: "POST", body: { data, mode, confirm: mode === "replace" ? "replace" : undefined } });
        s.close();
        await HP.refresh();
        HP.go({ tab: "rooms" });
        toast(`Imported ${n(r.items_new, "item", "items")}.${r.backup ? " A backup of what was here is saved." : ""}`);
      } catch (e) { show([e.message]); }
      finally { doImport.removeAttribute("aria-busy"); }
    }

    const prem = h("input", { class: "ds-input", inputmode: "decimal", value: String(HP.state.settings.premium_pct) });
    const tax = h("input", { class: "ds-input", inputmode: "decimal", value: String(HP.state.settings.tax_pct) });

    const body = h("div", {},
      h("section", {},
        h("h3", {}, "Import"),
        h("p", { class: "ds-muted ds-small", style: { margin: "4px 0 12px" } }, "A House Projects file (.json): your list, or a backup from Download."),
        h("div", { class: "drop" },
          h("label", { for: "hp-file", class: "ds-btn" }, icon("upload"), "Choose a file"), " ", fileName, file),
        h("div", { class: "ds-gap-top" }, paste),
        h("div", { class: "ds-gap-top", role: "radiogroup", "aria-label": "How to import" }, radios),
        out,
        h("div", { class: "ds-actions ds-actions--end ds-gap-top" }, doImport)),
      h("section", { class: "sheet-section" },
        h("h3", {}, "Back up"),
        h("p", { class: "ds-muted ds-small", style: { margin: "4px 0 12px" } }, "Everything in one file you can import again."),
        h("a", { class: "ds-btn", href: "api/export", download: "" }, icon("download"), "Download a backup")),
      h("section", { class: "sheet-section" },
        h("h3", {}, "Auction fees"),
        h("div", { class: "ds-field-row", style: { marginTop: "8px" } }, HP.field("Buyer's premium %", prem), HP.field("Sales tax %", tax)),
        h("button", { type: "button", class: "ds-btn", onclick: async () => {
          const p = Number(prem.value), t = Number(tax.value);
          if (!(p >= 0 && p <= 100 && t >= 0 && t <= 100)) { toast("Use percentages from 0 to 100.", { kind: "bad" }); return; }
          await HP.act(() => api("api/settings", { method: "PUT", body: { premium_pct: p, tax_pct: t } }), "Saved.");
        } }, "Save fees")),
      h("section", { class: "sheet-section" },
        h("h3", {}, "Sample house"),
        h("p", { class: "ds-muted ds-small", style: { margin: "4px 0 12px" } }, "Three made-up rooms to try things on. Their names start with \"Sample:\" so they're easy to delete."),
        h("button", { type: "button", class: "ds-btn", onclick: async () => { s.close(); await HP.loadSample(); } }, "Add the sample house")),
      h("p", { class: "ds-muted ds-xs sheet-section" }, `House Projects ${document.body.dataset.version || ""}`));

    const s = sheet({ title: "Import, back up and settings", body });
  };
})();
