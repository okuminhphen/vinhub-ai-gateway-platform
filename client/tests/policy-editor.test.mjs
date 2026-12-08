import assert from "node:assert/strict";
import test from "node:test";
import { constraintErrors, constraintsForSave, initialConstraintFields, rulesForSave } from "../src/lib/policyEditor.ts";

const limits = { max_cost_usd: "0.027", request_timeout_ms: 15300, attempt_timeout_ms: 4100 };

test("a new policy uses the runtime cost and request timeout", () => {
  assert.deepEqual(initialConstraintFields(null, limits), { budget: "0.027", latency: "15300" });
});

test("an existing policy keeps saved numbers and empty fields", () => {
  const existing = { max_cost_per_request_usd: "0.040", max_latency_ms: null, quality_floor: 0.75 };

  assert.deepEqual(initialConstraintFields(existing, limits), { budget: "0.040", latency: "" });
  assert.deepEqual(constraintErrors(initialConstraintFields(existing, limits), limits, existing), {});
});

test("entered constraints above the server limits report both errors", () => {
  const existing = { max_cost_per_request_usd: "0.01", max_latency_ms: 10000, quality_floor: null };
  for (const saved of [null, existing]) {
    const errors = constraintErrors({ budget: "0.028", latency: "15301" }, limits, saved);

    assert.match(errors.budget, /0\.027 USD/);
    assert.match(errors.latency, /15300 ms/);
  }
  assert.deepEqual(constraintErrors({ budget: "0.027", latency: "15300" }, limits, null), {});
  assert.deepEqual(constraintErrors({ budget: "", latency: "" }, limits, null), {});
});

test("saving keeps an existing quality floor until the admin removes it", () => {
  const existing = { max_cost_per_request_usd: "0.01", max_latency_ms: 10000, quality_floor: 0.75, max_input_tokens: 4096 };
  const fields = { budget: "0.02", latency: "12000" };

  assert.equal(constraintsForSave(fields, existing).quality_floor, 0.75);
  assert.equal(constraintsForSave(fields, existing).max_input_tokens, 4096);
  assert.equal(constraintsForSave(fields, null).max_input_tokens, null);
  assert.deepEqual(constraintsForSave(fields, existing, true), {
    max_cost_per_request_usd: "0.02", max_latency_ms: 12000, quality_floor: null, max_input_tokens: 4096,
  });
  assert.equal(constraintsForSave(fields, { ...existing, quality_floor: 0 }).quality_floor, 0);
  assert.equal(constraintsForSave(fields, null).quality_floor, null);
});

test("saving edited default routes preserves the exact legacy rules and fallback order", () => {
  const legacy = [
    { task_type: "Custom task", difficulty: "easy", primary_model: "A", fallback_models: ["C", "B"] },
    { task_type: "coding", difficulty: "hard", primary_model: "B", fallback_models: ["A"] },
  ];
  const oldDefault = { task_type: "default", difficulty: "easy", primary_model: "A", fallback_models: [] };
  const defaults = ["easy", "medium", "hard"].map((difficulty) =>
    ({ task_type: "default", difficulty, primary_model: "B", fallback_models: ["A", "C"] }));

  assert.deepEqual(rulesForSave(defaults, [legacy[0], oldDefault, legacy[1]]), [...defaults, ...legacy]);
  assert.deepEqual(rulesForSave(defaults, []), defaults);
});

test("removing old task groups saves only the three default routes", () => {
  const defaults = ["easy", "medium", "hard"].map((difficulty) =>
    ({ task_type: "default", difficulty, primary_model: "A", fallback_models: ["B", "C"] }));
  const legacy = { task_type: "coding", difficulty: "hard", primary_model: "C", fallback_models: ["A"] };

  assert.deepEqual(rulesForSave(defaults, [...defaults, legacy], true), defaults);
});
