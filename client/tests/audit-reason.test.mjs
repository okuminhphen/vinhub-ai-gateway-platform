import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled");
const { isAuditReasonValid, AUDIT_REASON_MAX_CHARS } = await import(
  pathToFileURL(path.join(compiled, "lib", "auditReason.js")).href
);

test("Lý do ngắn, chữ lặp và ký hiệu đều hợp lệ", () => {
  for (const reason of ["OK", "eeeeee", "!", "  Kích hoạt v32  ", "a".repeat(AUDIT_REASON_MAX_CHARS)]) {
    assert.equal(isAuditReasonValid(reason), true, reason);
  }
});

test("Lý do cần có nội dung và nằm trong giới hạn ký tự", () => {
  for (const reason of ["", "   ", "a".repeat(AUDIT_REASON_MAX_CHARS + 1)]) {
    assert.equal(isAuditReasonValid(reason), false, reason);
  }
});
