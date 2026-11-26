import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = readFileSync(new URL("../src/app/overview/utc-days.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { chartDates, overviewDates, parseUtcDay } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);

test("Overview defaults to seven UTC days including today across a month boundary", () => {
  const now = new Date("2026-12-01T00:02:00+07:00");
  const { from, to } = overviewDates("", "", now);
  assert.deepEqual({ from, to }, { from: "2026-11-24", to: "2026-12-01" });
  assert.deepEqual(chartDates(from, to, []), [
    "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30",
  ]);
});

test("Overview retains explicit one-sided and bounded UTC filters", () => {
  assert.deepEqual(overviewDates("", "2026-11-17"), { from: "", to: "2026-11-17" });
  assert.deepEqual(overviewDates("2026-11-16", "2026-11-17"), { from: "2026-11-16", to: "2026-11-17" });
  assert.equal(parseUtcDay("2026-02-30"), "");
  assert.equal(parseUtcDay("2026-11-16"), "2026-11-16");
  assert.deepEqual(chartDates("", "2026-11-17", ["2026-11-16"]), ["2026-11-16"]);
});

test("daily axis retains days with zero requests within short windows", () => {
  assert.deepEqual(chartDates("2026-11-16", "2026-11-19", ["2026-11-17"]), [
    "2026-11-16", "2026-11-17", "2026-11-18",
  ]);
});
