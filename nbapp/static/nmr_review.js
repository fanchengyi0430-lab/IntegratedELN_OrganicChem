/* Optional local analyses. An attachment is the only record write on this page. */
"use strict";
(() => {
const { h, put } = NB;
const R = NB.nmrReview = {};
R.label = (name, control) => h("label", { class: "nr-field" }, name, control);
R.note = text => h("p", { class: "small muted" }, text);
R.error = e => h("p", { class: "banner err", role: "alert" }, e.message || String(e));
R.warnings = rows => rows?.length ? h("ul", { class: "nr-warnings" }, rows.map(s => h("li", {}, s))) : null;
R.table = (columns, rows) => h("div", { class: "tablewrap nr-table" },
  h("table", {}, h("thead", {}, h("tr", {}, columns.map(label => h("th", { scope: "col" }, label)))),
    h("tbody", {}, rows.map(row => h("tr", {}, row.map(cell => h("td", {}, cell)))))));
R.request = (view, action, payload = {}) => NB.capi("POST", "/nmr/review/" + action,
  { ...payload, exp: view.record.id, hash: view.meta.hash });
R.download = (file, name) => {
  const a = h("a", { href: URL.createObjectURL(file), download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
};

NB.nmrEvidenceActions = function(view, sample, getter) {
  const id = view.record.id, feedback = h("span", { role: "status", class: "small" });
  const prepare = () => {
    const data = getter();
    const snapshot = { format: "nbapp-nmr-review/1", experiment: id, sample: sample || null,
      saved: new Date().toISOString(), status: "Working evidence", data };
    return new Blob([JSON.stringify(snapshot, null, 2)], { type: "application/json" });
  };
  const name = id + "-NMR-review.json";
  const attach = h("button", { onclick: async () => {
    try {
      const file = prepare();
      const query = new URLSearchParams({ name, kind: "report", sample: sample || "", hash: view.meta.hash,
        note: "NMR review · working evidence" });
      attach.disabled = true;
      put(feedback, "Attaching…");
      const saved = await NB.capi("POST", "/record/" + id + "/attach?" + query, file);
      view.meta.hash = saved.hash;
      NB.state.index = null;
      put(feedback, "Attached as ", h("a", { href: NB.fileUrl(saved.attachment.path), target: "_blank", rel: "noopener" },
        saved.attachment.path.split("/").pop()));
    } catch (e) { put(feedback, R.error(e)); }
    finally { attach.disabled = false; }
  } }, "Attach review to experiment");
  return h("div", { class: "nr-actions noprint" }, h("div", { class: "row" },
    h("button", { class: "quiet", onclick: () => {
      try { R.download(prepare(), name); } catch (e) { put(feedback, R.error(e)); }
    } }, "Download review JSON"), attach, feedback),
    R.note("Attaching saves a working report with this experiment. Characterization and yields stay unchanged."));
};

function missing(component) {
  return h("div", { class: "banner" }, h("div", {}, h("strong", {}, component + " is unavailable."),
    h("p", {}, "Check the NMR to compound folder beside the notebook and its Python environment. ",
      h("a", { href: "/help/README.md", target: "_blank", rel: "noopener" }, "Setup instructions"))));
}

function productPane(view, options, mode, panel) {
  if (!options.products.length) return put(panel, h("p", {}, "Save a product structure on the ",
    h("a", { href: "#/exp/" + view.record.id + "/edit" }, "experiment edit page"), " to check its assignments."));
  if (!options.available.product || (mode === "2d" && !options.available.two)) return put(panel, missing("NMR Structure"));
  const choice = h("select", {}, options.products.map(p => h("option", { value: p.id }, p.id + " · " + p.name)));
  const body = h("div", {}), pages = new Map();
  const change = async () => {
    const selected = options.products[choice.selectedIndex];
    if (pages.has(selected.id)) return put(body, pages.get(selected.id));
    const page = h("div", {}, h("p", { role: "status" }, "Numbering the product…"));
    put(body, page);
    pages.set(selected.id, page);
    try {
      const product = await R.request(view, "product", { product: selected.id });
      const content = h("div", {});
      put(page, selected.mismatch ? R.warnings(["The saved material differs from the scheme. This check uses the material."]) : null,
        h("details", { class: "nr-smiles" }, h("summary", {}, NB.formula(product.formula), " · Product structure source"),
          h("code", {}, selected.smiles), R.note("Atom numbers follow the saved SMILES order.")), content);
      if (mode === "2d") R.crossPeaks(content, view, product, options.choices.filter(c => c.dimension === 2));
      else R.checkRecord(content, view, product);
    } catch (e) {
      pages.delete(selected.id);
      put(page, R.error(e), h("button", { onclick: change }, "Retry"));
    }
  };
  choice.onchange = change;
  put(panel, R.label("Notebook product", choice), body);
  change();
}

NB.routes.push([/^#\/nmr-review\/(EXP-\d+)$/, async function(id) {
  const seq = NB.routeSeq;
  const view = await NB.capi("GET", "/record/" + id);
  const area = h("section", { class: "nr-review" }, h("p", { role: "status" }, "Checking linked acquisitions…"));
  NB.setView(NB.experimentHead(view, "NMR review", [
    h("a", { href: "#/si/" + id }, "SI draft"), h("a", { href: "#/exp/" + id }, "Experiment " + NB.expNo(id))]), area);
  try {
    const [options, capability] = await Promise.all([R.request(view, "options"), NB.capi("GET", "/nmr/meta")]);
    if (seq !== NB.routeSeq) return;
    const one = options.choices.filter(c => c.dimension === 1);
    const modes = [["1d", "1D signals"], ["2d", "2D correlations"], ["record", "Check evidence record"]];
    const buttons = h("div", { class: "row nr-modes", role: "group", "aria-label": "Analysis" });
    const panels = new Map();
    const show = mode => {
      for (const b of buttons.children) b.setAttribute("aria-pressed", String(b.value === mode));
      for (const [key, panel] of panels) panel.hidden = key !== mode;
      if (panels.has(mode)) return;
      const panel = h("section", { "aria-label": modes.find(pair => pair[0] === mode)[1] });
      panels.set(mode, panel);
      area.append(panel);
      if (mode !== "1d") return productPane(view, options, mode, panel);
      if (!one.length) return put(panel, h("p", {}, "Link a Bruker ¹H, ¹³C or ¹⁹F acquisition on the experiment page to review signals."));
      if (!options.available.one) return put(panel, missing("Enhanced 1D analysis"));
      NB.nmrReview1D(panel, view, one, capability);
    };
    for (const [key, text] of modes) buttons.append(h("button", { value: key, onclick: () => show(key) }, text));
    put(area, buttons, R.warnings(options.warnings));
    show(one.length ? "1d" : options.choices.length ? "2d" : "record");
  } catch (e) {
    if (seq === NB.routeSeq) put(area, R.error(e));
  }
}]);
})();
