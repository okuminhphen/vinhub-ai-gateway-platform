import { getToken } from "./f02Api";

export type ReviewDecision = "approve" | "reject";

type ChatReply = { response: string; analysis: string; session_id: string };
type ChatInput = { message: string; session_id?: string };
type ReviewInput = { session_id: string; resume: ReviewDecision };

export const apiBase = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

function isChatReply(value: unknown): value is ChatReply {
  return (
    typeof value === "object" &&
    value !== null &&
    "response" in value &&
    typeof value.response === "string" &&
    "analysis" in value &&
    typeof value.analysis === "string" &&
    "session_id" in value &&
    typeof value.session_id === "string" &&
    value.session_id.length > 0
  );
}

async function postChat(path: "/chat" | "/chat/resume", body: ChatInput | ReviewInput) {
  const signal = AbortSignal.timeout(120_000);
  let response: Response;

  try {
    response = await fetch(`${apiBase}/api/v1${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      },
      body: JSON.stringify(body),
      signal,
    });
  } catch {
    throw new Error(
      signal.aborted
        ? "Trợ lý phản hồi quá lâu. Vui lòng thử lại."
        : "Không kết nối được với máy chủ. Vui lòng kiểm tra kết nối và thử lại.",
    );
  }

  if (response.status === 401) {
    throw new Error("Bạn cần đăng nhập dashboard để dùng trợ lý. Hãy đăng nhập rồi thử lại.");
  }
  if (response.status === 404) {
    throw new Error("Phiên trò chuyện không còn hiệu lực hoặc trợ lý không bật ở môi trường này.");
  }
  if (!response.ok) {
    throw new Error("Máy chủ không xử lý được yêu cầu. Vui lòng thử lại.");
  }

  const data: unknown = await response.json().catch(() => null);
  if (!isChatReply(data)) {
    throw new Error("Máy chủ trả về phản hồi không hợp lệ. Vui lòng thử lại.");
  }

  return data;
}

export function sendMessage(message: string, sessionId?: string) {
  return postChat("/chat", { message, session_id: sessionId });
}

export function submitReview(sessionId: string, decision: ReviewDecision) {
  return postChat("/chat/resume", { session_id: sessionId, resume: decision });
}
