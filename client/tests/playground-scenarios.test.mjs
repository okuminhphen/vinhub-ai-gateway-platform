import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const lib = (name) => import(pathToFileURL(path.join(process.env.F05_CONTRACT_DIR, "compiled", "lib", `${name}.js`)).href);
const { SCENARIOS, composePrompt, scenarioSettings } = await lib("playgroundScenarios");
const { parseOptions } = await lib("playgroundRequest");
const { ROUTING_LEVELS, levelLabel } = await lib("routingLevels");
const { routingReasonText, strategyLabel } = await lib("routingReason");

test("Mọi kịch bản gửi được ngay và kết quả mẫu khớp tên tool", () => {
  assert.equal(SCENARIOS.length, 6);
  for (const scenario of SCENARIOS) {
    const { options, toolsError, schemaError } = parseOptions(scenarioSettings(scenario));
    assert.ok(!toolsError && !schemaError && scenario.system && scenario.prompt, scenario.id);
    const names = (options.tools ?? []).map((tool) => tool.function.name);
    assert.deepEqual(Object.keys(scenario.results ?? {}), names, scenario.id);
  }
});

test("Đổi kịch bản không để sót tool hay schema của kịch bản trước", () => {
  const plain = SCENARIOS.find((item) => !item.tools && !item.schema);
  assert.deepEqual(parseOptions(scenarioSettings(plain)).options, {});
});

test("Vòng tool nói rõ là giữ model; mức độ hiện tên tiếng Việt", () => {
  const decision = (strategy, source, p) => ({ strategy, selected_model: "m", decision: { source, selection_probability: p, candidate_count: 3 } });
  assert.match(routingReasonText({ routing_reason: "Tool loop; same model", routing_decision: decision("irt_router_v3:tool_loop", "tool_loop", null) }), /^Giữ m /);
  assert.match(routingReasonText({ routing_reason: "IRT router v3", routing_decision: decision("irt_router_v3:dam_bao_cao", "irt_router", 0.9) }), /^IRT Router chọn .*mức Đảm bảo cao/);
  assert.equal(new Set(ROUTING_LEVELS.map(levelLabel)).size, 5);
  assert.equal(levelLabel("la"), "la");
});

test("Chiến lược IRT hiển thị tên mức, kể cả khi có tau", (t) => {
  const labels = () => ROUTING_LEVELS.map(mode => strategyLabel(`irt_router_v3:${mode}:tau=0.8`));
  assert.deepEqual(labels(), ["Siêu tiết kiệm", "Tiết kiệm", "Cân bằng", "Đảm bảo", "Đảm bảo cao"]);
  assert.equal(strategyLabel("irt_router_v3:can_bang"), "Cân bằng");
  t.after(() => { delete globalThis.window; delete globalThis.localStorage; });
  globalThis.window = {};
  globalThis.localStorage = { getItem: () => "en" };
  assert.deepEqual(labels(), ["Super saver", "Saver", "Balanced", "Assured", "High assurance"]);
});

test("Tài liệu chỉ được ghép vào prompt khi gửi hoặc so sánh", () => {
  for (const scenario of SCENARIOS) {
    const { id, prompt, attachment } = scenario;
    assert.ok(!prompt.includes("<tai_lieu>"));
    if (["hoa-don", "quy-dinh"].includes(id)) {
      assert.ok(attachment);
      assert.equal(composePrompt(prompt, attachment), `<tai_lieu>\n${attachment}\n</tai_lieu>\n\n${prompt}`);
    } else {
      assert.equal(composePrompt(prompt, attachment), prompt);
    }
  }
  assert.equal(composePrompt(" Hỏi tiếp "), "Hỏi tiếp");
});
