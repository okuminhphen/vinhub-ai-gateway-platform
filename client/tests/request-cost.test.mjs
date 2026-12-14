import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled", "components", "RequestCost.js");
const { CallCostValue, RequestCostTotal } = await import(pathToFileURL(compiled).href);
const { formatLatency, formatCost } = await import(pathToFileURL(path.resolve(path.dirname(compiled), "../app/_observability/format.js")).href);

test("Latency uses seconds from 1000 ms and costs always use USD", () => {
  assert.equal(formatLatency(null), "N/A");
  assert.equal(formatLatency(999), "999 ms");
  assert.equal(formatLatency(1000), "1 s");
  assert.equal(formatLatency(17108), "17,1 s");
  assert.match(formatCost("0.0005482"), /0,0005482\s*USD/);
  globalThis.window = {};
  globalThis.localStorage = { getItem: () => "en" };
  try {
    assert.equal(formatLatency(17108), "17.1 s");
    assert.match(formatCost("0.0005482"), /USD\s*0\.0005482/);
  } finally {
    delete globalThis.window;
    delete globalThis.localStorage;
  }
});

const completeCall = { status: "success", estimated_cost_usd: "0.0001" };
const timedOut = { status: "timeout", estimated_cost_usd: null };

function total(props) {
  return renderToStaticMarkup(createElement(RequestCostTotal, props));
}

test("Chi phí tổng đủ dữ liệu và số 0 từ cache hiện thành số, không có badge", () => {
  for (const value of ["0.0002", "0"]) {
    const html = total({ total: value, generation: [], classifier: [] });
    assert.match(html, value === "0" ? /0,00/ : /0,0002/);
    assert.doesNotMatch(html, /Chưa đủ dữ liệu|đã ghi nhận/);
  }
});

test("Chi phí một phần có số đã ghi nhận và chỉ rõ lượt nào thiếu dữ liệu", () => {
  const classifierOnly = total({ total: null, recorded: "0.0001", generation: [completeCall], classifier: [timedOut] });
  assert.match(classifierOnly, /0,0001.*đã ghi nhận/);
  assert.match(classifierOnly, /Chưa đủ dữ liệu để tính tổng/);
  assert.match(classifierOnly, /1 lượt định tuyến chưa có chi phí/);
  assert.doesNotMatch(classifierOnly, /lượt gọi model chưa có chi phí/);

  const generationOnly = total({ total: null, generation: [timedOut, completeCall], classifier: [completeCall] });
  assert.match(generationOnly, /1 lượt gọi model chưa có chi phí/);
  assert.doesNotMatch(generationOnly, /lượt định tuyến chưa có chi phí/);

  const both = total({ total: null, generation: [timedOut, timedOut], classifier: [timedOut] });
  assert.match(both, /2 lượt gọi model chưa có chi phí/);
  assert.match(both, /1 lượt định tuyến chưa có chi phí/);

  assert.match(renderToStaticMarkup(createElement(CallCostValue, { call: completeCall })), /0,0001/);
  assert.match(renderToStaticMarkup(createElement(CallCostValue, { call: timedOut })), /Chưa ghi nhận · Hết thời gian chờ/);
});

test("Chi phí lịch sử phân biệt số 0 đã ghi nhận với dữ liệu thiếu hoàn toàn", () => {
  const partialZero = total({ total: null, recorded: "0" });
  assert.match(partialZero, /0,00.*đã ghi nhận/);
  assert.match(partialZero, /Chưa đủ dữ liệu để tính tổng/);
  assert.doesNotMatch(total({ total: null, recorded: null }), /đã ghi nhận|US\$/);
});

test("Chọn model thủ công không báo thiếu phí lượt phân loại chưa gọi", () => {
  const html = total({ total: null, generation: [timedOut], classifier: [] });
  assert.match(html, /1 lượt gọi model chưa có chi phí/);
  assert.doesNotMatch(html, /lượt định tuyến chưa có chi phí/);
});
