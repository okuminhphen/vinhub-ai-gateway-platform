import assert from "node:assert/strict";
import test from "node:test";
import {
  constraintErrors, constraintsForSave, initialConstraintFields, initialInputLimit, initialRoutingConstraintFields,
  inputLimitError, routingConstraintErrors, routingConstraintsForSave, rulesForSave,
} from "../src/lib/policyEditor.ts";

const limits = { max_cost_usd: "0.027", max_input_tokens: 32768, request_timeout_ms: 15300, attempt_timeout_ms: 4100 };

test("input limit starts blank to inherit the server or shows the saved value", () => {
  const existing = { max_cost_per_request_usd: null, max_latency_ms: null, quality_floor: null };
  assert.equal(initialInputLimit(null), "");
  assert.equal(initialInputLimit(existing), "");
  assert.equal(initialInputLimit({ ...existing, max_input_tokens: 4096 }), "4096");
});

test("input limit rejects wrong numbers and new values above the server ceiling", () => {
  const ceiling = limits.max_input_tokens;
  assert.equal(inputLimitError("", ceiling), undefined);
  assert.equal(inputLimitError(String(ceiling), ceiling), undefined);
  assert.equal(inputLimitError("128", ceiling), undefined);
  assert.equal(inputLimitError("127", ceiling), "invalid");
  assert.equal(inputLimitError("128.5", ceiling), "invalid");
  assert.equal(inputLimitError("invalid", ceiling), "invalid");
  assert.equal(inputLimitError("32769", ceiling), "above_server");
  assert.equal(inputLimitError("65536", ceiling, 65536), undefined);
});

test("a new routing policy leaves all three fields blank to inherit the server limits", () => {
  const fields = initialRoutingConstraintFields(null);
  assert.deepEqual(fields, { budget: "", latency: "", inputLimit: "" });
  assert.deepEqual(routingConstraintsForSave(fields), {
    max_cost_per_request_usd: null, max_latency_ms: null, max_input_tokens: null, quality_floor: null,
  });
});

const savedRoutingConstraints = {
  max_cost_per_request_usd: "0.01", max_latency_ms: 5000, max_input_tokens: 4096, quality_floor: null,
};

test("edit and clone load the three saved limits, and saving or clearing cost keeps the other caps", () => {
  const fields = initialRoutingConstraintFields(savedRoutingConstraints);
  assert.deepEqual(fields, { budget: "0.01", latency: "5000", inputLimit: "4096" });
  assert.ok(Object.values(routingConstraintErrors(fields, limits, savedRoutingConstraints)).every((issue) => !issue));
  assert.deepEqual(routingConstraintsForSave(fields), savedRoutingConstraints);
  assert.deepEqual(routingConstraintsForSave({ ...fields, budget: "" }), {
    ...savedRoutingConstraints, max_cost_per_request_usd: null,
  });
});

test("routing constraints reject newly entered values above the server caps", () => {
  const fields = { budget: "0.028", latency: "15301", inputLimit: "32769" };
  assert.deepEqual(routingConstraintErrors(fields, limits, savedRoutingConstraints), {
    budget: "above_server", latency: "above_server", inputLimit: "above_server",
  });
  assert.deepEqual(routingConstraintErrors({ budget: "0", latency: "1.5", inputLimit: "127" }, limits), {
    budget: "invalid", latency: "invalid", inputLimit: "invalid",
  });
  assert.deepEqual(routingConstraintErrors({ budget: "-0.01", latency: "0", inputLimit: "4096" }, limits), {
    budget: "invalid", latency: "invalid", inputLimit: undefined,
  });
});

test("an unchanged saved routing policy can retain values above today's server caps", () => {
  const existing = { max_cost_per_request_usd: "0.05", max_latency_ms: 17000, max_input_tokens: 65536, quality_floor: null };
  const fields = initialRoutingConstraintFields(existing);
  assert.ok(Object.values(routingConstraintErrors(fields, limits, existing)).every((issue) => !issue));
  assert.deepEqual(routingConstraintsForSave(fields), existing);
  assert.deepEqual(routingConstraintErrors(fields, limits), {
    budget: "above_server", latency: "above_server", inputLimit: "above_server",
  });
});

test("the routing editor removes a saved quality floor and retains the three limits", () => {
  const existing = { ...savedRoutingConstraints, quality_floor: 0.85 };
  assert.deepEqual(routingConstraintsForSave(initialRoutingConstraintFields(existing)), savedRoutingConstraints);
});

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
