import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled");
const { curlWithKey } = await import(pathToFileURL(path.join(compiled, "lib", "integrationSample.js")).href);

const sample = [
  "curl -X POST https://gateway.example/v1/chat/completions \\",
  '  -H "Authorization: Bearer gw_YOUR_GATEWAY_KEY" \\',
  '  -H "Content-Type: application/json" \\',
  `  -d '{"model":"auto"}'`,
].join("\n");

test("Điền key vừa tạo vào đúng chỗ key mẫu trong lệnh curl", () => {
  const filled = curlWithKey(sample, "gw_YOUR_GATEWAY_KEY", "gw_live_abc123");
  assert.match(filled, /Authorization: Bearer gw_live_abc123"/);
  assert.doesNotMatch(filled, /gw_YOUR_GATEWAY_KEY/);
  assert.equal(filled.split("\n").length, 4);
});

test("Giữ nguyên lệnh khi không có key mẫu để thay", () => {
  assert.equal(curlWithKey(sample, "", "gw_live_abc123"), sample);
  assert.equal(curlWithKey(sample, "gw_OTHER", "gw_live_abc123"), sample);
});
