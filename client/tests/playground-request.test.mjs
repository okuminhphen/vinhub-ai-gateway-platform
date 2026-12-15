import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled");
const { EMPTY_SETTINGS, buildMessages, parseOptions, toPython, waitingForTools } = await import(
  pathToFileURL(path.join(compiled, "lib", "playgroundRequest.js")).href);

const user = (content) => ({ role: "user", content });
const reply = (message) => ({ choices: [{ index: 0, message: { role: "assistant", ...message }, finish_reason: "stop" }] });
const call = { id: "c1", type: "function", function: { name: "tra_cuu", arguments: "{}" } };
const asked = { sent: [user("Đơn đâu?")], completion: reply({ content: null, tool_calls: [call] }) };
const result = { role: "tool", tool_call_id: "c1", content: "đang giao" };
const tool = { type: "function", function: { name: "tra_cuu" } };

test("Hội thoại gồm system prompt, các lượt đã xong và message mới; lượt lỗi bị bỏ", () => {
  const turns = [{ sent: [user("A")], completion: reply({ content: "B" }) }, { sent: [user("hỏng")] }];
  const messages = buildMessages(turns, [user("C")], { ...EMPTY_SETTINGS, system: " Ngắn gọn " });
  assert.deepEqual(messages.map((m) => m.content), ["Ngắn gọn", "A", "B", "C"]);
});

test("Tắt nhớ hội thoại thì chỉ gửi câu mới, nhưng kết quả tool vẫn đi cùng câu hỏi của nó", () => {
  const turns = [{ sent: [user("A")], completion: reply({ content: "B" }) }, asked];
  const settings = { ...EMPTY_SETTINGS, remember: false };
  assert.deepEqual(buildMessages(turns, [user("C")], settings), [user("C")]);
  assert.deepEqual(buildMessages(turns, [result], settings).map((m) => m.role), ["user", "assistant", "tool"]);
});

test("Chỉ chờ kết quả khi lượt cuối còn hiệu lực gọi tool", () => {
  assert.equal(waitingForTools([asked]), asked);
  assert.equal(waitingForTools([asked, { sent: [result] }]), asked);
  assert.equal(waitingForTools([asked, { sent: [result], completion: reply({ content: "Xong" }) }]), undefined);
  assert.equal(waitingForTools([{ ...asked, skipped: true }]), undefined);
});

test("Ô Tools và JSON schema báo lỗi thay vì gửi dữ liệu sai", () => {
  assert.deepEqual(parseOptions(EMPTY_SETTINGS), { options: {} });
  assert.deepEqual(parseOptions({ ...EMPTY_SETTINGS, tools: JSON.stringify([tool]) }).options, { tools: [tool] });
  assert.equal(parseOptions({ ...EMPTY_SETTINGS, tools: "[" }).toolsError, "json");
  assert.equal(parseOptions({ ...EMPTY_SETTINGS, tools: '{"a":1}' }).toolsError, "shape");
  assert.equal(parseOptions({ ...EMPTY_SETTINGS, output: "json_schema", schema: "" }).schemaError, "json");
  assert.equal(parseOptions({ ...EMPTY_SETTINGS, output: "json_schema", schema: '{"type":"object"}' }).options.response_format.type, "json_schema");
});

test("Mã mẫu Python dùng True, False và None", () => {
  assert.equal(toPython({ a: [true, null], b: {} }), '{\n    "a": [\n        True,\n        None,\n    ],\n    "b": {},\n}');
});
