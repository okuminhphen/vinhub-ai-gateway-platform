import assert from "node:assert/strict";
import path from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";

const compiled = path.join(process.env.F05_CONTRACT_DIR, "compiled");
const { isAuditReasonValid, AUDIT_REASON_MIN_CHARS, AUDIT_REASON_MIN_WORDS } = await import(
  pathToFileURL(path.join(compiled, "lib", "auditReason.js")).href
);

test("Ngưỡng khớp validate_audit_reason của backend", () => {
  assert.equal(AUDIT_REASON_MIN_CHARS, 20);
  assert.equal(AUDIT_REASON_MIN_WORDS, 3);
});

test("Lý do gõ bừa như mentor thấy trên live bị từ chối", () => {
  for (const reason of ["xác nhận jjjjj", "jjjjjjjjjjjjjjjjjjjjjjjj", "xác nhận kích hoạt jjjjj aaaa", "   ", "Kích hoạt v32"]) {
    assert.equal(isAuditReasonValid(reason), false, reason);
  }
});

test("Lý do có nghĩa được nhận, kể cả có số và khoảng trắng thừa", () => {
  for (const reason of ["Kích hoạt policy demo", "Khôi phục v31 do chi phí tăng", "  Kích   hoạt v32 sau benchmark  ", "Giảm phí 111 USD mỗi ngày"]) {
    assert.equal(isAuditReasonValid(reason), true, reason);
  }
});
