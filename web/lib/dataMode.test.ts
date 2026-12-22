import assert from "node:assert/strict";
import { test } from "node:test";

import { staticUrl, type Manifest } from "./dataMode.ts";

const m: Manifest = {
  recorded_at: "2026-12-23T18:00:00Z", host: "quant-lab-1", every_minutes: 15,
  times: ["2026-12-23T17:30:00Z", "2026-12-23T17:45:00Z"],
  files: { "2026-12-23T17:30:00Z": "snap-2026-12-23T17-30-00Z.json",
           "2026-12-23T17:45:00Z": "snap-2026-12-23T17-45-00Z.json" },
};

test("recorded snapshots by time; no time means the latest", () => {
  assert.equal(staticUrl("v1/snapshot?as_of=2026-12-23T17%3A30%3A00Z", m), "/replay/snap-2026-12-23T17-30-00Z.json");
  assert.equal(staticUrl("v1/snapshot", m), "/replay/snap-2026-12-23T17-45-00Z.json");
  assert.equal(staticUrl("v1/snapshot?as_of=2026-12-23T09:00:00Z", m), null);
});

test("ops is recorded; live quotes are not; nothing before the manifest loads", () => {
  assert.equal(staticUrl("v1/ops", m), "/replay/ops.json");
  assert.equal(staticUrl("v1/live/quotes", m), null);
  assert.equal(staticUrl("v1/ops", null), null);
});
