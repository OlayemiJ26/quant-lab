import assert from "node:assert/strict";
import { test } from "node:test";

import { money, tagClass, ticks } from "./ratesTypes.ts";

test("axis ticks are round steps from at or below the low end up to the high end", () => {
  assert.deepEqual(ticks(4.3, 6.1, 5), [4, 4.5, 5, 5.5, 6]);
  assert.deepEqual(ticks(-7886, 0, 4), [-8000, -6000, -4000, -2000, 0]);
  assert.deepEqual(ticks(0, 30, 6), [0, 5, 10, 15, 20, 25, 30]);
});

test("money and tags", () => {
  assert.equal(money(-229582.02), "\u2212229,582");
  assert.equal(money(4323), "4,323");
  assert.equal(tagClass("Cheap"), "good");
  assert.equal(tagClass("Rich"), "warn");
  assert.equal(tagClass(null), "info");
});
