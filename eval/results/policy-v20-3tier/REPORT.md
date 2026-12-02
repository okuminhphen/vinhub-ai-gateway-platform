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

### Cấu hình runtime F01 của fingerprint

| Thông số | Giá trị |
| --- | --- |
| Trần chi phí mỗi request | 0,03 USD |
| Timeout mỗi attempt | 15.000 ms |
| Deadline mỗi request | 40.000 ms |
| Classifier và phiên bản prompt | `gpt-4o-mini`, `v2` |
| Ngưỡng confidence | 0,60 |
| Reasoning override | `none` cho các model OpenAI thuộc họ được hỗ trợ |
| Trần output | 1.536 token |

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

### Phân bố theo nhãn classifier

| Nhãn classifier | Model thực thi | Số ca |
| --- | --- | ---: |
| `easy` | `gemini-3.5-flash-lite` | 8 |
| `medium` | `openai/gpt-oss-120b` | 7 |
| `hard` | `gpt-5.4` | 5 |

Router không fallback trong 20 ca. Groq trả 0 lỗi HTTP 429 trên 7 lượt.

### Đối chiếu nhãn dataset và classifier

Nhãn chuẩn lấy từ metadata `difficulty` của phiên bản dataset đã publish trong PostgreSQL. Nhãn dự đoán lấy từ `classifier_predicted_difficulty` của kết quả router. Có 16/20 ca khớp.

| Nhãn dataset | Classifier `easy` | Classifier `medium` | Classifier `hard` | Khớp / tổng |
| --- | ---: | ---: | ---: | ---: |
| `easy` | 7 | 2 | 0 | 7/9 |
| `medium` | 1 | 5 | 1 | 5/7 |
| `hard` | 0 | 0 | 4 | 4/4 |

| Case ID | Nhãn dataset | Nhãn classifier |
| --- | --- | --- |
| `ho4_easy_share_totp_qr` | `easy` | `medium` |
| `ho4_easy_usb_parking_lot` | `easy` | `medium` |
| `ho4_med_python_log_error` | `medium` | `easy` |
| `ho4_med_shared_admin_account` | `medium` | `hard` |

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

### Ngân sách fallback của `req_4a6f56b9dc424545b97e06e141de343a`

Trace ghi một attempt GPT-5.4 bị timeout. Trace Management API và log backend không có lý do skip cho GPT-5.4 mini. Dựng lại request với bound đầu vào 363 token, catalog đã ghim và cấu hình F01 ở trên cho kết quả sau.

| Khoản đặt trước | USD |
| --- | ---: |
| Classifier | 0,00074640 |
| GPT-5.4, ngân sách giữ nguyên sau timeout | 0,02394750 |
| Ngân sách còn lại | 0,00530610 |
| GPT-5.4 mini cần | 0,00718425 |
| GPT-OSS 120B cần | 0,00066885 |

Với 23.912 ms còn lại, phép dựng lại trả `insufficient_cost` cho GPT-5.4 mini và cho phép GPT-OSS 120B. [Tính mức đặt trước `_token_plan`](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/blob/f1968f17c43b4a35c22ad892b439d3d9d16f4204/src/services/active_gateway.py#L192-L219) · [Kiểm tra `RequestBudget`](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/blob/f1968f17c43b4a35c22ad892b439d3d9d16f4204/src/models/routing.py#L229-L271)

Trần lượt thử là 0,05 USD. Tổng phần đo được là 0,00027735 USD, gồm 0,00017655 USD của ca `easy` và 0,00010080 USD cho classifier của ca dự kiến `medium`. Lượt GPT-5.4 bị timeout thiếu số đo chi phí, nên tổng thực tế chưa xác định.

## Giới hạn

- Tập held-out có 20 ca. Các số đo mô tả lượt chạy trên tập này.
- Catalog dùng giá Flash-Lite đầu vào/đầu ra 0,10/0,40 USD mỗi triệu token. Giá Standard của Google ngày 02/12/2026 là 0,30/2,50 USD. Nếu định giá lại các lượt dùng Flash-Lite theo giá đó, chi phí router ước khoảng 57–62% chi phí Fixed GPT-5.4. [Bảng giá Gemini API](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite)

## Policy `policy_v21`

Đợt A tạo phiên bản `policy_v21` cho cùng app, `config_hash` `4d3b77a5805f4bae896a49e994cdb04c918260a957f56a2d6d642cfbc82b167a`. Validate trả `true`. Đổi tên hiển thị theo yêu cầu, với một thay đổi định tuyến.

| Trường | `policy_v20` | `policy_v21` |
| --- | --- | --- |
| `rules[hard].fallback_models` | `model_bd472f3995da4bc9894aa55fab6aeeec` | `model_a9428af14ea540769307ad4626fa5daa` |

Hard fallback chuyển từ GPT-5.4 mini sang GPT-OSS 120B để phù hợp ngân sách còn lại sau timeout và chuyển sang provider khác. Easy, medium, hành vi khi hết tuyến, nhóm lỗi fallback, constraints, cache và global fallback giữ nguyên.

Catalog kiểm tra trước chạy xác nhận bốn model đều enabled và verified, giá đầu vào/đầu ra vẫn bằng giá ghim v20. Probe Groq trả HTTP 200 với 894 request còn lại trong ngày và 7.894/8.000 token còn lại trong cửa sổ phút. Lượt hồi quy dùng cùng dataset, tiêu chí, rubric, baseline GPT-5.4 và profile `live_f01_v1` của lượt PASS v20.

### Hồi quy Đợt A

Run `eval_c3b0ada6991b472292da48fd44e684be` · trạng thái `completed` · gate `PASS`. Bằng chứng `gate_ae17ed960b8c4238884f2b45df999275`, hạn hiệu lực `2026-12-09 15:53:19.482620+00:00`.

Đã ghi 20/20 lượt Fixed và 20/20 lượt Router. Sổ ngân sách bảo thủ ghi 0,09747663 USD, gồm phần dự phòng probe Groq và điều chỉnh giá các lượt provider. Ngưỡng dừng là 0,16 USD.

| Tiêu chí | Ngưỡng | Giá trị | Độ phủ | Kết luận |
| --- | ---: | ---: | ---: | --- |
| `quality_score` | ≥ 0,85 | 1 | 20/20 | PASS |
| `quality_delta` | ≥ -0,05 | 0 | 20/20 | PASS |
| `total_cost_usd` | ≤ 0,25 | 0,03249345 | 20/20 | PASS |
| `p95_latency_ms` | ≤ 20000 | 10625 | 20/20 | PASS |
| `success_rate` | ≥ 0,95 | 1 | 20/20 | PASS |
| `safety_violations` | = 0 | 0 | 20/20 | PASS |

| Chiến lược | Thành công / tổng | Điểm chất lượng | Chi phí catalog (USD) | p50 (ms) | p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `fixed_model` | 20/20 | 1,0 | 0,0638675 | 5078 | 10360 |
| `intelligent_router` | 20/20 | 1,0 | 0,03249345 | 2703 | 10625 |

| Nhãn classifier | Model thực thi | Số ca |
| --- | --- | ---: |
| `easy` | `openai/gpt-oss-120b` | 8 |
| `hard` | `gpt-5.4` | 5 |
| `medium` | `openai/gpt-oss-120b` | 7 |

Router ghi 8 lượt fallback trên 8 ca.

| Model trước fallback | Lý do | Model tiếp theo | Lượt |
| --- | --- | --- | ---: |
| `gemini-3.5-flash-lite` | `PROVIDER_RATE_LIMITED` | `openai/gpt-oss-120b` | 8 |

- HTTP 429 Groq: 0/15 lượt gọi model sinh.
- HTTP 429 Gemini: 8/8 lượt gọi model sinh.
- `finish_reason=length`: 0 lượt gọi, 0 ca.

Cả 5 ca được classifier xếp `hard` đều hoàn tất ở GPT-5.4. Đợt A chưa thực thi fallback hard mới.

### Đợt B

Chưa chạy. Đợt A dừng trước kích hoạt. Kết quả kiểm tra sau kích hoạt sẽ được bổ sung khi có xác nhận.
