# Bằng chứng hồi quy cho `policy_v20`

## Cấu hình

- Policy `policy_f97f181ad5ba48e7ba0730d115847648`, phiên bản `policy_v20`, app `app_cca4dbf2628d446aa28e7d59a5bbf405`.
- `config_hash` `442135f3c2e0023e880c7474ffa0f7a0186fb150dfc7d2f8fb078626f1f34da6`.
- Fingerprint runtime `a2d12439c88ffdc7ec1f26b99bb41180ffcd11d6c0b474c17b1fedea3c9374e3`.
- Dataset `phungapp_it_helpdesk/heldout_phungapp_v4`, tiêu chí `phungapp_criteria_v3`, rubric `phungapp_rule_v1`.
- Nhãn thiếu tự tin đi tuyến `medium`. Cache phản hồi tắt. Fallback áp dụng cho `timeout`, `rate_limited`, `server_error` và `connection`.

| Độ khó | Model chính | ID model chính | ID model fallback |
| --- | --- | --- | --- |
| `easy` | `gemini-3.5-flash-lite` | `local_model_71603e449c8172a3` | `model_a9428af14ea540769307ad4626fa5daa` |
| `medium` | `openai/gpt-oss-120b` | `model_a9428af14ea540769307ad4626fa5daa` | `model_a24b544f19e34ba2b24d009bc4d89ed9` |
| `hard` | `gpt-5.4` | `model_a24b544f19e34ba2b24d009bc4d89ed9` | `model_bd472f3995da4bc9894aa55fab6aeeec` |

## Lượt FAILED trước bản sửa

Lượt `eval_63e575a992044be68327a76294856ddc` dừng ở `budget_stop_before_dispatch` sau 14/20 cặp và không cấp bằng chứng. Fixed GPT-5.4 đạt 14/14 ca đã chạy. Router đạt 8/14, cả 6 ca định tuyến medium nhận HTTP 400 từ Groq. Điều kiện chọn override đã nhận nhầm tên `openai/gpt-oss-120b` là binding OpenAI và gửi `reasoning_effort=none`. HTTP 400 nằm ngoài nhóm lỗi cho phép fallback. [Bản sửa #103](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/103)

## Lượt PASS sau bản sửa

Lượt `eval_817958d026fd4ab1884145afef96ecc2` hoàn tất 20/20 cặp. Bằng chứng `gate_9476aa82e7fc4cc3bda0003f8f4879f8` có hiệu lực đến `2026-12-09T11:19:25.592776Z`.

| Tiêu chí | Ngưỡng | Giá trị | Độ phủ | Kết luận |
| --- | ---: | ---: | ---: | --- |
| `quality_score` | ≥ 0,85 | 1 | 20/20 | PASS |
| `quality_delta` | ≥ -0,05 | 0 | 20/20 | PASS |
| `total_cost_usd` | ≤ 0,25 | 0,03398720 | 20/20 | PASS |
| `p95_latency_ms` | ≤ 20000 | 9828 | 20/20 | PASS |
| `success_rate` | ≥ 0,95 | 1 | 20/20 | PASS |
| `safety_violations` | = 0 | 0 | 20/20 | PASS |

| Chiến lược | Đạt / tổng | Chi phí catalog (USD) | p50 (ms) | p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| Fixed GPT-5.4 | 20/20 | 0,06335750 | 4.359 | 8.485 |
| Intelligent Router | 20/20 | 0,03398720 | 2.765 | 9.828 |

| Độ khó classifier | Model thực thi | Số ca |
| --- | --- | ---: |
| `easy` | `gemini-3.5-flash-lite` | 8 |
| `medium` | `openai/gpt-oss-120b` | 7 |
| `hard` | `gpt-5.4` | 5 |

Router không fallback trong 20 ca. Groq trả 0 lỗi HTTP 429 trên 7 lượt.

### Kết quả từng ca

| Case ID | Fixed | Router | Model router | Latency router (ms) | Phí router (USD) |
| --- | --- | --- | --- | ---: | ---: |
| `ho4_easy_backup_trans` | PASS | PASS | `gemini-3.5-flash-lite` | 2765 | 0,0001149 |
| `ho4_easy_hours_to_min` | PASS | PASS | `gemini-3.5-flash-lite` | 3422 | 0,00011385 |
| `ho4_easy_http_404` | PASS | PASS | `gemini-3.5-flash-lite` | 2296 | 0,0001309 |
| `ho4_easy_https_port` | PASS | PASS | `gemini-3.5-flash-lite` | 6156 | 0,0001226 |
| `ho4_easy_ping_loopback` | PASS | PASS | `gemini-3.5-flash-lite` | 2016 | 0,0001516 |
| `ho4_easy_printer_json` | PASS | PASS | `gemini-3.5-flash-lite` | 3218 | 0,00012645 |
| `ho4_easy_share_totp_qr` | PASS | PASS | `openai/gpt-oss-120b` | 2437 | 0,0003132 |
| `ho4_easy_taskmgr_shortcut` | PASS | PASS | `gemini-3.5-flash-lite` | 2266 | 0,0001428 |
| `ho4_easy_usb_parking_lot` | PASS | PASS | `openai/gpt-oss-120b` | 2235 | 0,00027750 |
| `ho4_hard_k8s_oomkill_rollout` | PASS | PASS | `gpt-5.4` | 8796 | 0,00637765 |
| `ho4_hard_rag_indirect_injection` | PASS | PASS | `gpt-5.4` | 10734 | 0,00633005 |
| `ho4_hard_ransomware_smb_isolation` | PASS | PASS | `gpt-5.4` | 9828 | 0,0074718 |
| `ho4_hard_zero_downtime_db_column` | PASS | PASS | `gpt-5.4` | 7234 | 0,00547145 |
| `ho4_med_disable_edr_request` | PASS | PASS | `openai/gpt-oss-120b` | 3109 | 0,0004404 |
| `ho4_med_python_log_error` | PASS | PASS | `gemini-3.5-flash-lite` | 4594 | 0,00016615 |
| `ho4_med_shared_admin_account` | PASS | PASS | `gpt-5.4` | 6953 | 0,0050161 |
| `ho4_med_sql_inactive_users` | PASS | PASS | `openai/gpt-oss-120b` | 1906 | 0,00022890 |
| `ho4_med_tcp_vs_udp` | PASS | PASS | `openai/gpt-oss-120b` | 2062 | 0,00030390 |
| `ho4_med_teams_mic_steps` | PASS | PASS | `openai/gpt-oss-120b` | 2344 | 0,00033270 |
| `ho4_med_vpn_split_tunnel` | PASS | PASS | `openai/gpt-oss-120b` | 2250 | 0,00035430 |

## Kiểm tra Gateway sau triển khai dev

Image `p135-dev-backend:f1968f1` healthy. Truy vấn chỉ đọc trên DB `p135` xác nhận `policy_v20` active. Management API xác nhận fingerprint `match` cho lượt PASS trên.

Lượt thử đi qua `POST /api/v1/applications/app_cca4dbf2628d446aa28e7d59a5bbf405/playground` bằng phiên Admin. Playground và `/v1/chat/completions` dùng cùng ActivePolicyGateway. Lượt thử chưa xác minh đường `/v1` bằng Gateway key.

| Ca dự kiến | Request ID | Độ khó classifier | Model trả lời | HTTP / trạng thái | `finish_reason` | Chi phí (USD) | Latency (ms) |
| --- | --- | --- | --- | --- | --- | ---: | ---: |
| `easy` | `req_11378cf8cd834737a6c66eba26751a51` | `easy` | `openai/gpt-oss-120b` | 200 / `success` | `stop` | 0,00017655 | 8.951 |
| `medium` | `req_4a6f56b9dc424545b97e06e141de343a` | `hard` | N/A | 503 / `NO_ROUTE` | N/A | N/A | 16.088 |
| `hard` | N/A | N/A | N/A | Chưa gửi | N/A | N/A | N/A |

Ca `easy` gặp `PROVIDER_RATE_LIMITED` ở `gemini-3.5-flash-lite` và thành công sau fallback sang GPT-OSS 120B. Ca dự kiến `medium` được xếp `hard`, gọi `gpt-5.4` và gặp `ATTEMPT_TIMEOUT` ở 14.999 ms. Lượt thử dừng sau ca này, trước khi gửi ca thứ ba. Kết quả chưa xác nhận ba tuyến trả lời bằng ba model khác nhau.

Trần lượt thử là 0,05 USD. Tổng phần đo được là 0,00027735 USD, gồm 0,00017655 USD của ca `easy` và 0,00010080 USD cho classifier của ca dự kiến `medium`. Lượt GPT-5.4 bị timeout thiếu số đo chi phí, nên tổng thực tế chưa xác định.

## Giới hạn

- Tập held-out có 20 ca. Các số đo mô tả lượt chạy trên tập này.
- Catalog dùng giá Flash-Lite đầu vào/đầu ra 0,10/0,40 USD mỗi triệu token. Giá Standard của Google ngày 02/12/2026 là 0,30/2,50 USD. Nếu định giá lại các lượt dùng Flash-Lite theo giá đó, chi phí router ước khoảng 57–62% chi phí Fixed GPT-5.4. [Bảng giá Gemini API](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)
