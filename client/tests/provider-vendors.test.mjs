import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const root = process.env.F05_CONTRACT_DIR;
const backend = JSON.parse(fs.readFileSync(path.join(root, "responses.json"), "utf8")).provider_vendors;
const { PROVIDER_VENDORS, vendorOfEndpoint } = await import(pathToFileURL(path.join(root, "compiled", "lib", "providerVendors.js")).href);

test("form provider có đủ mọi hãng backend nhận key, cùng endpoint và biến key", () => {
  assert.deepEqual(Object.keys(PROVIDER_VENDORS).sort(), Object.keys(backend).sort());
  for (const [vendor, connection] of Object.entries(backend)) {
    assert.equal(PROVIDER_VENDORS[vendor].base_url, connection.base_url, vendor);
    assert.equal(PROVIDER_VENDORS[vendor].secret_ref, connection.secret_ref, vendor);
  }
});

test("provider router IRT của Anthropic, DeepSeek và Alibaba nhận ra được hãng nên có ô nhập key", () => {
  assert.equal(vendorOfEndpoint("https://api.anthropic.com/v1"), "anthropic");
  assert.equal(vendorOfEndpoint("https://api.deepseek.com/v1"), "deepseek");
  assert.equal(vendorOfEndpoint("https://dashscope-intl.aliyuncs.com/compatible-mode/v1"), "alibaba");
  assert.equal(vendorOfEndpoint("https://generativelanguage.googleapis.com/v1beta"), "gemini");
});

test("endpoint lạ hoặc thiếu thì không gán hãng", () => {
  assert.equal(vendorOfEndpoint("https://example.com/v1"), undefined);
  assert.equal(vendorOfEndpoint("https://api.anthropic.com/v1/"), undefined);
  assert.equal(vendorOfEndpoint(undefined), undefined);
});
