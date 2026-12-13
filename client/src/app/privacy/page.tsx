"use client";

import Link from "next/link";
import { Logo } from "@/components/icons";
import { APP_NAME } from "@/lib/brand";
import { setLanguage, useLanguage } from "@/lib/i18n";

const PII_TYPES_VI = [
  "Số điện thoại Việt Nam & quốc tế",
  "Số CCCD / CMND",
  "Địa chỉ email",
  "Số thẻ thanh toán (tín dụng / ghi nợ)",
  "Số tài khoản ngân hàng",
  "Mã số BHYT / BHXH",
  "Số hộ chiếu",
  "Mã số thuế (MST)",
  "Biển số xe",
  "Ngày sinh",
];

const PII_TYPES_EN = [
  "Vietnamese & international phone numbers",
  "National ID (CCCD / CMND)",
  "Email addresses",
  "Payment card numbers",
  "Bank account numbers",
  "Health / social insurance IDs (BHYT / BHXH)",
  "Passport numbers",
  "Tax identification numbers (MST)",
  "License plate numbers",
  "Dates of birth",
];

const PROVIDERS = [
  "OpenAI",
  "Anthropic",
  "Google Gemini",
  "DeepSeek",
  "Alibaba Qwen",
  "Groq",
];

export default function PrivacyPage() {
  const { language } = useLanguage();
  const vi = language !== "en";

  return (
    <div className="min-h-dvh bg-[var(--canvas)] text-[var(--ink)]">
      <header className="sticky top-0 z-10 border-b border-[var(--line)] bg-[var(--surface)]">
        <div className="mx-auto flex h-14 max-w-4xl items-center justify-between gap-3 px-4 md:px-6">
          <Link href="/" className="flex items-center gap-2 text-base">
            <Logo />
          </Link>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setLanguage(vi ? "en" : "vi")}
              className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-semibold hover:bg-[var(--soft)]"
            >
              <span className={vi ? "text-[var(--brand)]" : "text-[var(--muted)]"}>VI</span>
              <span className="text-[var(--muted)]">/</span>
              <span className={!vi ? "text-[var(--brand)]" : "text-[var(--muted)]"}>EN</span>
            </button>
            <Link
              href="/login"
              className="inline-flex h-8 items-center rounded-lg border border-[var(--line)] bg-[var(--surface)] px-3 text-xs font-medium hover:bg-[var(--soft)]"
            >
              {vi ? "Đăng nhập" : "Sign in"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl space-y-6 px-4 py-8 md:px-6">
        <div className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wider text-[var(--brand)]">
            {vi ? "Chính sách dữ liệu & Quyền riêng tư" : "Data & Privacy Policy"}
          </p>
          <h1 className="text-2xl font-bold tracking-tight">
            {vi ? `${APP_NAME} xử lý dữ liệu prompt như thế nào?` : `How ${APP_NAME} handles prompt data`}
          </h1>
          <p className="text-sm text-[var(--muted)]">
            {vi
              ? "Tài liệu minh bạch dành cho Platform Admin và AI Engineer trước khi tích hợp ứng dụng doanh nghiệp qua AI Gateway."
              : "Transparency policy for Platform Admins and AI Engineers connecting enterprise applications through the AI Gateway."}
          </p>
        </div>

        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5 space-y-3">
          <h2 className="text-base font-semibold">
            {vi ? "1. Che dữ liệu cá nhân (PII) tự động" : "1. Automatic PII masking"}
          </h2>
          <p className="text-sm text-[var(--muted)] leading-relaxed">
            {vi
              ? "Mọi request đi qua Gateway đều được quét và che PII trước khi gửi tới bước chọn model (Router IRT v3) lẫn nhà cung cấp LLM bên ngoài — kể cả khi ứng dụng chưa gắn Guardrail Policy riêng. Giá trị gốc chỉ được khôi phục trong phiên trả về cho người dùng khi cấu hình cho phép."
              : "Every request passing through the Gateway is scanned and masked for PII before reaching the self-hosted IRT v3 router or any external LLM provider — even when the application has no custom Guardrail Policy attached."}
          </p>
          <ul className="grid gap-1.5 text-sm sm:grid-cols-2">
            {(vi ? PII_TYPES_VI : PII_TYPES_EN).map((item) => (
              <li key={item} className="flex items-center gap-2">
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--brand)]" aria-hidden="true" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
          <p className="rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-3 text-xs text-[var(--muted)]">
            <strong className="text-[var(--ink)]">{vi ? "Giới hạn hiện tại:" : "Current limitation:"}</strong>{" "}
            {vi
              ? "Họ tên người viết tự do trong câu văn hiện chưa được che tự động. Các ứng dụng nhạy cảm nên tránh đưa họ tên thật vào prompt hoặc áp dụng quy tắc lọc bổ sung."
              : "Free-text personal names are not automatically redacted yet. Sensitive applications should avoid sending real names or apply additional content rules."}
          </p>
        </section>

        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5 space-y-3">
          <h2 className="text-base font-semibold">
            {vi ? "2. Chính sách lưu trữ & nhật ký (Logs / Traces)" : "2. Storage & trace retention"}
          </h2>
          <ul className="space-y-2 text-sm text-[var(--muted)]">
            <li>
              <strong className="text-[var(--ink)]">{vi ? "Trace chỉ lưu metadata:" : "Metadata-only traces:"}</strong>{" "}
              {vi
                ? "Cơ sở dữ liệu chỉ lưu mã request, ứng dụng, phiên bản policy, model dự kiến/thực thi, độ trễ, số token, chi phí ước tính, số mục PII đã che và cờ an toàn. Nguyên văn prompt và câu trả lời không được lưu trong bảng trace."
                : "The database records request ID, application, policy version, selected/actual model, latency, token counts, estimated cost, masked PII count, and safety flags. Raw prompt and response bodies are not stored in traces."}
            </li>
            <li>
              <strong className="text-[var(--ink)]">{vi ? "Router IRT v3 tự host:" : "Self-hosted IRT v3 router:"}</strong>{" "}
              {vi
                ? "Dịch vụ chọn model chạy trong hạ tầng do nhóm vận hành (không gửi prompt sang dịch vụ định tuyến bên thứ ba) và không lưu nội dung câu hỏi (chỉ ghi mã băm phục vụ chẩn đoán)."
                : "Model selection runs in team-managed infrastructure (no third-party routing SaaS) and does not store prompt text (diagnostic logs record hashes only)."}
            </li>
            <li>
              <strong className="text-[var(--ink)]">{vi ? "Response Cache mã hóa (tùy chọn):" : "Encrypted response cache (optional):"}</strong>{" "}
              {vi
                ? "Chỉ bật theo từng Routing Policy với TTL giới hạn; các request bị gắn cờ an toàn hoặc nằm trong thử nghiệm A/B sẽ bỏ qua cache."
                : "Enabled per Routing Policy with bounded TTL; safety-flagged and A/B experiment requests bypass cache."}
            </li>
          </ul>
        </section>

        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5 space-y-3">
          <h2 className="text-base font-semibold">
            {vi ? "3. Quyền gửi ra nhà cung cấp LLM bên ngoài (External Egress)" : "3. External LLM provider egress"}
          </h2>
          <p className="text-sm text-[var(--muted)] leading-relaxed">
            {vi
              ? "Gateway chỉ chuyển tiếp nội dung (đã che PII) tới nhà cung cấp LLM bên ngoài khi ứng dụng được Platform Admin bật quyền External Egress và có API key hợp lệ được mã hóa lưu phía server. Khi tắt quyền egress, mọi lượt gọi ra provider ngoài đều bị chặn."
              : "The Gateway forwards PII-masked prompts to external LLM providers only when Platform Admin enables External Egress for the application and configures server-side encrypted provider credentials. Disabling egress blocks all external calls."}
          </p>
          <div className="flex flex-wrap gap-2">
            {PROVIDERS.map((provider) => (
              <span
                key={provider}
                className="rounded-full border border-[var(--line)] bg-[var(--surface-subtle)] px-3 py-1 text-xs font-medium"
              >
                {provider}
              </span>
            ))}
          </div>
        </section>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 text-xs text-[var(--muted)]">
          <span>{APP_NAME} AI Gateway · P-135</span>
          <div className="flex items-center gap-4">
            <Link href="/" className="hover:text-[var(--ink)] hover:underline">
              {vi ? "Trang giới thiệu" : "Home"}
            </Link>
            <Link href="/login" className="hover:text-[var(--ink)] hover:underline">
              {vi ? "Đăng nhập Dashboard" : "Dashboard Sign in"}
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
