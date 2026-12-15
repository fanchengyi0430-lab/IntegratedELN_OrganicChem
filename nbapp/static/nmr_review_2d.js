/* Inspect measured coordinates separately from proposed endpoints. */
"use strict";
(() => {
const { h, put, nmrReview: R } = NB;
const ppm = x => x.toFixed(3);
const homo = kind => kind === "cosy" || kind === "dqfcosy";
const rules = kind => kind === "hsqc" ? [1] : [2, 3];
const coord = (tile, peak) => [(tile.xhi - peak.x) / (tile.xhi - tile.xlo), (peak.y - tile.ylo) / (tile.yhi - tile.ylo)];

// Two breadth-first traversals give every shortest route without enumerating ring paths.
R.pathCheck = (p, kind, start, end) => {
  const graph = new Map(p.atoms.map(a => [a.id, []]));
  for (const { a, b } of p.bonds) { graph.get(a).push(b); graph.get(b).push(a); }
  const distances = id => {
    const d = new Map([[id, 0]]), queue = [id];
    for (const u of queue) for (const v of graph.get(u)) {
      if (!d.has(v)) { d.set(v, d.get(u) + 1); queue.push(v); }
    }
    return d;
  };
  const from = distances(start), to = distances(end), length = from.get(end);
  const path = p.bonds.filter(({ a, b }) =>
    from.get(a) + to.get(b) + 1 === length || from.get(b) + to.get(a) + 1 === length);
  const depth = b => Math.min(from.get(b.a), from.get(b.b));
  const shared = path.filter(b => path.filter(other => depth(b) === depth(other)).length === 1);
  const count = length === undefined ? null : length + (homo(kind) ? 2 : 1);
  const distinct = !homo(kind) || start !== end || p.atoms[start - 1].hydrogens >= 2;
  return { count, fits: distinct && rules(kind).includes(count), shared: shared.map(b => b.id),
    possible: path.map(b => b.id), atoms: [start, end] };
};

function plot(tile, alt, peaks = [], pick) {
  const image = h("img", { src: "data:image/png;base64," + tile.png, alt });
  const cursor = h("span", { class: "nr-cross", hidden: true });
  const frame = h("div", { class: "nr-map" }, image, cursor);
  if (pick) {
    frame.classList.add("nr-picker");
    image.onclick = e => {
      const rect = image.getBoundingClientRect();
      const distance = peak => {
        const [x, y] = coord(tile, peak);
        return Math.hypot(e.clientX - rect.left - x * rect.width, e.clientY - rect.top - y * rect.height);
      };
      const closest = peaks.slice().sort((a, b) => distance(a) - distance(b))[0];
      if (closest && distance(closest) < 20) pick(closest.id);
    };
  }
  const mark = peak => {
    const [x, y] = coord(tile, peak);
    cursor.style.left = x * 100 + "%";
    cursor.style.top = y * 100 + "%";
    cursor.hidden = false;
  };
  const el = h("div", { class: "nr-plot" }, h("div", { class: "nr-y" }, h("span", {}, ppm(tile.ylo)), h("span", {}, ppm(tile.yhi))),
    frame, h("div", { class: "nr-x" }, h("span", {}, ppm(tile.xhi)), h("span", {}, ppm(tile.xlo))));
  return { el, mark };
}

// The reviewer chooses the matching acquisition explicitly. A nearby maximum
// is a visual comparison, never a new constraint or a change to the fit.
R.compareRegion = (view, kind, peak) => {
  const x = peak.f2_ppm, y = peak.f1_ppm;
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  const body = h("div", {});
  const toggle = h("details", {}, h("summary", {}, "Compare with a processed acquisition"), body);
  toggle.ontoggle = () => {
    if (!toggle.open) return;
    const choices = [...(view.reviewMaps?.values() || [])].filter(d => d.kind === kind.toLowerCase());
    if (!choices.length) return put(body, R.note("Process a matching acquisition under 2D correlations, then reopen this comparison."));
    const select = h("select", {}, h("option", { value: "" }, "Choose a matching sample"),
      choices.map((d, i) => h("option", { value: i }, d.sample + " · acq " + d.acq + " · " + d.kind.toUpperCase())));
    const display = h("div", {});
    select.onchange = () => {
      const data = choices[select.value];
      if (!data) return put(display);
      const contains = tile => coord(tile, { x, y }).every(t => t >= 0 && t <= 1);
      if (!contains(data.overview)) return put(display, R.note("The recorded position lies outside the map. Check the spectrum and referencing."));
      const distance = pk => Math.hypot((pk.x - x) * data.f2.mhz, (pk.y - y) * data.f1.mhz);
      const neighbour = data.peaks.filter(pk => contains(pk.tile)).sort((a,b) => distance(a) - distance(b))[0];
      const map = plot(neighbour?.tile || data.overview, "Position of " + peak.id + " in acquisition " + data.acq);
      map.mark({ x, y });
      put(display, map.el, R.note("The ring marks the evidence coordinate. " + (neighbour ?
        "Nearby candidate " + neighbour.id + " at " + ppm(neighbour.x) + " / " + ppm(neighbour.y) + " ppm." :
        "No candidate window covered this coordinate. Showing the overview.")),
        R.note("Check both references. This comparison leaves the assignment search unchanged."));
    };
    put(body, R.label("Processed acquisition", select), display);
  };
  return toggle;
};

function showPeaks(panel, view, p, data, saved) {
  const { kind, peaks } = data;
  const fig = R.diagram(p, chooseSite);
  const picker = h("select", {}, peaks.map(pk => h("option", { value: pk.id }, pk.id + " · " + ppm(pk.x) + " / " + ppm(pk.y) + " ppm")));
  const overview = plot(data.overview, kind.toUpperCase() + " overview", peaks, id => { picker.value = id; inspect(); });
  const region = h("div", { class: "nr-region" });
  const select = (filter, prompt) => h("select", {}, h("option", { value: "" }, prompt),
    p.atoms.filter(filter).map(a => h("option", { value: a.id }, a.label + " · " + a.hydrogens + "H")));
  const carrier = a => a.hydrogens > 0;
  const first = select(carrier, "Choose a site");
  const second = select(homo(kind) ? carrier : a => a.symbol === "C", "Choose a site");
  const notes = h("input", { type: "text", maxlength: 400, placeholder: "Overlap, alternative or assignment basis" });
  const explanation = h("div", { class: "nr-inspect", role: "status" });
  const list = h("div", {});
  const selected = () => peaks[picker.selectedIndex];
  const check = () => R.pathCheck(p, kind, Number(first.value), Number(second.value));
  const add = h("button", { onclick: save }, "Add interpretation");
  const previous = h("button", { onclick: () => { picker.selectedIndex--; inspect(); } }, "Previous");
  const next = h("button", { onclick: () => { picker.selectedIndex++; inspect(); } }, "Next");
  function chooseSite(id) {
    const target = !first.value || second.value ? first : second;
    if (![...target.options].some(o => o.value === String(id))) {
      return put(explanation, "Choose a site from the corresponding list of eligible atoms.");
    }
    if (target === first) second.value = "";
    target.value = String(id);
    update();
  }
  function update() {
    add.disabled = !first.value || !second.value;
    if (add.disabled) {
      fig.mark({ atoms: [Number(first.value), Number(second.value)] });
      return put(explanation, "Select the F2 proton carrier, then the F1 site on the drawing or in the lists.");
    }
    const path = check();
    fig.mark(path);
    put(explanation, h("strong", { class: "chip " + (path.fits ? "good" : "needed") },
      path.fits ? "Distance fits" : "Check interpretation"), " ",
      path.count === null ? "Disconnected fragments." : "Shortest path · " + path.count + (path.count === 1 ? " bond" : " bonds"),
      R.note(kind === "hsqc" ? "One-bond H–C check. Both selectors should identify the attached carbon." :
        homo(kind) ? "Checks two distinct protons on the same site or adjacent sites. Inspect diagonal and mirror signals." :
        "Checks two- and three-bond paths. Consider one-bond leakage and longer-range transfers separately."),
      path.possible.length > path.shared.length ? R.note("Dashed bonds occur on only some shortest paths.") : null);
  }
  function inspect() {
    const pk = selected();
    previous.disabled = picker.selectedIndex === 0;
    next.disabled = picker.selectedIndex === peaks.length - 1;
    overview.mark(pk);
    const detail = plot(pk.tile, "Local region around " + pk.id);
    detail.mark(pk);
    put(region, detail.el, h("div", {}, h("strong", {}, pk.id, " · S/N ", pk.snr.toFixed(1)),
      R.note("F2 " + ppm(pk.x) + " · F1 " + ppm(pk.y) + " ppm"), R.warnings(pk.flags)));
    first.value = second.value = notes.value = "";
    update();
  }
  function save() {
    const pk = selected(), path = check();
    const row = { peak: pk.id, x: pk.x, y: pk.y, note: notes.value.trim(), ...path };
    if (saved.some(x => x.peak === row.peak && x.atoms.join() === row.atoms.join())) {
      return put(explanation, "This pair is already in the list. Remove its entry before changing its note.");
    }
    saved.push(row);
    notes.value = "";
    drawList();
    put(explanation, "Added " + pk.id + ". You can add another interpretation for this peak.");
  }
  function drawList() {
    put(list, h("h3", {}, "Proposed interpretations · " + saved.length),
      saved.length ? R.table(["Peak", "F2 / F1 (ppm)", "Product sites", "Bonds", "Check", "Notes", ""], saved.map((row, i) => [
        h("button", { class: "runpick", onclick: () => {
          picker.value = row.peak; inspect();
          first.value = row.atoms[0]; second.value = row.atoms[1]; notes.value = row.note;
          update(); picker.focus();
        } }, row.peak), ppm(row.x) + " / " + ppm(row.y), row.atoms.map(id => R.atomLabel(p, id)).join(" → "),
        row.count ?? "–", row.fits ? "Distance fits" : "Review", row.note,
        h("button", { class: "quiet", "aria-label": "Remove interpretation " + (i + 1), onclick: () => {
          saved.splice(i, 1); drawList();
        } }, "Remove")
      ])) : R.note("Keep multiple interpretations if an endpoint is uncertain. Download or attach this acquisition’s review before leaving the page."));
  }
  picker.onchange = inspect;
  first.onchange = second.onchange = update;
  put(panel, h("div", { class: "nr-status row" }, h("strong", {}, kind.toUpperCase()),
    [data.mode, peaks.length + " candidate maxima", "S/N threshold " + data.threshold,
      "F2 " + data.f2.nucleus + " · F1 " + data.f1.nucleus + " (ppm)"].join(" · ")),
    R.warnings(data.warnings),
    h("div", { class: "nr-grid" }, h("div", {}, h("h3", {}, "Acquisition " + data.acq + " · " + data.sample),
      overview.el, R.note("Select near a maximum or use the peak list. Blue indicates positive or magnitude signal. Red indicates negative signal."),
      peaks.length ? [h("div", { class: "row" }, R.label("Peak · F2 / F1", picker), previous, next), region] : null),
      h("div", {}, h("h3", {}, "Proposed product"), fig.el,
        peaks.length ? [h("div", { class: "row" }, R.label("F2 · H attached to", first),
          R.label(homo(kind) ? "F1 · H attached to" : "F1 · Carbon", second)),
          explanation, h("div", { class: "row nr-controls" }, R.label("Notes (optional)", notes), add)] : null)),
    list, NB.nmrEvidenceActions(view, data.sample, () => ({ kind: "2d-review", product: p.provenance.product,
      spectrum: data, interpretations: saved })));
  if (peaks.length) inspect();
  drawList();
}

R.crossPeaks = (container, view, p, choices) => {
  if (!choices.length) return put(container, h("p", {}, "No 2D acquisition in the linked samples. Link a Bruker HSQC, HMBC or COSY folder, or choose Check evidence record."), R.diagram(p).el);
  const select = h("select", {}, choices.map((a, i) => h("option", { value: i }, a.sample + " · acq " + a.acq + " · " + a.pulse)));
  const panel = h("div", {}), cache = new Map();
  const run = h("button", { class: "primary", onclick: async () => {
    run.disabled = select.disabled = true;
    const a = choices[select.selectedIndex];
    put(panel, h("p", { role: "status" }, "Processing the selected 2D acquisition locally…"));
    try {
      const data = await R.request(view, "2d", { folder: a.folder, acq: a.acq });
      view.reviewMaps ??= new Map();
      view.reviewMaps.set(a, data);
      const current = cache.get(a);
      const saved = current?.saved || [];
      const sameSource = current && NB.same(current.data.processing.files, data.processing.files);
      if (saved.length && (!sameSource || saved.some(row =>
        !data.peaks.some(pk => pk.id === row.peak && pk.x === row.x && pk.y === row.y)))) {
        if (!confirm("The source or peak coordinates changed. Discard the previous interpretations and start again?")) {
          showPeaks(panel, view, p, current.data, saved);
          panel.prepend(R.warnings(["Previous snapshot. Save your notes, then process the updated acquisition."]));
          return;
        }
        saved.length = 0;
      }
      cache.set(a, { data, saved });
      showPeaks(panel, view, p, data, saved);
    } catch (e) { put(panel, R.error(e)); }
    finally { run.disabled = select.disabled = false; }
  } }, "Process acquisition");
  select.onchange = () => {
    const cached = cache.get(choices[select.selectedIndex]);
    if (!cached) put(panel, R.diagram(p).el);
    else showPeaks(panel, view, p, cached.data, cached.saved);
  };
  put(container, h("div", { class: "row nr-controls" }, R.label("Linked sample and acquisition", select), run),
    R.note("Inspect candidate cross-peaks and check individual coupling distances. Use Check evidence record to test assignments together."), panel);
  select.onchange();
};
})();
