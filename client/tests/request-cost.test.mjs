import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled", "components", "RequestCost.js");
const { CallCostValue, RequestCostTotal } = await import(pathToFileURL(compiled).href);
const completeCall = { status: "success", estimated_cost_usd: "0.0001" };
const timedOut = { status: "timeout", estimated_cost_usd: null };

function total(props) {
  return renderToStaticMarkup(createElement(RequestCostTotal, props));
}

test("Chi phí tổng đủ dữ liệu và số 0 từ cache hiện thành số, không có badge", () => {
  for (const value of ["0.0002", "0"]) {
    const html = total({ total: value, generation: [], classifier: [] });
    assert.match(html, value === "0" ? /0,00/ : /0,0002/);
    assert.doesNotMatch(html, /Chưa có dữ liệu|Thiếu phí/);
  }
});

test("Mỗi loại lượt thiếu phí có badge riêng, các lượt đã có phí vẫn hiển thị", () => {
  const classifierOnly = total({ total: null, generation: [completeCall], classifier: [timedOut] });
  assert.match(classifierOnly, /Chưa có dữ liệu/);
  assert.match(classifierOnly, /rounded-full[^>]*>Thiếu phí lượt phân loại/);
  assert.doesNotMatch(classifierOnly, /Thiếu phí lượt sinh/);

  const generationOnly = total({ total: null, generation: [timedOut, completeCall], classifier: [completeCall] });
  assert.match(generationOnly, /rounded-full[^>]*>Thiếu phí lượt sinh/);
  assert.doesNotMatch(generationOnly, /Thiếu phí lượt phân loại/);

  const both = total({ total: null, generation: [timedOut], classifier: [timedOut] });
  assert.match(both, /Thiếu phí lượt sinh/);
  assert.match(both, /Thiếu phí lượt phân loại/);

  assert.match(renderToStaticMarkup(createElement(CallCostValue, { call: completeCall })), /0,0001/);
  assert.match(renderToStaticMarkup(createElement(CallCostValue, { call: timedOut })), /— · Hết thời gian chờ/);
});

test("Chọn model thủ công không báo thiếu phí lượt phân loại chưa gọi", () => {
  const html = total({ total: null, generation: [timedOut], classifier: [] });
  assert.match(html, /Thiếu phí lượt sinh/);
  assert.doesNotMatch(html, /Thiếu phí lượt phân loại/);
});
