"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { sendMessage, submitReview } from "@/lib/api";
import type { ReviewDecision } from "@/lib/api";

type Message = { role: "user" | "assistant" | "review"; text: string };
type Action = { message: string } | { decision: ReviewDecision; sessionId: string };

const roleLabels = { user: "Bạn", assistant: "Trợ lý AI", review: "Yêu cầu xác nhận" };
const maxMessageLength = 5000;

function BrandMark() {
  return <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>;
}

function ChatMessage({ message }: { message: Message }) {
  return (
    <li className={`message message--${message.role}`}>
      <span className="message-label">{roleLabels[message.role]}</span>
      <p>{message.text}</p>
    </li>
  );
}

export default function Home() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [sessionId, setSessionId] = useState<string>();
  const [reviewRequired, setReviewRequired] = useState(false);
  const [pending, setPending] = useState<Action | null>(null);
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const transcript = useRef<HTMLElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const reviewActions = useRef<HTMLDivElement>(null);
  const message = draft.trim();
  const tooLong = Array.from(message).length > maxMessageLength;
  const canSend = message.length > 0 && !tooLong && !pending && !reviewRequired;

  useEffect(() => {
    const container = transcript.current;
    if (container) container.scrollTop = container.scrollHeight;
  }, [messages, pending]);

  useEffect(() => {
    if (pending || !messages.length) return;
    if (reviewRequired) reviewActions.current?.focus({ preventScroll: true });
    else input.current?.focus({ preventScroll: true });
  }, [messages, pending, reviewRequired]);

  async function run(action: Action) {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(action);
    setError("");

    try {
      const reply = "message" in action
        ? await sendMessage(action.message, sessionId)
        : await submitReview(action.sessionId, action.decision);
      const needsReview = reply.analysis === "HITL interrupt";
      const nextMessages: Message[] = [];

      if ("message" in action) {
        nextMessages.push({ role: "user", text: action.message });
        setDraft("");
      }

      nextMessages.push({
        role: needsReview ? "review" : "assistant",
        text: needsReview
          ? reply.response
              .replace(/^\[CẦN PHÊ DUYỆT\]\s*/, "")
              .replace(/ POST \/chat\/resume.*$/, "")
          : reply.response,
      });
      setMessages((previous) => [...previous, ...nextMessages]);
      setSessionId(reply.session_id);
      setReviewRequired(needsReview);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Có lỗi xảy ra. Vui lòng thử lại.");
    } finally {
      setPending(null);
      inFlight.current = false;
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSend) void run({ message });
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    event.currentTarget.form?.requestSubmit();
  }

  function decide(decision: ReviewDecision) {
    if (sessionId && reviewRequired) void run({ sessionId, decision });
  }

  return (
    <div className="workspace">
      <header className="topbar">
        <div className="topbar-inner">
          <BrandMark />
          <span className="brand-name">P-135</span>
        </div>
      </header>

      <main className="conversation">
        <section className="transcript" ref={transcript} aria-label="Cuộc trò chuyện" tabIndex={0}>
          <div className="chat-width transcript-inner">
            <div className={messages.length || pending ? "sr-only" : "welcome"}>
              <div className="welcome-mark"><BrandMark /></div>
              <h1>Trợ lý AI</h1>
              <p>Nhập câu hỏi để bắt đầu cuộc trò chuyện.</p>
            </div>

            <div role="log" aria-label="Tin nhắn trong cuộc trò chuyện">
              <ol className="messages">
                {messages.map((item, index) => <ChatMessage key={index} message={item} />)}
                {pending && "message" in pending && (
                  <ChatMessage message={{ role: "user", text: pending.message }} />
                )}
              </ol>
            </div>
            {pending && <p className="progress" role="status">Trợ lý đang xử lý…</p>}
            {reviewRequired && (
              <div
                className="review-actions"
                ref={reviewActions}
                aria-label="Quyết định xác nhận"
                role="group"
                tabIndex={-1}
              >
                <button
                  className="button button-secondary"
                  type="button"
                  disabled={!!pending}
                  onClick={() => decide("reject")}
                >
                  Từ chối
                </button>
                <button
                  className="button button-primary"
                  type="button"
                  disabled={!!pending}
                  onClick={() => decide("approve")}
                >
                  Duyệt
                </button>
              </div>
            )}
          </div>
        </section>

        <div className="composer-area">
          <form className="chat-width" onSubmit={handleSubmit}>
            <label className="composer-label" htmlFor="message">Tin nhắn</label>
            <div className="composer">
              <textarea
                ref={input}
                id="message"
                value={draft}
                rows={2}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={reviewRequired ? "Chọn Duyệt hoặc Từ chối để tiếp tục" : "Nhập câu hỏi của bạn…"}
                aria-describedby="composer-hint"
                aria-invalid={tooLong}
                readOnly={!!pending || reviewRequired}
              />
              <button className="button button-primary send-button" type="submit" disabled={!canSend}>
                Gửi <span aria-hidden="true">↑</span>
              </button>
            </div>
            <p className="composer-hint" id="composer-hint">
              {tooLong ? "Tin nhắn tối đa 5.000 ký tự." : "Enter để gửi · Shift + Enter để xuống dòng"}
            </p>
            {error && <p className="error" role="alert">{error}</p>}
          </form>
        </div>
      </main>
    </div>
  );
}
