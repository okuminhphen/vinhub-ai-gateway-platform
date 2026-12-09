# Review lượt 3: Feature 009 (PR #110, #102, #104)

> File tạm để chuyển review cho agent khác đọc. Không commit file này.

Claude chỉ đọc diff, không chạy test. Phần kết quả test dựa trên báo cáo của Antigravity: 1313 pass, 7 skip, `check_local` đạt 7/7.

| PR | Commit | Kết luận |
|---|---|---|
| #110 `fix/009-safety4-followups` | `7f9796d` | **Code đạt.** Mục "Hồi quy sau safety-4" trong mô tả PR phải sửa (R3-1). |
| #102 `docs/readme-guardrails-reliability` | `1bd5ff0` | **Đạt.** |
| #104 `feature/f05-bipia-injection-eval` | `eaeb58b` | **Đạt.** |

## Đã xác minh ở #110

**R2-1 đã sửa.** `create_app` giờ chỉ còn 1 câu INSERT, đã bỏ `UndefinedColumn` và f-string. Lỗi trùng tên trả về 409 như cũ.

**R2-2 đã sửa:**
- `expected_scope` được kiểm cùng lúc với các điều kiện mismatch, trước khi gọi `resolve_gate`. Test có `wrong_resolver.calls == 0`.
- `validation.md` dòng 35 và 53 đã có ghi chú "chỉ có hiệu lực sau khi nối `injection_risk`".

**Các sửa thêm hợp lý:**
- Test nâng cấp schema cũ giờ seed dòng `applications` bằng SQL của schema 001.
- Chuỗi AWS key giả được tách ra để bộ quét secret không báo nhầm.

**Ghi chú, không chặn merge:** `test_evaluation_activation.py` đổi policy thử từ global sang `app_001`. Hệ quả là test tích hợp API kích hoạt không còn chạy qua nhánh Global Policy. Phần đó hiện chỉ có unit test trong `test_feature_009.py`. Nên bổ sung một test kích hoạt global end-to-end sau Demo Day.

## R3-1. Lệnh hồi quy trong mô tả #110 sẽ bị từ chối

**Vấn đề:** Lệnh hiện tại chạy lại hồi quy cho **chính** `policy_v20`, nhưng `policy_v20` đã có approval lưu từ lượt chạy với safety-3.

**Vì sao bị từ chối:**
- `RegressionApproval.binding` gồm `candidate_snapshot_hash` và `baseline_snapshot_hash`.
- Hai hash này tính từ `effective_config`, mà `effective_config` có `f01_runtime_hash`.
- Đổi từ safety-3 sang safety-4 làm `f01_runtime_hash` thay đổi, nên approval mới khác approval đã lưu.
- `prepare_run` (`src/manage_regression.py` khoảng dòng 311) báo `The saved approval no longer matches this regression configuration`. CLI dừng với lỗi `The regression inputs do not match the approved configuration`.
- `--replace-approval` không giải quyết được, vì cờ này chỉ cho đổi sang dataset version mới.

**Cách đúng:** tạo phiên bản policy mới có cấu hình y hệt `policy_v20`, rồi chạy hồi quy cho phiên bản đó. Nhóm đã làm theo cách này với v21 ở nhánh `eval/policy-v20-evidence`. Sửa mục "Hồi quy sau safety-4" trong mô tả PR thành 4 bước:

1. **Admin tạo phiên bản mới** trên màn Policies, hoặc gọi `PATCH /api/v1/admin/routing-policies/{policy_id}` mà không đổi trường nào ngoài tên/ghi chú, để có `policy_v2x` với cấu hình giống `policy_v20`.
   - Kiểm tra `injection_action` vẫn là `flag`.
   - Nếu PATCH rỗng không tạo được phiên bản mới, ghi rõ cách đã dùng.
2. **Chạy hồi quy** bằng `--version policy_v2x`. Các tham số còn lại giữ nguyên như mô tả hiện tại.
3. **Ghi chú về classifier trong fingerprint:**
   - Fingerprint có model classifier. Bằng chứng tạo trên dev với `gpt-4o-mini` chỉ khớp với runtime cũng dùng `gpt-4o-mini`.
   - Ghi rõ classifier dùng khi chạy, và nhắc rằng nếu server đổi sang `gpt-5.4-nano` thì phải chạy hồi quy lại.
   - Không tự đổi env.
4. **Kết quả mong đợi:**
   - Lệnh in `<run_id> pass`.
   - Màn Policies hiện `runtime_check.status = match` cho `policy_v2x`.
   - Admin kích hoạt `policy_v2x` với lý do HITL (10–500 ký tự).
   - `policy_v20` vẫn còn để rollback, nhưng sẽ báo lệch fingerprint.

Chỉ sửa mô tả PR, không sửa code. Không tự chạy lệnh live.

## Merge khi GitHub Actions bị chặn vì billing

Người dùng đã quyết định:

**Phụng (chủ luồng) cho phép merge cả ba PR dựa trên kết quả `check_local` chạy local, ngày 03/12/2026, trong lúc GitHub Actions bị khóa billing.** Chỉ được merge khi đáp ứng đủ các điều kiện dưới đây.

Nếu được phép merge theo kết quả kiểm tra local:

1. **Thứ tự merge:** #104 → #102 → #110.
   - Trước mỗi lần merge, cập nhật nhánh theo `origin/develop`.
   - Chạy lại `.\.venv\Scripts\python.exe scripts/check_local.py` **đầy đủ 7 bước** trên đúng commit sẽ merge.
   - Riêng #110, chạy thêm pytest có `P135_TEST_POSTGRES_URL`.
2. **Ghi bằng chứng vào comment của từng PR:** "CI bị chặn vì billing; local check_local 7/7 PASS tại commit <sha>", kèm số test pass và skip.
3. **Nếu branch protection chặn merge** (required checks): dừng lại và báo. Không dùng `--admin`, không bypass, không tắt rule.
4. **Sau khi merge xong cả ba**, chạy `check_local.py` trên `origin/develop` mới và báo kết quả.

## Báo lại

- Đoạn mô tả "Hồi quy sau safety-4" đã sửa (nguyên văn).
- Trạng thái merge của #104, #102, #110, kèm sha merge.
- Kết quả `check_local.py` trên `develop` sau khi merge.
