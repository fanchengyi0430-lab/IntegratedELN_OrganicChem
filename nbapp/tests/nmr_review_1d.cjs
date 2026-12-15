/* Exercise the review controls with the real synthetic worker result. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const data = JSON.parse(fs.readFileSync(0, "utf8"));
const h = (tag, attrs, ...kids) => {
  const el = { tag, value: "", isConnected: true, ...attrs, kids: kids.flat(Infinity),
    setAttribute(key, value) { this[key] = value; } };
  if (tag === "select") el.value = String(el.kids[0].value);
  return el;
};
const root = h("main");
const location = {};
const sample = { sample: "Tube A", folder: "sample-folder", acq: "10", nucleus: "1H", processed: true };
const view = { record: { id: "EXP-001", characterization: ["Prior line."] }, meta: { hash: "v1" } };
let retained, zoom;
const NB = {
  h, state: { case: "demo" }, put: (el, ...kids) => { el.kids = kids.flat(Infinity); },
  capi: async (method, url, body) => {
    assert.equal(method, "POST");
    assert.equal(url, "/nmr/review/1d");
    assert.equal(body.hash, view.meta.hash);
    assert.equal(body.processing.source, "topspin");
    return data;
  },
  spectrumPanel: () => ({ el: h("figure"), setView: (lo, hi) => { zoom = [lo, hi]; } }),
  nmrEvidenceActions: (v, name, getter) => { retained = getter; return h("footer"); }
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../static/nmr_review_1d.js"), "utf8"),
  { NB, location, confirm: () => false });
const nodes = el => el?.tag ? [el, ...el.kids.flatMap(nodes)] : [];
const label = s => nodes(root).find(el => el["aria-label"]?.startsWith(s));
const button = s => nodes(root).find(el => el.tag === "button" && el.kids.includes(s));
async function run() {
  NB.nmrReview1D(root, view, [sample], { fid_available: true });
  await button("Review signals").onclick();
  const send = button("Copy to characterization editor");
  const draft = label("Edit the proposed");
  assert(send.disabled);
  assert.equal(retained().review.included.length, 0);
  assert(label("Include R001") && label("Include R003"));
  label("Inspect R002").onclick();
  assert(zoom[0] < 3.64 && zoom[1] > 3.64);
  for (const id of ["R002", "R004"]) {
    const box = label("Include " + id);
    box.checked = true;
    box.onchange();
  }
  assert(!draft.value.includes("2.00H"));
  assert(!draft.value.includes("7.26"));
  assert(!draft.value.includes("2.05"));
  const ref = label("Reference region"), count = label("Reference proton count");
  ref.value = "R002";
  ref.onchange();
  assert(send.disabled);
  count.value = "2";
  count.oninput();
  assert(!send.disabled);
  assert.match(draft.value, /3\.64 \(q, J = 7\.2 Hz, 2\.00H\)/);
  assert(Math.abs(retained().review.scaled_integrals.R004 - 3) < .05);
  draft.value = "Adjusted assignment.";
  draft.oninput();
  count.value = "4";
  count.oninput();
  assert(send.disabled);
  assert.equal(draft.value, "Adjusted assignment.");
  count.value = "2";
  count.oninput();
  assert(!send.disabled);
  assert.equal(retained().review.draft, draft.value);
  assert.equal(retained().review.included.join(","), "R002,R004");
  assert.equal(NB.proposal, undefined);
  send.onclick();
  assert.equal(NB.proposal.line, "Adjusted assignment.");
  assert.equal(NB.proposal.hash, "v1");
  assert.match(NB.proposal.basis, /Tube A, acq 10, TopSpin/);
  assert.equal(location.hash, "#/exp/EXP-001/edit");
  assert.deepEqual(view.record.characterization, ["Prior line."]);
  NB.nmrReview1D(root, view, [{ ...sample, processed: false, fid: false }], { fid_available: true });
  assert(button("Review signals").disabled);
}
run().catch(err => { console.error(err); process.exitCode = 1; });
