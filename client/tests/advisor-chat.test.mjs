import assert from "node:assert/strict";
import test from "node:test";
import { chatOutcomeBadge } from "../src/lib/advisor-chat.ts";

test("Advisor distinguishes missing evidence, blocked analysis and a missing tool", () => {
  assert.equal(chatOutcomeBadge("no_signal").label, "Chưa đủ bằng chứng");
  assert.equal(chatOutcomeBadge("blocked").label, "Đang vướng điều kiện");
  assert.equal(chatOutcomeBadge("no_tool").label, "Chưa đọc được dữ liệu");
  assert.equal(new Set(["no_signal", "blocked", "no_tool"].map((outcome) => chatOutcomeBadge(outcome).label)).size, 3);
});

test("historical replies can render without an outcome", () => {
  assert.equal(chatOutcomeBadge(undefined), undefined);
  assert.equal(chatOutcomeBadge("answered"), undefined);
});
