import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled");
const lib = await import(pathToFileURL(path.join(compiled, "lib", "routingReason.js")).href);
const { FallbackChain, FallbackLine } = await import(pathToFileURL(path.join(compiled, "components", "FallbackNotice.js")).href);
const { routingReasonText, attemptChain, attemptErrorLabel, ATTEMPT_ERROR_CODES, isIrtDecision, routerModelStatus, sortCatalogModels } = lib;

const decision = (source, extra = {}) => ({
  strategy: "dynamic_jev_routing:balanced", selected_model: "gemini-3.5-flash-lite",
  decision: { source, selection_probability: 0.85, candidate_count: 6, ...extra },
});
const label = (id) => (id === "gemini-3.5-flash-lite" ? "Gemini 3.5 Flash-Lite" : id);

test("Nguồn Jev nêu model, xác suất, số ứng viên và chiến lược", () => {
  const text = routingReasonText({ routing_reason: "Dynamic Jev smart routing", routing_decision: decision("jev") }, label);
  assert.equal(text, "Jev chọn Gemini 3.5 Flash-Lite với xác suất 85% trong 6 model hợp lệ, theo chiến lược cân bằng.");
});

test("Thiếu selection_probability thì bỏ phần xác suất, không bịa số", () => {
  const text = routingReasonText({
    routing_reason: "Dynamic Jev smart routing",
    routing_decision: decision("jev", { selection_probability: null }),
  }, label);
  assert.doesNotMatch(text, /xác suất|%/);
  assert.match(text, /Gemini 3\.5 Flash-Lite trong 6 model hợp lệ/);
});

test("Một ứng viên và xếp hạng xác định có câu riêng", () => {
  assert.match(routingReasonText({ routing_reason: "Single eligible model (Jev bypassed)", routing_decision: decision("single_candidate") }), /Chỉ một model đạt mọi ràng buộc/);
  assert.match(routingReasonText({ routing_reason: "Deterministic policy fallback", routing_decision: decision("deterministic_fallback") }), /Jev không khả dụng/);
});

test("Chuỗi cũ được dịch, chuỗi lạ và thiếu dữ liệu giữ nguyên", () => {
  assert.equal(routingReasonText({ routing_reason: "Small LLM classification" }), "Một model nhỏ phân loại độ khó của prompt.");
  assert.equal(routingReasonText({ routing_reason: "Lý do lạ từ backend" }), "Lý do lạ từ backend");
  assert.equal(routingReasonText({ routing_reason: null }), null);
  assert.equal(routingReasonText({ routing_reason: "Dynamic Jev smart routing", routing_decision: null }), "Dynamic Jev smart routing");
});

test("Mọi mã lỗi lượt gọi có nhãn tiếng Việt; mã lạ hiện nguyên mã", () => {
  assert.equal(ATTEMPT_ERROR_CODES.length, 12);
  for (const code of ATTEMPT_ERROR_CODES) assert.notEqual(attemptErrorLabel(code), code);
  assert.equal(attemptErrorLabel("NEW_CODE"), "NEW_CODE");
});

const calls = [
  { model_id: "qwen3.8-27b", status: "error", error_code: "PROVIDER_RATE_LIMITED" },
  { model_id: "gpt-5-mini", status: "error", error_code: "PROVIDER_RATE_LIMITED" },
  { model_id: "gemini-3.5-flash-lite", status: "success", error_code: null },
];

test("Panel fallback liệt kê đủ ba model và nhãn lỗi tiếng Việt", () => {
  const html = renderToStaticMarkup(createElement(FallbackChain, { calls, preferredModel: "qwen3.8-27b", actualModel: "gemini-3.5-flash-lite" }));
  for (const id of ["qwen3.8-27b", "gpt-5-mini", "gemini-3.5-flash-lite"]) assert.ok(html.includes(id), id);
  assert.equal(html.match(/bị giới hạn tần suất/g).length, 2);
  assert.match(html, /thành công/);
  assert.match(html, /model dự phòng/);
});

test("Dữ liệu call_costs kiểu cũ không lỗi và vẫn hiện model ưu tiên → model trả kết quả", () => {
  const old = [{ status: "error" }, { status: "success" }];
  assert.equal(attemptChain(old), null);
  const html = renderToStaticMarkup(createElement(FallbackChain, { calls: old, preferredModel: "m_a", actualModel: "m_b" }));
  assert.match(html, /m_a → m_b/);
  const line = renderToStaticMarkup(createElement(FallbackLine, { calls: undefined, preferredModel: "m_a", actualModel: "m_b" }));
  assert.match(line, /m_a/);
  assert.match(line, /m_b/);
});

test("Fallback hiển thị thời gian timeout và thời gian lượt dự phòng", () => {
  const timed = [
    { model_id: "deepseek-v4-flash", status: "timeout", error_code: "ATTEMPT_TIMEOUT", latency_ms: 23999 },
    { model_id: "gpt-5.6-luna", status: "success", latency_ms: 5745 },
  ];
  for (const component of [FallbackChain, FallbackLine]) {
    const html = renderToStaticMarkup(createElement(component, {
      calls: timed, preferredModel: "deepseek-v4-flash", actualModel: "gpt-5.6-luna",
    }));
    assert.match(html, /deepseek-v4-flash.*hết thời gian chờ.*23,999 giây/);
    assert.match(html, /gpt-5\.6-luna.*5,745 giây/);
  }
});

test("Dòng cảnh báo dưới câu trả lời nêu model ưu tiên, lý do và model trả lời", () => {
  const html = renderToStaticMarkup(createElement(FallbackLine, { calls, preferredModel: "qwen3.8-27b", actualModel: "gemini-3.5-flash-lite" }));
  assert.match(html, /qwen3\.8-27b/);
  assert.match(html, /không dùng được \(bị giới hạn tần suất\)/);
  assert.match(html, /Câu trả lời này đến từ/);
  assert.match(html, /gemini-3\.5-flash-lite/);
});

test("chỉ quyết định của router IRT mới dùng nhãn IRT, trace Jev cũ giữ nhãn Jev", () => {
  assert.equal(isIrtDecision({ strategy: "irt_router_v3:can_bang" }), true);
  assert.equal(isIrtDecision({ strategy: "dynamic_jev_routing:balanced" }), false);
  assert.equal(isIrtDecision(null), false);
  assert.equal(isIrtDecision(undefined), false);
});

test("nhãn router cho biết model nào router IRT chọn được", () => {
  const catalog = { available: true, provider_ids: ["irt_openai"], api_models: ["gpt-5.6-luna"] };
  assert.equal(routerModelStatus({ provider_id: "irt_openai", model_name: "gpt-5.6-luna", enabled: true }, catalog), "selectable");
  assert.equal(routerModelStatus({ provider_id: "irt_openai", model_name: "gpt-7-new", enabled: true }, catalog), "unknown_to_router");
  assert.equal(routerModelStatus({ provider_id: "groq", model_name: "gpt-5.6-luna", enabled: true }, catalog), "not_router_provider");
  assert.equal(routerModelStatus({ provider_id: "irt_openai", model_name: "gpt-5.6-luna", enabled: true }, { ...catalog, available: false }), "router_unavailable");
  assert.equal(routerModelStatus({ provider_id: "irt_openai", model_name: "gpt-5.6-luna", enabled: true }, undefined), "checking");
});

test("danh sách model xếp model router chọn được lên đầu, model tắt xuống cuối", () => {
  const catalog = { available: true, provider_ids: ["irt_openai"], api_models: ["b-router"] };
  const rows = [
    { provider_id: "irt_openai", model_name: "a-off", enabled: false },
    { provider_id: "irt_openai", model_name: "c-unknown", enabled: true },
    { provider_id: "irt_openai", model_name: "b-router", enabled: true },
  ];
  assert.deepEqual(sortCatalogModels(rows, catalog).map((m) => m.model_name), ["b-router", "c-unknown", "a-off"]);
  assert.equal(rows[0].model_name, "a-off", "không sửa mảng gốc");
});
