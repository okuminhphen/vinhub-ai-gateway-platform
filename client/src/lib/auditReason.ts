import { tr } from "./i18n";

/**
 * Lý do audit khi kích hoạt, khôi phục hoặc triển khai policy (F03).
 * Khớp `validate_audit_reason` trong src/models/policy.py để nút chỉ bật khi server sẽ nhận.
 */
export const AUDIT_REASON_MIN_CHARS = 20;
export const AUDIT_REASON_MIN_WORDS = 3;
const REPEATED_LETTER_WORD = /^(\p{L})\1{2,}$/u;

export function isAuditReasonValid(value: string): boolean {
  const text = value.trim();
  const words = text.split(/\s+/).filter(Boolean);
  return (
    Array.from(text).length >= AUDIT_REASON_MIN_CHARS &&
    words.length >= AUDIT_REASON_MIN_WORDS &&
    !words.some((word) => REPEATED_LETTER_WORD.test(word))
  );
}

export function auditReasonHint(): string {
  return tr(
    `Ghi rõ vì sao thay đổi, tối thiểu ${AUDIT_REASON_MIN_CHARS} ký tự và ${AUDIT_REASON_MIN_WORDS} từ.`,
    `Say why you are making this change, at least ${AUDIT_REASON_MIN_CHARS} characters and ${AUDIT_REASON_MIN_WORDS} words.`,
  );
}
