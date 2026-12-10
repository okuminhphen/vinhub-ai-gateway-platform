# Bằng chứng đánh giá bổ sung (G3) — người dùng thử, coverage và test theo tiêu chí Must

> Bảng Must → test cập nhật ngày 10/12/2026 theo router IRT v3. Các test có chữ `jev` vẫn chạy để giữ hành vi của trace cũ và bộ chạy benchmark Jev.

- **Ngày cập nhật**: 2026-12-09
- **Nhánh nguồn**: `origin/develop` `807429d` cộng PR #142 (`fix/mentor-0812-code`)
- **Lý do**: Bổ sung ba phần mentor nêu ở L135-305 còn thiếu trong báo cáo G3: ý kiến người dùng thử kèm việc đã sửa, số coverage và bảng tiêu chí Must → test.

## 1. Phản hồi của 5 người dùng thử

Nguồn: [phiếu khảo sát](Phản%20hồi%20trải%20nghiệm%20thử%20AI%20Agent%20Gateway%20(Câu%20trả%20lời).xlsx), 5 phiếu gửi từ 06/12 23:56 đến 07/12 23:06. Tên là biệt danh người dùng tự điền.

Điểm hài lòng quy đổi từ câu 11 theo thang 5 mức: Rất hài lòng = 5, Hài lòng = 4, Bình thường = 3, Không hài lòng = 2, Rất không hài lòng = 1.

| Người dùng | Vai trò | Hài lòng (1–5) | Dễ dùng | Chọn model | Chất lượng trả lời | Tiếp tục dùng |
| --- | --- | --- | --- | --- | --- | --- |
| Bích An | AI Engineer / ML Engineer | 5 | Dễ dùng | Khá hợp lý | Đáp ứng hoàn toàn | Chắc chắn sẽ dùng |
| Quân | AI Engineer / ML Engineer | 3 | Bình thường | Tương đối hợp lý | Đáp ứng một phần | Chưa quyết định |
| Hehe | Tech Lead / Platform Admin | 4 | Dễ dùng | Tương đối hợp lý | Đáp ứng phần lớn | Có khả năng dùng |
| Fen | Backend / Full-stack Developer | 4 | Dễ dùng | Khá hợp lý | Đáp ứng phần lớn | Có khả năng dùng |
| Lực | Sinh viên / Nghiên cứu AI | 4 | Bình thường | Khá hợp lý | Đáp ứng phần lớn | Chưa quyết định |

**Điểm hài lòng trung bình: 4,0 / 5.** Cả 5 người đánh giá tốc độ ở mức Nhanh hoặc Bình thường, và cách chọn model ở mức Tương đối hợp lý trở lên. Hai người chưa quyết định tiếp tục dùng.

### Ý kiến nguyên văn và việc đã sửa

| Người dùng | Ý kiến (câu 12, nguyên văn) | Việc đã làm | Ngày | Trạng thái |
| --- | --- | --- | --- | --- |
| Bích An | "Nhóm nên tăng độ bảo mật và phát triển thêm nhiều model hơn" | Che PII trước khi gửi nội dung sang Jev, kể cả khi app chưa gắn guardrail (PR #136). Thêm mẫu nhận diện câu cài lệnh tiếng Việt `safety-5` (PR #142). Phần thêm model: router IRT trên nhánh `feature/irt-router-v2` đang đo thang 5 model, chưa merge. | 08/12, 09/12 | Bảo mật: đã sửa. Thêm model: đang làm |
| Quân | "mình góp ý tí là sản phẩm của bạn bị dính i18n multi-language chưa đúng nhé" | Dịch toàn bộ chuỗi tiếng Anh cố định ở Applications (tiêu đề, nút, cột bảng key, hộp thoại tạo app/key, thu hồi, egress), nhãn "Dự phòng", "Độ trễ", "Độ tin cậy" ở Playground và Request Traces. Tên riêng như Playground, Request ID, Model, Policy giữ nguyên. Các màn F03–F05 khác chưa rà hết. | 09/12 | Đã sửa luồng chính |
| Hehe | "Tạo key xong mình muốn có nút mở ngay chỗ có lệnh mẫu để biết thay key vào đâu rồi chạy thử request đầu tiên" | Hộp thoại "Đã tạo key" hiện lệnh curl đã điền sẵn key vừa tạo, có nút sao chép lệnh chạy thử và nút mở tab Tích hợp. Tab Tích hợp ghi rõ thay `gw_YOUR_GATEWAY_KEY` bằng key của bạn. Lệnh mẫu dùng URL Gateway công khai (PR #133). | 08/12, 09/12 | Đã sửa |
| Fen | "Khi xem trên điện thoại mình muốn thấy tên model và lý do chọn ngay đầu câu trả lời để đỡ phải kéo xuống nhất là với câu trả lời dài" | Playground hiện câu "Lý do chọn" đọc được và cảnh báo rõ khi trả lời bằng model dự phòng (PR #138). Tên model vẫn nằm dưới câu trả lời. | 08/12 | Một phần |
| Lực | "Lúc dò request chậm hoặc tốn tiền mình muốn thấy cả độ trễ lẫn chi phí ngay trong danh sách và sắp xếp từ cao xuống để biết nên mở trace nào trước" | Danh sách Request Traces đã có cột Chi phí và Latency. Chưa sắp xếp được theo hai cột này. | — | Một phần |

## 2. Coverage của bộ test backend

Lệnh đo, cùng tham số với bước `tests` của `scripts/check_local.py`. Biến `P135_TEST_POSTGRES_URL` trỏ tới database test riêng để chạy cả `tests/postgres/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests eval/test_jev_public_benchmark.py --cov=src --cov-report=term --cov-report=xml
```

| Ngày | Commit | Kết quả test | Coverage dòng của `src/` |
| --- | --- | --- | --- |
| 09/12/2026 | `7e2101b` (PR #142) | 1665 passed, 7 skipped, 0 failed (9 phút 50 giây) | **92%** (14.033 dòng, 1.130 dòng chưa chạy) |

7 test bị bỏ qua gồm test Redis (cần `P135_TEST_REDIS_URL`) và bộ đo cache chỉ chạy khi đặt `P135_TEST_F01_CACHE_BENCHMARK=1`. Khi thiếu `P135_TEST_POSTGRES_URL`, các test trong `tests/postgres/` cũng bị bỏ qua và coverage thấp hơn vì không chạy store PostgreSQL. Báo cáo XML nằm ở `coverage.xml` sau mỗi lần chạy.

## 3. Tiêu chí Must → test

Tiêu chí lấy từ [PRD mục 6](../g1/PRD.md#6-tính-năng-và-tiêu-chí-nghiệm-thu). Mỗi dòng nêu test tiêu biểu, không phải toàn bộ test liên quan. Test trong `tests/postgres/` cần PostgreSQL.

### F01. Intelligent Auto Routing

| Tiêu chí | Test |
| --- | --- |
| `model=auto` chọn model theo policy; phân loại lỗi hoặc dưới ngưỡng dùng tuyến an toàn | [test_irt_router.py](../../tests/test_services/test_irt_router.py) `test_uses_router_choice_and_its_fallback_chain`, `test_mode_follows_policy_strategy`, `test_router_failure_uses_default_then_other_router_models` · [test_smart_routing_api.py](../../tests/test_api/test_smart_routing_api.py) `test_dynamic_smart_routing_policy_without_tiers` · [test_smart_routing.py](../../tests/test_services/test_smart_routing.py) `test_invalid_jev_choice_and_low_probability_fallback` · [test_embedding_classifier.py](../../tests/test_services/test_embedding_classifier.py) `test_router_takes_safe_route_when_embedding_is_unconfident` |
| Chỉ liệt kê và thực thi model được cấp quyền | [test_gateway.py](../../tests/test_api/test_gateway.py) `test_gateway_requires_its_own_active_app_key_and_refuses_unknown_models`, `test_gateway_excludes_models_disabled_in_f03_catalog` |
| Fallback theo thứ tự, trong giới hạn lượt, thời gian và ngân sách | [test_prompt_routing_fallback.py](../../tests/test_services/test_prompt_routing_fallback.py) · [test_call_costs_attempts.py](../../tests/test_api/test_call_costs_attempts.py) `test_playground_fallback_lists_model_status_and_error_per_attempt` · [test_active_policy_gateway.py](../../tests/postgres/test_active_policy_gateway.py) `test_empty_answers_try_every_model_and_budget_exhaustion_stops_fallback` |
| Kiểm egress và che PII trước mọi lượt gửi ra ngoài | [test_irt_router.py](../../tests/test_services/test_irt_router.py) `test_router_receives_redacted_conversation_and_tools` · [test_prompt_routing_integration.py](../../tests/test_services/test_prompt_routing_integration.py) · [test_active_policy_gateway.py](../../tests/postgres/test_active_policy_gateway.py) `test_router_payload_is_masked_when_app_has_no_guardrail`, `test_active_policy_checks_egress_and_rejects_stale_catalog_binding` |
| `injection_action=block` trả `400 SAFETY_BLOCKED` trước classifier và provider | [test_feature_009.py](../../tests/test_services/test_feature_009.py) `test_gateway_blocks_prompt_injection_when_policy_action_is_block`, `test_gateway_http_chat_completions_returns_400_safety_blocked` · [test_prompt_safety.py](../../tests/test_services/test_prompt_safety.py) |
| `injection_action=flag` vẫn định tuyến, gắn cờ vào trace | [test_feature_009.py](../../tests/test_services/test_feature_009.py) `test_gateway_flags_but_routes_when_policy_action_is_flag` · [test_gateway.py](../../tests/test_api/test_gateway.py) `test_gateway_flags_prompt_injection_but_still_routes` |
| Trace ghi model, lý do, fallback, độ trễ và chi phí | [test_observability_traces.py](../../tests/test_api/test_observability_traces.py) `test_fallback_trace_matches_contract` · [test_observability_classifier_cost.py](../../tests/test_api/test_observability_classifier_cost.py) `test_trace_detail_lists_classifier_call_and_full_request_cost` |

### F02. Application Integration & API Key Management

| Tiêu chí | Test |
| --- | --- |
| Engineer chỉ truy cập phạm vi được cấp, Admin truy cập toàn hệ thống | [test_applications.py](../../tests/test_f02/test_applications.py) `test_list_is_scoped_by_role`, `test_engineer_cannot_read_or_patch_other_app_even_with_id` · [test_playground.py](../../tests/test_f02/test_playground.py) `test_playground_lists_no_models_for_app_outside_scope` |
| Key chỉ hiện đầy đủ lúc tạo; key sai, đã thu hồi hoặc app tắt bị chặn trước provider | [test_keys.py](../../tests/test_f02/test_keys.py) `test_create_key_shows_plaintext_once_with_prefix`, `test_revoke_204_then_gateway_rejects_with_zero_provider_calls`, `test_wrong_or_unknown_key_rejected_zero_provider_calls` · [test_local_model_demo.py](../../tests/postgres/test_local_model_demo.py) `test_denied_key_disabled_app_and_oversize_never_dispatch` |
| Platform Admin bật hoặc tắt egress, có audit, áp dụng ngay | [test_feature_009.py](../../tests/test_services/test_feature_009.py) `test_application_egress_update_requires_platform_admin_and_audits` · [test_feature_009_postgres.py](../../tests/postgres/test_feature_009_postgres.py) `test_active_policy_gateway_app_allows_egress_respects_column_and_status` |
| Playground dùng danh tính app; response và trace cùng mã request | [test_gateway.py](../../tests/test_api/test_gateway.py) `test_gateway_and_playground_share_router_and_trace` · [test_observability_gateway.py](../../tests/test_api/test_observability_gateway.py) `test_f02_playground_links_to_success_and_fallback_traces` |

### F03. Model & Routing Policy Management

| Tiêu chí | Test |
| --- | --- |
| Xác minh provider và model trước khi dùng | [test_f03_verification.py](../../tests/postgres/test_f03_verification.py) `test_verify_catalog_then_validate_and_require_production_gate` · [test_provider_credentials.py](../../tests/postgres/test_provider_credentials.py) |
| Kích hoạt hoặc khôi phục đúng phiên bản, audit ghi người xác nhận và lý do | [test_routing_direct_activation.py](../../tests/test_api/test_routing_direct_activation.py) `test_routing_policy_one_app_and_direct_activate_rollback`, `test_activation_rejects_unreadable_audit_reason_and_keeps_policy_inactive` · [test_g1_rollback_preview.py](../../tests/postgres/test_g1_rollback_preview.py) `test_activation_and_explicit_rollback_record_trace_and_audit` |
| Policy dùng chung: công bố v2 rồi áp dụng cho một app, app còn lại giữ v1 | [test_routing_direct_activation.py](../../tests/test_api/test_routing_direct_activation.py) `test_shared_policy_publish_assign_rollout_and_restore` · [test_active_policy_gateway.py](../../tests/postgres/test_active_policy_gateway.py) `test_gateway_resolves_shared_versions_and_keeps_app_egress` |
| Một app nhiều Guardrail Policy; gỡ đúng guardrail được chọn | [test_admin_guardrail.py](../../tests/test_api/test_admin_guardrail.py) `test_guardrail_crud_versioning_activate_rollback_and_simulator` · [test_guardrail.py](../../tests/test_services/test_guardrail.py) `test_combined_guardrails_block_against_original_text_and_mask_all_required_entities` |
| Cấu hình sai hoặc thiếu xác nhận bị chặn, policy đang chạy giữ nguyên | [test_evaluation_consumers.py](../../tests/test_services/test_evaluation_consumers.py) `test_f03_requires_admin_confirm_and_rechecks_source_for_activate_and_rollback` · [test_g1_rollback_preview.py](../../tests/postgres/test_g1_rollback_preview.py) `test_rollback_rejection_keeps_active_version_and_history` |
| App chưa có policy riêng dùng Global Policy | [test_active_policy_gateway.py](../../tests/postgres/test_active_policy_gateway.py) `test_auto_routes_from_postgres_share_playground_and_gateway` · [test_feature_009.py](../../tests/test_services/test_feature_009.py) `test_f05_gate_provider_enforces_global_scope_for_global_policy` |

### F04. AI Gateway Observability & Monitoring

| Tiêu chí | Test |
| --- | --- |
| Chỉ thấy dữ liệu trong phạm vi quyền | [test_observability_access.py](../../tests/test_services/test_observability_access.py) `test_engineer_scope_cannot_be_widened` · [test_observability_traces.py](../../tests/test_api/test_observability_traces.py) `test_out_of_scope_trace_and_missing_trace_return_same_error` · [test_observability_metrics.py](../../tests/test_api/test_observability_metrics.py) `test_metrics_reject_missing_auth_and_outside_app` |
| Vượt ngưỡng chi phí hoặc độ trễ thì Dashboard hiện cảnh báo | [test_observability_alerts.py](../../tests/test_services/test_observability_alerts.py) `test_only_strictly_over_threshold_alerts` · [test_observability_alerts.py](../../tests/test_api/test_observability_alerts.py) `test_alerts_apply_app_and_system_scope` |
| Phân biệt cửa sổ rỗng, giá trị 0 và thiếu nguồn đo | [test_observability_routing_value.py](../../tests/test_api/test_observability_routing_value.py) `test_empty_window_has_no_measurements` · [test_observability_postgres.py](../../tests/postgres/test_observability_postgres.py) `test_t025_atomic_save_rollback_replay_conflict_pagination_and_null_zero_latency` |

### F05. Routing Evaluation & Optimization

| Tiêu chí | Test |
| --- | --- |
| Báo cáo router so với Fixed-cheap và Fixed-strong: cấu hình, quality, phí, latency, tỷ lệ hoàn tất | [test_jev_public_benchmark.py](../../eval/test_jev_public_benchmark.py) `test_end_to_end_mock_mmlu_pro_run_and_report`, `test_missing_jev_cost_marks_g_core_insufficient_data` · [test_evaluation_pareto.py](../../tests/test_services/test_evaluation_pareto.py) |

### Guardrail, egress theo app và Global Policy (Spec 009)

| Tiêu chí | Test |
| --- | --- |
| Nhận diện câu cài lệnh tiếng Anh và tiếng Việt, không bắt nhầm câu thường | [test_prompt_safety.py](../../tests/test_services/test_prompt_safety.py) `test_detects_mentor_demo_payload_on_both_patterns` · [test_safety_rules.py](../../tests/test_services/test_safety_rules.py) |
| Global Policy cần app có quyền egress để chạy hồi quy | [test_feature_009.py](../../tests/test_services/test_feature_009.py) `test_manage_regression_global_policy_requires_eval_app_with_egress_and_sets_global_scope` |
