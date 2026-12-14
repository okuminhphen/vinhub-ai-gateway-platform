import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled");
const { NO_ROUTE_REASON_CODES, describeExclusion, readNoRoute } = await import(pathToFileURL(path.join(compiled, "lib", "noRoute.js")).href);
const { NoRouteNotice } = await import(pathToFileURL(path.join(compiled, "components", "NoRouteNotice.js")).href);

test("Mỗi mã trong 16 mã lý do có nhãn và cách xử lý khác rỗng", () => {
  assert.equal(NO_ROUTE_REASON_CODES.length, 16);
  for (const code of NO_ROUTE_REASON_CODES) {
    const text = describeExclusion(code);
    assert.equal(text.known, true);
    assert.ok(text.label.trim() && text.action.trim(), code);
    assert.notEqual(text.label, code);
  }
});

test("Mã lạ hiện nguyên mã kèm câu chung, không vỡ giao diện", () => {
  const text = describeExclusion("brand_new_reason");
  assert.equal(text.known, false);
  assert.equal(text.label, "brand_new_reason");
  const html = renderToStaticMarkup(createElement(NoRouteNotice, {
    details: { excludedReasons: [{ code: "brand_new_reason", count: 2 }], excludedModels: [] }, requestId: "req_1",
  }));
  assert.match(html, /brand_new_reason/);
  assert.match(html, /Cách xử lý/);
});

test("Khối lỗi NO_ROUTE hiện nhãn tiếng Việt, tên model và mã request", () => {
  const error = {
    code: "NO_ROUTE", requestId: "req_abc123",
    details: {
      reason: "NO_ELIGIBLE_MODEL", excluded_reasons: { external_egress_denied: 2 },
      excluded_models: [{ model_id: "m_a", reason: "external_egress_denied" }, { model_id: "m_b", reason: "external_egress_denied" }],
    },
  };
  const parsed = readNoRoute(error);
  const html = renderToStaticMarkup(createElement(NoRouteNotice, {
    ...parsed, renderModel: (id) => `Model ${id.toUpperCase()}`,
  }));
  assert.match(html, /chưa được phép gửi dữ liệu ra provider ngoài/);
  assert.ok(html.includes("Model M_A</span><span>, Model M_B"));
  assert.match(html, /req_abc123/);
  assert.doesNotMatch(html, /external_egress_denied/);
});

test("NO_ROUTE không có details hiện một câu chung kèm mã request; lỗi khác không bị nhận nhầm", () => {
  const parsed = readNoRoute({ code: "NO_ROUTE", requestId: "req_9", details: null });
  assert.equal(parsed.details, null);
  const html = renderToStaticMarkup(createElement(NoRouteNotice, parsed));
  assert.match(html, /policy định tuyến/);
  assert.match(html, /req_9/);
  assert.equal(readNoRoute({ code: "VALIDATION_ERROR", details: null }), null);
  assert.equal(readNoRoute(new Error("x")), null);
});

test("Legacy no-model errors link to egress and routing settings", () => {
  const result = readNoRoute(new Error("No registered model satisfies this request"));
  assert.ok(result);
  const html = renderToStaticMarkup(createElement(NoRouteNotice, result));
  assert.ok(html.includes('href="/applications"'));
  assert.ok(html.includes('href="/routing-policy"'));
  assert.equal(readNoRoute(new Error("Network error")), null);
});
