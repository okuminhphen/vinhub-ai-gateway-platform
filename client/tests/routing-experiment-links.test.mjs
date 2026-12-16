import assert from "node:assert/strict";
import test from "node:test";
import { policyVersionHref, routingPolicyTab } from "../src/lib/routing-experiment-links.ts";

test("A/B links open the routing library at the exact encoded policy version", () => {
  const url = new URL(policyVersionHref("policy & sample", "policy_v2"), "http://localhost");
  assert.equal(url.pathname, "/routing-policy");
  assert.equal(url.searchParams.get("policy_id"), "policy & sample");
  assert.equal(url.searchParams.get("policy_version"), "policy_v2");
});

test("Only the A/B view opens experiments, including after following a retired advisor link", () => {
  assert.equal(routingPolicyTab("experiments"), "experiments");
  for (const view of [null, "manual", "advisor", "unknown"]) {
    assert.equal(routingPolicyTab(view), "manual");
  }
});
