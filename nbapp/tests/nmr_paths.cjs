"use strict";
const assert = require("node:assert/strict");
global.NB = { nmrReview: {} };
require("../static/nmr_review_2d.js");
const graph = {
  atoms: [3, 2, 1, 0, 1, 0].map((hydrogens, i) => ({ id: i + 1, hydrogens })),
  bonds: [[1,2],[2,3],[2,4],[3,5],[4,5]].map(([a,b],i) => ({id:i+1,a,b}))
};
const check = (...args) => NB.nmrReview.pathCheck(graph, ...args);
assert.equal(check("hsqc", 1, 1).fits, true);
assert.equal(check("hsqc", 1, 2).fits, false);
assert.equal(check("cosy", 1, 2).count, 3);
assert.equal(check("cosy", 3, 3).fits, false);
assert.equal(check("cosy", 2, 2).fits, true);
assert.equal(check("hmbc", 1, 3).fits, true);
assert.equal(check("hmbc", 1, 6).count, null);
assert.equal(check("hmbc", 1, 5).fits, false);
assert.deepEqual(check("hmbc", 1, 5).shared, [1]);
assert.deepEqual(check("hmbc", 1, 5).possible, [1,2,3,4,5]);
