import { tr } from "./i18n";

export const AUDIT_REASON_MAX_CHARS = 500;

export function isAuditReasonValid(value: string): boolean {
  const length = Array.from(value.trim()).length;
  return length > 0 && length <= AUDIT_REASON_MAX_CHARS;
}

export function auditReasonHint(): string {
  return tr("Nhập lý do thay đổi.", "Enter a reason for this change.");
}
