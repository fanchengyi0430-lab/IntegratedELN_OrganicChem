/* Optional second pass over the notebook's processed spectrum. */
"use strict";
(function () {
const h = NB.h;
const nuclei = { "1H": "¹H", "13C": "¹³C", "19F": "¹⁹F" };
const button = (text, onclick, attrs) => h("button", { type: "button", class: "quiet", onclick, ...attrs }, text);
const fixed = (v, places = 3) => Number(v).toFixed(places);
const shift = r => fixed(r.center_ppm);
const jText = r => r.j_hz.split("|").filter(Boolean).map(j => fixed(j, 1)).join(", ");
const readable = s => s.replaceAll("_", " ").replaceAll("|", ", ").replaceAll("; ", " · ");

function concerns(row) {
  const warnings = [];
  if (row.disposition !== "main") warnings.push("Minor or unscaled");
  if (row.flag) warnings.push(readable(row.flag));
  if (row.possible_impurities.length) warnings.push("Possible " + row.possible_impurities.join(", "));
  if (/overlap|additional_weak/.test(row.ambiguity)) warnings.push("Check overlap");
  if (/boundary|spectrum_edge/.test(row.ambiguity)) warnings.push("Check edges");
  if (/clipping/.test(row.ambiguity)) warnings.push("Possible clipping");
  return warnings.join(" · ");
}

function signal(row, proton, scaled) {
  const delta = fixed(row.center_ppm, 2);
  if (!proton) return delta;
  const parts = [row.multiplicity];
  if (row.j_hz) parts.push("J = " + jText(row) + " Hz");
  if (scaled != null && scaled > 0) parts.push((scaled < .01 ? "<0.01" : fixed(scaled, 2)) + "H");
  return delta + " (" + parts.join(", ") + ")";
}

function review(result, view, a, data) {
  const { nucleus, mhz, solvent, processing, reference, regions, audit } = data;
  const proton = nucleus === "1H", name = nuclei[nucleus];
  const source = processing.source === "fid" ? "raw FID" : "TopSpin";
  const title = name + " NMR (" + Math.round(mhz) + " MHz" + (solvent ? ", " + solvent : "") + ")";
  const peaks = new Map(data.peaks.map(p => [p.line_id, p]));
  const details = h("div", { class: "n1-details", "aria-live": "polite" });
  const entries = [];
  let focus = null, invalid = false;
  const panel = NB.spectrumPanel({
    folder: a.folder, acq: a.acq,
    processing: () => ({ source: processing.source, review_version: data.provenance?.version }),
    onSpectrumError: () => { invalid = true; refresh(); },
    reference: () => !!reference,
    regions: () => focus ? [{ hi: focus.ppm_high, lo: focus.ppm_low, kind: "product", label: focus.region_id }] : []
  });
  function inspect(r) {
    focus = r;
    for (const row of entries) row.zoom.setAttribute("aria-pressed", String(row.r === r));
    const pad = Math.max(8 / mhz, (r.ppm_high - r.ppm_low) * 0.6);
    panel.setView(r.ppm_low - pad, r.ppm_high + pad);
    const lines = r.line_ids.split("|").map(id => peaks.get(id));
    NB.put(details,
      h("strong", {}, r.region_id + " · " + fixed(r.ppm_high, 4) + "–" + fixed(r.ppm_low, 4) + " ppm"),
      h("p", {}, "Peaks at " + lines.map(p => fixed(p.ppm, 4)).join(", ") + " ppm. " + r.pattern_evidence),
      r.ambiguity && h("p", { class: "n1-note" }, readable(r.ambiguity)),
      h("details", {}, h("summary", {}, "Inspect individual peaks"),
        lines.map(p => h("div", {}, p.line_id + " · " + fixed(p.ppm, 5) + " ppm · S/N " + fixed(p.snr, 1) +
          (p.fwhm_hz ? " · FWHM " + fixed(p.fwhm_hz, 2) + " Hz" : "") +
          (p.flag ? " · " + readable(p.flag) : "") +
          (r.additional_line_ids.split("|").includes(p.line_id) ? " · outside fit" : "")))));
  }

  const ref = h("select", { "aria-label": "Reference region" }, h("option", { value: "" }, "Select a region"),
    regions.filter(r => r.integral_area > 0).map(r => h("option", { value: r.region_id },
      r.region_id + " · " + shift(r) + " ppm" + (concerns(r) ? " · check" : ""))));
  const count = h("input", { type: "number", min: 1, step: 1, "aria-label": "Reference proton count" });
  const scaleHint = h("span", { class: "small muted", role: "status" });
  const draft = h("textarea", { rows: 3, "aria-label": "Edit the proposed characterization",
    placeholder: "Include signals above to draft a line." });
  const info = h("p", { class: "small muted", role: "status" });
  const reset = button("Rebuild from included signals", () => refresh(true));
  let previous = "", editedFrom = null, evidence = {};
  const send = button("Copy to characterization editor", () => {
    const scale = evidence.reference;
    const basis = [a.sample, "acq " + a.acq, source,
      reference ? "solvent correction " + fixed(reference.correction, 4) + " ppm" : "as processed",
      scale && (scale.region + " at " + shift(regions.find(r => r.region_id === scale.region)) +
        " ppm scaled to " + scale.count + "H")].filter(Boolean).join(", ");
    NB.proposal = { case: NB.state.case, id: view.record.id, hash: view.meta.hash,
      line: draft.value.trim(), basis: "Drafted from 1D review (" + basis + ")." };
    location.hash = "#/exp/" + view.record.id + "/edit";
  }, { class: "primary" });

  // Preserve manual edits through re-scaling, but never send them under a new
  // reference or selection until the user has reconciled the changed draft.
  function refresh(rebuild = false) {
    const anchor = regions.find(r => r.region_id === ref.value);
    const known = Number(count.value);
    const scaled = anchor && Number.isSafeInteger(known) && known > 0;
    const incomplete = !!(ref.value || count.value) && !scaled;
    const selected = [], fragments = [], integrals = {};
    for (const { r, include, amount } of entries) {
      const value = scaled ? r.integral_area / anchor.integral_area * known : null;
      if (scaled) integrals[r.region_id] = value;
      amount.textContent = value == null ? "—" : fixed(value, 2);
      if (!include.checked) continue;
      selected.push(r.region_id);
      fragments.push(signal(r, proton, value));
    }
    const scale = scaled ? { region: ref.value, count: known } : null;
    const state = JSON.stringify([selected, scale]);
    const suggestion = fragments.length ? title + " δ " + fragments.join(", ") + "." : "";
    if (rebuild || draft.value === previous || draft.value === suggestion) {
      draft.value = suggestion;
      editedFrom = null;
    } else if (editedFrom == null) editedFrom = state;
    previous = suggestion;
    const stale = editedFrom != null && editedFrom !== state;
    reset.disabled = editedFrom == null;
    draft.disabled = !fragments.length && !draft.value;
    const multiline = /[\r\n]/.test(draft.value.trim());
    send.disabled = invalid || stale || incomplete || !selected.length || !draft.value.trim() || multiline;
    scaleHint.textContent = incomplete ? "Choose a region and enter a positive whole proton count." :
      scaled ? "Scaled integrals are estimates." + (concerns(anchor) ? " Check the reference for overlap." : "") :
        "No proton counts until a reference and count are supplied.";
    scaleHint.className = "small " + (incomplete || (scaled && concerns(anchor)) ? "n1-note" : "muted");
    info.textContent = invalid ? "The matching trace is unavailable. Review the signals again." :
      stale ? "The selection or reference changed. Keep a copy of any edits before rebuilding." :
      multiline ? "Enter one line for this spectrum." :
      selected.length + " of " + regions.length + " included. Correct the draft before copying. The editor appends it for review.";
    evidence = { reference: scale, scaled_integrals: integrals, included: selected,
      suggested_line: suggestion, draft: draft.value.trim(), needs_review: true, selection_changed: stale, trace_unavailable: invalid };
  }
  draft.oninput = () => refresh();
  ref.onchange = count.oninput = () => refresh();
  const rows = regions.map(r => {
    const label = r.region_id + " at " + shift(r) + " ppm";
    const include = h("input", { type: "checkbox", "aria-label": "Include " + label, onchange: () => refresh() });
    const zoom = button(shift(r), () => inspect(r),
      { class: "runpick", "aria-pressed": "false", "aria-label": "Inspect " + label });
    const amount = h("td", { class: "num" });
    entries.push({ r, include, zoom, amount });
    return h("tr", {}, h("td", {}, include), h("td", {}, r.region_id), h("td", { class: "num" }, zoom),
      proton ? [h("td", {}, r.multiplicity), h("td", {}, jText(r) || "—"),
        h("td", { class: "num" }, r.integral_area.toPrecision(4)), amount] : null,
      h("td", { class: "small n1-note" }, concerns(r)));
  });
  const table = h("div", { class: "n1-scroll", tabindex: 0, role: "region", "aria-label": "Detected signals" },
    h("table", {}, h("thead", {}, h("tr", {},
      ["Use", "Region", "δ (ppm)", ...(proton ? ["Pattern", "J (Hz)", "Area", "Scaled H"] : []), "Check"]
        .map(t => h("th", { scope: "col" }, t)))), h("tbody", {}, rows)));
  NB.put(result, h("div", { class: "row n1-status" }, h("strong", {}, title),
    h("span", { class: "muted" }, data.points.toLocaleString() + " points · " + data.peaks.length + " peaks · " +
      regions.length + " regions" + (proton ? " · " + audit.minor_signal_count + " minor or unscaled" : ""))),
    reference && h("p", { class: "small" }, "Check the proposed " + reference.solvent + " reference at " +
      fixed(reference.found, 4) + " ppm. Axis shifted by " + fixed(reference.correction, 4) +
      " ppm to " + reference.target + " ppm."),
    audit.warnings.map(w => h("p", { class: "small n1-note" }, w)),
    h("div", { class: "row n1-tools" }, button("Full spectrum", panel.full),
      button("Taller peaks", panel.taller), button("Shorter peaks", panel.shorter),
      h("span", { class: "small muted" }, "Drag to zoom, or select a shift below.")),
    panel.el, details,
    regions.length ? [h("h3", {}, proton ? "Review signals and integrals" : "Review individual lines"),
      h("p", { class: "small muted" }, proton ?
        "Patterns are tentative. Check the signed areas, overlap and integration limits. A solvent or impurity match can coincide with product." :
        "Each maximum is a separate line. Check splitting and overlap before including it."),
      proton ? h("div", { class: "row n1-scale" }, h("label", {}, "Reference ", ref),
        h("label", {}, "Known H ", count), scaleHint) : null,
      table, h("h3", {}, "Characterization draft"), info, draft,
      h("div", { class: "toolbar" }, send, reset)] : null,
    NB.nmrEvidenceActions(view, a.sample, () => ({ ...data, review: evidence })));
  refresh();
  return () => !!(evidence.included.length || ref.value || count.value || draft.value);
}

NB.nmrReview1D = function (container, view, choices, capability) {
  if (!choices.length) {
    NB.put(container, h("p", { class: "muted" }, "Link a ¹H, ¹³C or ¹⁹F acquisition to review signals."));
    return;
  }
  const acq = h("select", { "aria-label": "1D acquisition" }, choices.map((a, i) => h("option", { value: i },
    a.sample + " · " + (nuclei[a.nucleus] || a.nucleus) + " · acq " + a.acq)));
  const topspin = h("option", { value: "topspin" }, "TopSpin");
  const fid = h("option", { value: "fid" }, "Raw FID");
  const source = h("select", { "aria-label": "1D spectrum source" }, topspin, fid);
  const reference = h("input", { type: "checkbox", checked: true });
  const run = button("Review signals", load, { class: "primary" });
  const result = h("div", {});
  let sequence = 0, hasEdits, lastAcq = "", lastSource = "";
  function discard() {
    if (hasEdits?.() && !confirm("Discard this 1D review and any changes to its draft?")) return false;
    hasEdits = null;
    return true;
  }
  function setSource() {
    if (!discard()) { acq.value = lastAcq; source.value = lastSource; return; }
    sequence++;
    topspin.disabled = choices[acq.value].processed === false;
    fid.disabled = !capability.fid_available || choices[acq.value].fid === false;
    if (acq.value !== lastAcq) source.value = topspin.disabled ? "fid" : "topspin";
    lastAcq = acq.value;
    lastSource = source.value;
    run.disabled = topspin.disabled && fid.disabled;
    NB.put(result, run.disabled ? h("p", { class: "n1-note" },
      "No usable 1D trace. Link a processed TopSpin spectrum or an FID with raw processing enabled.") : null);
  }
  async function load() {
    if (!discard()) return;
    const a = choices[acq.value], mine = ++sequence;
    run.disabled = true;
    NB.put(result, h("p", { role: "status" }, "Checking the full spectrum for signals…"));
    try {
      const data = await NB.capi("POST", "/nmr/review/1d", { exp: view.record.id, hash: view.meta.hash,
        folder: a.folder, acq: a.acq, reference: reference.checked, processing: { source: source.value } });
      if (mine !== sequence || !result.isConnected) return;
      hasEdits = review(result, view, a, data);
    } catch (err) {
      if (mine === sequence) NB.put(result, h("p", { role: "alert", class: "n1-note" }, err.message));
    } finally { if (mine === sequence) run.disabled = false; }
  }
  acq.onchange = source.onchange = setSource;
  reference.onchange = () => {
    if (!discard()) { reference.checked = !reference.checked; return; }
    setSource();
  };
  NB.put(container, h("div", { class: "n1-review" }, h("div", { class: "toolbar" },
    h("label", {}, "Acquisition ", acq), h("label", {}, "Spectrum ", source),
    h("label", {}, reference, " Use solvent reference if detected"), run), result));
  setSource();
};
})();
