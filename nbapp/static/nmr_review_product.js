/* Product numbering is independent of labels in the supplied evidence. */
"use strict";
(() => {
const { h, put, nmrReview: R } = NB;
const svg = (tag, attrs) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, val] of Object.entries(attrs)) node.setAttribute(name, val);
  return node;
};
const label = (p, id) => p.atoms[id - 1]?.label || "–";
const bondLabel = (p, b) => label(p, b.a) + "–" + label(p, b.b);
R.atomLabel = label;
R.bondLabel = bondLabel;
R.diagram = (p, onAtom, onBond) => {
  const overlay = svg("svg", { viewBox: [0, 0, p.width, p.height].join(" "), "aria-hidden": true });
  const el = h("div", { class: "nr-drawing" }, h("img", { src: p.png, alt: "Numbered product " + p.smiles }), overlay);
  const xy = id => [p.atoms[id - 1].x * p.width, p.atoms[id - 1].y * p.height];
  const lines = p.bonds.map(b => {
    const [x1, y1] = xy(b.a), [x2, y2] = xy(b.b);
    const line = svg("line", { x1, y1, x2, y2 });
    if (onBond) line.addEventListener("click", () => onBond(b.id));
    else line.style.pointerEvents = "none";
    overlay.append(line);
    return line;
  });
  const sites = p.atoms.map(a => {
    const [cx, cy] = xy(a.id);
    const dot = svg("circle", { cx, cy, r: 16 });
    if (onAtom) dot.addEventListener("click", () => onAtom(a.id));
    else dot.style.pointerEvents = "none";
    overlay.append(dot);
    return dot;
  });
  function mark({ atoms = [], shared = [], possible = [], bond = null } = {}) {
    sites.forEach((s, i) => s.setAttribute("class", atoms.includes(p.atoms[i].id) ? "site" : ""));
    lines.forEach((l, i) => {
      const id = p.bonds[i].id;
      l.setAttribute("class", id === bond ? "selected" : shared.includes(id) ? "shared" : possible.includes(id) ? "possible" : "");
    });
  }
  return { el, mark };
};

function readingTable(view, p, report) {
  const readings = report.readings;
  const mapped = report.status === "compatible";
  const bond = h("select", {}, h("option", { value: "" }, "All readings"),
    p.bonds.map(b => h("option", { value: b.id }, bondLabel(p, b))));
  const choose = h("select", {});
  const details = h("div", { class: "nr-inspect", "aria-live": "polite" });
  const diagram = R.diagram(p, null, mapped ? id => { bond.value = String(id); filter(); } : null);
  const render = () => {
    const chosen = readings[Number(choose.value)];
    const active = Number(bond.value);
    if (choose.selectedIndex < 0 || !chosen) {
      diagram.mark({ bond: active });
      return put(details, "No fitting included path crosses this bond in the displayed assignment.");
    }
    const r = chosen;
    diagram.mark({ atoms: r.sites, shared: r.shared, possible: r.possible, bond: active });
    const names = ids => ids.map(id => bondLabel(p, p.bonds.find(b => b.id === id))).join(", ");
    const conditional = r.possible.filter(id => !r.shared.includes(id));
    put(details, h("h3", {}, r.id, " · ", r.ends),
      h("p", {}, r.used ? "Included in check" : "Held out of check", " · ", r.status),
      r.peaks.map(pk => [h("p", {}, pk.spectrum, " · ", pk.id, " · F2 ", pk.f2_ppm ?? "–", " / F1 ", pk.f1_ppm ?? "–", " ppm"),
        R.compareRegion(view, r.experiment, pk)]),
      h("p", {}, "Allowed bond counts ", r.allowed.join(", ") || "–",
        r.fits.length ? " · Fitting counts " + r.fits.join(", ") : ""),
      r.paths.map(route => h("p", { class: "small" }, route.from, " → ", route.to, " · ",
        route.bonds, route.bonds === 1 ? " bond" : " bonds", route.fits ? " · fits" : " · outside range")),
      r.shared.length ? h("p", {}, h("strong", {}, "All fitting paths "), names(r.shared)) : null,
      conditional.length ? h("p", {}, h("strong", {}, "Some paths only "), names(conditional)) : null,
      R.note("Reading labels come from the evidence file. Bond and atom labels refer to the numbered product."));
  };
  function filter() {
    const id = Number(bond.value);
    put(choose, readings.flatMap((r, i) => !id || (r.used && (r.possible.includes(id) || r.shared.includes(id)))
      ? [h("option", { value: i }, [r.id, r.experiment.toUpperCase(), r.ends, r.used ? "" : "(held out)"].filter(Boolean).join(" · "))] : []));
    choose.disabled = !choose.options.length;
    render();
  }
  choose.onchange = render;
  bond.onchange = filter;
  filter();
  const assignments = report.assignments.map(a => {
    const focus = h("button", { class: "runpick", onclick: () => {
      bond.value = ""; filter();
      choose.selectedIndex = -1;
      diagram.mark({ atoms: a.atoms });
      put(details, h("h3", {}, a.id, " → ", a.atoms.map(id => label(p, id)).join(", ")),
        h("p", {}, "Possible product sites ", a.possible.map(id => label(p, id)).join(", ") || "unresolved"),
        R.note("Select a reading to return to correlation paths."));
      diagram.el.scrollIntoView({ block: "nearest" });
    } }, a.id);
    return [focus, a.shift_ppm ?? "–", (a.protons || []).map(h => h.id + " (" + (h.shift_ppm ?? "–") + ")").join(", ") || "–",
      a.atoms.map(id => label(p, id)).join(", ") || "–", a.fixed ? "Fixed by this check" :
        a.possible.map(id => label(p, id)).join(", ") || "Unresolved"];
  });
  return h("div", {}, h("div", { class: "nr-grid" },
    h("div", {}, diagram.el, mapped ? R.note("Select a bond to filter the readings. Solid lines cross all fitting paths. Dashed lines cross a subset.") : null),
    h("div", {}, mapped ? R.label("Product bond", bond) : null, R.label("Evidence reading", choose), details)),
    assignments.length ? [h("h3", {}, "Assignments in one compatible map"),
      R.table(["Evidence site", "δ (ppm)", "Attached H (ppm)", "Product site", "Alternatives"], assignments)] : null);
}

function results(view, p, record, fileName, report) {
  const verdict = { compatible: "Compatible with the included readings", conflict: "Conflicting evidence", incomplete: "Incomplete check" };
  const color = { compatible: "good", conflict: "blocking", incomplete: "needed" };
  return h("div", {}, h("div", { class: "nr-status row", role: "status" },
    h("strong", { class: "chip " + color[report.status] }, verdict[report.status]),
    h("span", {}, report.mapping_count != null && report.complete ? "Carbon mappings · " + report.mapping_count : "Full mapping count unavailable"),
    h("span", {}, report.source_case), report.formula ? h("span", {}, NB.formula(report.formula)) : null),
    R.note("The search uses atom counts and coupling paths. A compatible map alone cannot establish identity or stereochemistry. Check both sample and acquisition labels."),
    R.warnings(report.warnings),
    report.conflicts.length ? h("p", {}, "Conflicting reading sets ", report.conflicts.map(ids => ids.join(" + ")).join(" / ")) : null,
    readingTable(view, p, report),
    NB.nmrEvidenceActions(view, "", () => ({ kind: "structure-check", fileName, record, report })));
}

R.checkRecord = (container, view, p) => {
  const input = h("input", { type: "file", accept: ".json,application/json" });
  const output = h("div", {}, R.diagram(p).el);
  const run = h("button", { class: "primary", disabled: true, onclick: async () => {
    const file = input.files[0];
    if (!file) return;
    run.disabled = input.disabled = true;
    put(output, h("p", { role: "status" }, "Testing assignments against the saved product…"));
    try {
      if (file.size > 16 * 1024 * 1024) throw new Error("Choose an evidence file under 16 MB.");
      const raw = JSON.parse(await file.text());
      const record = raw?.format === "nbapp-nmr-review/1" ? raw.data?.record : raw;
      if (!Array.isArray(record?.correlations)) throw new Error("Choose an NMR Structure record.json or a downloaded structure check.");
      if (new Blob([JSON.stringify(record)]).size > 5 * 1024 * 1024 - 1024) throw new Error("The evidence record itself must fit within 5 MB.");
      const report = await R.request(view, "verify", { product: p.provenance.product.id, record });
      put(output, results(view, p, record, file.name, report));
    } catch (e) { put(output, R.error(e)); }
    finally { run.disabled = input.disabled = false; }
  } }, "Check product");
  input.onchange = () => { run.disabled = !input.files.length; put(output, R.diagram(p).el); };
  put(container, h("p", {}, "Choose an NMR Structure record.json for this sample. The notebook checks its correlations against the selected product."),
    h("div", { class: "row nr-controls" }, R.label("Evidence file", input), run), output);
};
})();
