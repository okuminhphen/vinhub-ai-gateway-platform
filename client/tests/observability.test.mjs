import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const root = process.env.F05_CONTRACT_DIR;
const { default: api } = await import(pathToFileURL(path.join(root, "compiled", "lib", "observability.js")).href);

test("Request Traces mặc định đọc 25 dòng, Overview vẫn có thể xin ít dòng hơn", async t => {
  const originalFetch = global.fetch;
  const sizes = [];
  global.fetch = async (url) => {
    const request = new URL(url);
    assert.equal(request.pathname, "/api/v1/requests");
    assert.equal(request.searchParams.get("model_id"), "model_fast");
    sizes.push(request.searchParams.get("limit"));
    return new Response(JSON.stringify({ items: [], next_cursor: null }));
  };
  t.after(() => { global.fetch = originalFetch; });

  await api.getRequestHistory("token", { model_id: "model_fast" });
  await api.getRequestHistory("token", { model_id: "model_fast", limit: 5 });
  assert.deepEqual(sizes, ["25", "5"]);
});

test("Bộ lọc cờ an toàn đi cùng URL trang và query API", async t => {
  const originalFetch = global.fetch;
  let query;
  global.fetch = async (url) => {
    query = new URL(url).searchParams;
    return new Response(JSON.stringify({ items: [], next_cursor: null }));
  };
  t.after(() => { global.fetch = originalFetch; });

  await api.getRequestHistory("token", { application_id: "app_001", safety_flag: "prompt_injection" });
  assert.equal(query.get("safety_flag"), "prompt_injection");
  assert.equal(query.get("application_id"), "app_001");
  await api.getRequestHistory("token", { safety_flag: undefined });
  assert.equal(query.has("safety_flag"), false);
  assert.equal(api.requestHistoryHref({ safety_flag: "prompt_injection" }), "/requests?safety_flag=prompt_injection");
  assert.deepEqual([...api.safetyFlags], ["prompt_injection"]);
});

test("Overview gửi model so sánh và đọc ước tính mà không đổi thiếu giá thành 0", async t => {
  const originalFetch = global.fetch;
  const queries = [];
  global.fetch = async (url) => {
    queries.push(new URL(url).searchParams);
    return new Response(JSON.stringify({ cost_comparison: { estimated_cost_usd: null } }));
  };
  t.after(() => { global.fetch = originalFetch; });

  const summary = await api.getMetricsSummary("token", { application_id: "app_001", compare_model_id: "model_strong" });
  await api.getMetricsSummary("token", { compare_model_id: undefined });
  assert.equal(queries[0].get("compare_model_id"), "model_strong");
  assert.equal(queries[0].get("application_id"), "app_001");
  assert.equal(queries[1].has("compare_model_id"), false);
  assert.equal(summary.cost_comparison.estimated_cost_usd, null);
});

test("Khoanh vùng lỗi gửi đủ app, cuối cửa sổ và số giờ, liên kết đúng app", async t => {
  const originalFetch = global.fetch;
  const abort = new AbortController();
  global.fetch = async (input, options) => {
    const url = new URL(input);
    assert.equal(url.pathname, "/api/v1/metrics/trace-diagnostics");
    assert.equal(url.searchParams.get("application_id"), "app_001");
    assert.equal(url.searchParams.get("end"), "2026-12-05T10:00:00Z");
    assert.equal(url.searchParams.get("window_hours"), "24");
    assert.equal(options.signal, abort.signal);
    return new Response(JSON.stringify({ groups: [{ delta_pp: null }] }));
  };
  t.after(() => { global.fetch = originalFetch; });

  const result = await api.getTraceDiagnostics("token", {
    application_id: "app_001", end: "2026-12-05T10:00:00Z", window_hours: 24,
  }, abort.signal);
  assert.equal(result.groups[0].delta_pp, null);
  assert.equal(api.requestTraceHref("req_001", { application_id: "app_001" }), "/requests?application_id=app_001&request_id=req_001");
});
