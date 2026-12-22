import assert from "node:assert/strict";
import { test } from "node:test";

import { crossRate } from "./cross.ts";
import { age, bp, bytes, clock, compact, pct, pctFromFraction, price, shortDate, zscore } from "./format.ts";

test("prices use 2 decimals from 10 up, 4 below", () => {
  assert.equal(price(96412.5), "96,412.50");
  assert.equal(price(2.184), "2.1840");
  assert.equal(price(null), "–");
});

test("signed moves use a true minus sign", () => {
  assert.equal(pctFromFraction(0.0042), "+0.42%");
  assert.equal(pctFromFraction(-0.0074), "\u22120.74%");
  assert.equal(pct(0), "0.00%");
  assert.equal(bp(3.6), "+4");
  assert.equal(bp(-0.4), "0");
  assert.equal(zscore(-1.25), "\u22121.3");
});

test("compact volumes and bytes", () => {
  assert.equal(compact(2_410_000_000), "2.41bn");
  assert.equal(compact(612_400_000), "612m");
  assert.equal(compact(96_000_000), "96m");
  assert.equal(compact(1_520_000), "1.5m");
  assert.equal(bytes(1_547_298_580), "1.4 GB");
  assert.equal(bytes(512), "512 B");
});

test("dates and times", () => {
  assert.equal(shortDate("2025-12-17"), "17 Dec");
  assert.equal(clock("2025-12-22T14:32:07.418123456Z"), "14:32:07.418 UTC");
  assert.equal(age(0, 400_000_000), "0.4 s");
  assert.equal(age(0, 300e9), "5 min");
});

test("GBP/USD cross only for legs on the same date", () => {
  const usd = { value: 1.1, change: 1.0, obs_date: "2025-12-19" };
  const gbp = { value: 0.88, change: 0.5, obs_date: "2025-12-19" };
  const c = crossRate(usd, gbp);
  assert.ok(Math.abs((c.value ?? 0) - 1.25) < 1e-12);
  assert.ok(Math.abs((c.change ?? 0) - ((1.01 / 1.005 - 1) * 100)) < 1e-12);
  assert.equal(crossRate(usd, { ...gbp, obs_date: "2025-12-18" }).value, null);
});
