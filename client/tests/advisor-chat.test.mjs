import assert from "node:assert/strict";
import test from "node:test";
import { chatOutcomeBadge, policyVersionHref, routingWeights } from "../src/lib/advisor-chat.ts";

test("A/B links open the routing library at the exact encoded policy version", () => {
  const url = new URL(policyVersionHref("policy & sample", "policy_v2"), "http://localhost");
  assert.equal(url.pathname, "/routing-policy");
  assert.equal(url.searchParams.get("policy_id"), "policy & sample");
  assert.equal(url.searchParams.get("policy_version"), "policy_v2");
});

test("snapshot uses the effective strategy weights and normalizes custom values", () => {
  const objective = { suitability_weight: 0.50, cost_weight: 0.25, latency_weight: 0.25 };
  assert.deepEqual(routingWeights({ ...objective, strategy: "latency_optimized" }), [0.30, 0.15, 0.55]);
  assert.deepEqual(routingWeights({ ...objective, strategy: "custom" }), [0.50, 0.25, 0.25]);
});

test("Advisor distinguishes missing evidence, blocked analysis and a missing tool", () => {
  assert.equal(chatOutcomeBadge("no_signal").label, "Chưa đủ bằng chứng");
  assert.equal(chatOutcomeBadge("blocked").label, "Đang vướng điều kiện");
  assert.equal(chatOutcomeBadge("no_tool").label, "Chưa đọc được dữ liệu");
  assert.equal(new Set(["no_signal", "blocked", "no_tool"].map((outcome) => chatOutcomeBadge(outcome).label)).size, 3);
});

test("Advisor status can follow the dashboard language", () => {
  assert.equal(chatOutcomeBadge("no_signal", (_, en) => en).label, "Insufficient evidence");
});

test("historical replies can render without an outcome", () => {
  assert.equal(chatOutcomeBadge(undefined), undefined);
  assert.equal(chatOutcomeBadge("answered"), undefined);
});
