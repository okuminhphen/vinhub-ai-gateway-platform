import type { ChatMessage, Completion, RequestOptions } from "./f02Api";

/** Một lượt gửi: phần message mới của lượt đó và câu trả lời (nếu có). */
export type ChatTurn = { sent: ChatMessage[]; completion?: Completion; skipped?: boolean };
export type OutputKind = "text" | "json_object" | "json_schema";
export type RequestSettings = { system: string; remember: boolean; tools: string; output: OutputKind; schema: string };

export const EMPTY_SETTINGS: RequestSettings = { system: "", remember: true, tools: "", output: "text", schema: "" };

export function replyOf(turn: ChatTurn | undefined): ChatMessage | undefined {
  return turn?.completion?.choices[0]?.message;
}

/** Lượt cuối còn hiệu lực đang chờ người dùng nhập kết quả tool. Lượt lỗi không tính nên có thể gửi lại. */
export function waitingForTools<T extends ChatTurn>(turns: T[]): T | undefined {
  const last = turns.filter((turn) => turn.completion && !turn.skipped).at(-1);
  return replyOf(last)?.tool_calls?.length ? last : undefined;
}

/** Hội thoại gửi lên Gateway. Tắt nhớ hội thoại thì kết quả tool vẫn phải đi cùng câu hỏi đã sinh ra nó. */
export function buildMessages(turns: ChatTurn[], next: ChatMessage[], settings: RequestSettings): ChatMessage[] {
  const done = turns.filter((turn) => turn.completion && !turn.skipped);
  let context = done;
  if (!settings.remember) {
    const start = next[0]?.role === "tool" ? done.map((turn) => turn.sent[0]?.role).lastIndexOf("user") : done.length;
    context = done.slice(Math.max(start, 0));
  }
  const system = settings.system.trim();
  return [
    ...(system ? [{ role: "system", content: system } as ChatMessage] : []),
    ...context.flatMap((turn) => [...turn.sent, replyOf(turn)].filter((message) => message !== undefined)),
    ...next,
  ];
}

type Parsed = { options: RequestOptions; toolsError?: "json" | "shape"; schemaError?: "json" | "shape" };

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

function parse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/** Đọc ô Tools và ô JSON schema. Có lỗi thì không gửi; chi tiết sâu hơn do Gateway kiểm tra. */
export function parseOptions(settings: RequestSettings): Parsed {
  const result: Parsed = { options: {} };
  if (settings.tools.trim()) {
    const tools = parse(settings.tools);
    const valid = Array.isArray(tools) && tools.every((tool) =>
      isObject(tool) && tool.type === "function" && isObject(tool.function) && typeof tool.function.name === "string");
    if (tools === undefined) result.toolsError = "json";
    else if (!valid) result.toolsError = "shape";
    else if (tools.length) result.options.tools = tools;
  }
  if (settings.output === "json_object") result.options.response_format = { type: "json_object" };
  if (settings.output === "json_schema") {
    const schema = parse(settings.schema);
    if (schema === undefined) result.schemaError = "json";
    else if (!isObject(schema)) result.schemaError = "shape";
    else result.options.response_format = { type: "json_schema", json_schema: { name: "ket_qua", schema } };
  }
  return result;
}

/** Giá trị JSON viết theo cú pháp Python cho mã mẫu. */
export function toPython(value: unknown, indent = 0): string {
  if (value === null || value === undefined) return "None";
  if (typeof value === "boolean") return value ? "True" : "False";
  if (typeof value !== "object") return JSON.stringify(value);
  const pad = "    ".repeat(indent + 1);
  const items = Array.isArray(value)
    ? value.map((item) => toPython(item, indent + 1))
    : Object.entries(value).map(([key, item]) => `${JSON.stringify(key)}: ${toPython(item, indent + 1)}`);
  const [open, close] = Array.isArray(value) ? "[]" : "{}";
  return items.length ? `${open}\n${items.map((item) => `${pad}${item},\n`).join("")}${"    ".repeat(indent)}${close}` : open + close;
}
