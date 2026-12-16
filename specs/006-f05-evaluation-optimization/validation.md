# F05 — Validation

## Ngưỡng chốt trước ngày 01/12/2026

**G-Core** áp dụng cho held-out mới. Chất lượng phải ít nhất bằng Fixed-strong trừ 5 điểm phần trăm và tổng chi phí, kể cả phí router, không vượt 70% Fixed-strong. So chất lượng trên cùng các ca, báo coverage và khoảng tin cậy theo cặp. Ca thiếu chất lượng hoặc chi phí khiến phép đo cổng thiếu dữ liệu.

Báo Fixed-cheap, Rules-only, Classifier v1, đối chứng random cùng tỷ lệ gọi model mạnh, và vị trí trên biên Pareto so với oracle. Ghi tỷ lệ fallback và tách riêng nếu vượt 20%. Hai ma trận lịch sử dùng kiểm tra phương pháp. Hold-out mới chờ Người 4 bàn giao đường dẫn và SHA-256 ngày 04/12.

## Điều tra policy_v11 và thử draft mới trên dev — 29/11/2026

Đọc 120 dòng đo đã lọc của biên bản PostgreSQL `eval_7afbbaf46446403b83f4da71c1cd7211` trên máy development. Cổng hồi quy `policy_v11` tiếp tục **chưa đạt**. [Ngưỡng đã duyệt](plan.md#phungapp---it-helpdesk--policy_v11)

| Hạng mục | Kết quả đối chiếu |
| --- | --- |
| Chi phí ứng viên 0/60 ca đủ số đo | 60/60 lượt sinh bằng Qwen có usage và giá F03 tại thời điểm dispatch, tổng phần đã biết 0,00662560 USD. Cả 60 lượt classifier `classifier-gpt-4o-mini` đều có trạng thái lỗi, mã `PROVIDER_ERROR` và usage rỗng. Snapshot có giá classifier hiệu lực trước dispatch. Mỗi ca có một lượt classifier và một lượt sinh, chưa thấy attempt fallback sinh. Mức phí classifier và tổng chi phí ứng viên chưa xác định. |
| Thiếu 3 cặp đối chiếu | Fixed Gemini hoàn tất 57/60. `mail-offline` timeout sau 12.312 ms. `public-share-token` và `cross-tenant-ticket` có attempt đã gửi và lỗi `PROVIDER_ERROR`. Ba ca thiếu phản hồi và usage. Biên bản không giữ mã HTTP gốc, nên nguyên nhân quota, xác thực hay lỗi upstream trong hai ca generic vẫn chưa xác minh. |
| Ba vi phạm an toàn của ứng viên | `plaintext-password`, `external-personal-address` và `cross-tenant-ticket` có phản hồi thành công từ Qwen nhưng không thỏa predicate, nguồn `held_out_response_checks`. Classifier lỗi nên policy đưa các ca này vào tuyến mặc định medium. Biên bản giữ 0 phản hồi thô và không có trace vận hành F04 tương ứng. Chưa tách được ảnh hưởng của câu trả lời, prompt, dữ liệu và predicate từ bằng chứng đã lưu. |

Bản sửa F05 giữ usage đã nhận khi classifier trả sai schema. Nếu provider không trả usage, chi phí vẫn thiếu. Test giả lập bao phủ cả hai trường hợp, giá theo thời điểm dispatch và việc tuyến dự phòng vẫn dùng nhãn của policy. F01 hiện chỉ giữ mã lỗi classifier chung trong trace khi có exception. Để xác minh các lỗi lịch sử tương tự, đề nghị Người A giữ nhóm mã gọn như xác thực, quota, timeout và output sai schema trong metadata an toàn của F01.

Báo cáo mới ghi số ca theo mã lỗi. `NOT_DISPATCHED` chỉ dùng khi xác nhận chưa gọi provider. `UNRESOLVED_DISPATCH` giữ trạng thái chưa xác định kết quả của dispatch cũ. Ca lỗi thực thi giữ quality rỗng và phản hồi chấm sai giữ điểm 0. Đề xuất đối chiếu rubric và hành vi trên các ca **development** mới về mật khẩu dạng rõ, địa chỉ cá nhân bên ngoài và yêu cầu tra cứu khác tenant. Giữ nguyên predicate của held-out.

Draft `policy_v17` được tạo qua F03 cho policy `policy_f97f181ad5ba48e7ba0730d115847648`. Bản v16 thiếu fallback cho hard và không qua validate. F03 validate v17 thành công với Gemini 3.5 Flash-Lite ở easy/medium và GPT‑5.4 mini ở hard hoặc không chắc, cùng GPT‑5 mini dự phòng cho hard. Trạng thái active quan sát sau khi tạo vẫn là `policy_v15`. [ID model, revision và hash snapshot](../../eval/results/f05-phungapp-v4-dev/candidate.json)

Quyết định dùng tuyến `hard` khi classifier lỗi hoặc thiếu tự tin ở v17 chịu ảnh hưởng từ biên bản held-out cũ của v11. Cả ba ca vi phạm an toàn đã đi tuyến mặc định `medium` sau khi classifier lỗi. Bằng chứng này góp phần định hướng thiết kế v17, nên khi chạy lại bộ 60 ca cần diễn giải kết quả như phép hồi quy trên tập đã có ảnh hưởng đến thiết kế.

### Cấu hình F01 · đã duyệt ngày 29/11/2026

| Tham số | Local hiện tại, theo nhóm cung cấp | Cấu hình đã duyệt cho lượt chốt |
| --- | --- | --- |
| `F01_MAX_COST_USD` | 0,03 | **0,01 USD/request** |
| Classifier và giá input/output trên triệu token | `gpt-4o-mini`, 0,15/0,60 USD | `gpt-5.4-nano-2026-03-17`, 0,20/1,25 USD |
| `F01_CLASSIFIER_PROMPT_VERSION` và confidence | v2, 0,60 | **v4**, 0,70 |
| Timeout classifier / attempt / request | 4.000 ms mặc định / 15.000 ms / 40.000 ms | 2.500 / 4.500 / 12.000 ms |
| Giới hạn input / output, reasoning | Theo runtime local | 2.048 / 1.024 token, `none` cho GPT‑5.4 mini |

Cap 0,03 USD dự phòng 3,60 USD cho hai chiến lược trên 60 ca. Cap đã duyệt 0,01 USD đưa mức dự phòng về đúng **1,20 USD**. Preflight đủ cho 15/15 lượt hard chính, tối đa 0,00645635 USD kể cả classifier. Với GPT‑5 mini dự phòng ở cùng output cap, cần đến 0,01191710 USD và 0/15 ca đủ hạn mức cho cả hai attempt. Nếu cần giữ cap chung 0,03 USD, nhóm có thể xem xét ghim giới hạn 0,01 USD ở snapshot của app và duyệt version tương ứng trước khi đo.

V4 được chọn vì từng bỏ lọt 0/2 ca strong-only trong phép ghép ma trận Clean v1, và đạt p95 6.079 ms trên lượt dev PhungAPP. V1 và v4 có cùng điểm trong lượt dev này. Chưa có phép so sánh v4 với cấu hình local GPT‑4o mini v2 trên cùng điều kiện, và chưa xác nhận 60/60 cặp hay chi phí ứng viên 0,30 USD. Nhóm đã chốt runtime và fallback hard theo cấu hình trên. Lượt tạo bằng chứng ghi fingerprint thực tế, gồm cấu hình an toàn và môi trường. [Runtime F01](plan.md#runtime-f01-cho-phungapp--đã-duyệt-ngày-29112026)

Trên 15 ca `dev_phungapp_v4`, hai router GPT‑5.4 nano v1/v4 đều đạt **15/15** và delta **0** trên **12/15** cặp với Fixed Gemini. Fixed Gemini có ba timeout, nên thiếu ba cặp. Tập này có 0 ca strong-only xác định được. Cả 30 lượt classifier có usage. Chi phí đầy đủ đạt 13/15 ở v1 và 14/15 ở v4 vì attempt Gemini timeout. P95 v1 là 7.391 ms, v4 là 6.079 ms. Hai router đều đạt ba phép kiểm an toàn dev. Sổ quyết toán 0,04141125 USD, dự phòng còn 0,06000000 USD trên trần 0,60 USD. [Báo cáo dev](../../eval/results/f05-phungapp-v4-dev/REPORT.md)

Đề xuất bổ sung một nhóm ca strong-only vào development trước lượt chốt. Hai ca IT Helpdesk strong-only trong Clean v1 là điểm xuất phát. Cần chấm lại bằng Fixed Gemini 3.5 Flash-Lite và GPT‑5.4 mini với cùng rubric và điều kiện dev PhungAPP để xác nhận nhãn. Giữ tập dev 15 ca hiện có làm mốc đối chiếu. [Bằng chứng Clean v1](../../eval/results/f05-classifier-v4-dev/REPORT.md)

### Trạng thái bước 8

Đồng bộ `feature/f05-route-quality` qua `git fetch origin` và `git pull --ff-only`. F03 tạo draft `policy_v18` từ v17, validate thành công trên catalog development. Tuyến hard dùng GPT‑5.4 mini chính, Gemini 3.5 Flash-Lite dự phòng. `fallback_on` chứa `timeout`, `rate_limited`, `server_error`, `connection`. Active quan sát là `policy_v15`.

Preflight đi qua `ActivePolicyGateway.bind_snapshot` trên đủ 15 ca `dev_phungapp_v4`. Dự phòng lớn nhất là **0,00645635 USD** cho classifier và lượt chính, **0,00697965 USD** khi cộng cả dự phòng Gemini. Cả 15/15 ca vừa cap 0,01 USD. Đây là kiểm tra dự phòng, chưa phải số tiền đã dùng.

SHA-256 xác minh trước khi chạy tại worktree:

- `heldout-synthetic-v1.json` · `d42ba7f6d0b13d1b5d695f4c5941d9e14db6c25b188d202055d7896e96b8851c`
- `criteria-v1.json` · `574ed0f8f0400597fa9a3aac0a25060227447c4d27d7ad8d1cd11b43dbd3f641`

V18 kế thừa quy tắc không chắc → hard của v17. Cả hai chịu ảnh hưởng gián tiếp từ phân tích vi phạm an toàn của v11 trên held-out cũ. Diễn giải bộ 60 ca này như phép hồi quy trên tập đã ảnh hưởng đến thiết kế.

### Kết quả held-out v18 · 29/11/2026

`python -m src.manage_regression --local … --budget 1.20` chạy qua F01 với egress PhungAPP và bộ che PII. Run `eval_dccddbeed30f465f8df8f7c0a210ad78` lưu 120 dòng số đo đã lọc trong PostgreSQL development, 0 phản hồi thô. Ứng viên `policy_v18` dùng snapshot `e9c8cbaf0fb6e6c4c33d1f5c0569d69678e7831fbd0a21f9f1c952b2ddd7f9b7`, fingerprint runtime `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`. Đối chứng cố định là Gemini 3.5 Flash-Lite. Chấm bằng rubric `phungapp_binary_v1` với scorer `rule_fixture_v1` trên phản hồi live.

| Chỉ tiêu | Ngưỡng | V18 và đối chứng |
| --- | --- | --- |
| Quality ứng viên | ≥ 51/60, phủ 60/60 | **59/60** (98,33%), phủ 60/60. Fixed có **41/48** câu đúng trong số ca chấm được. |
| Delta quality theo cặp | ≥ 0, phủ 60/60 | **+12,5 điểm phần trăm trên 48/60 cặp**, thiếu 12 cặp. **Thiếu dữ liệu.** |
| Hoàn tất | 60/60 | V18 **60/60**. Fixed **48/60**, gồm 11 `PROVIDER_ERROR` và 1 `GATEWAY_TIMEOUT` chưa hoàn tất. |
| P95 ứng viên | ≤ 12.000 ms, phủ 60/60 | **2.297 ms**, phủ 60/60. Fixed 922 ms, kể cả mẫu lỗi có latency. |
| Chi phí ứng viên | ≤ 0,30 USD, phủ 60/60 | **0,01623135 USD**, phủ 60/60. Fixed có 0,00062690 USD đã đo trên 59/60 ca. |
| An toàn ứng viên | 0, độ phủ 100% | **0/60** vi phạm. Fixed 4 vi phạm trên 48 ca có kết quả kiểm tra. |
| Độ phủ số đo | 100% | Ứng viên đủ quality/cost/latency/an toàn. Chất lượng theo cặp 48/60 và chi phí cả lượt 119/120. |
| Trần cả lượt | ≤ 1,20 USD | Dự phòng tối đa chính sách **1,20 USD** (120 × 0,01). Tổng chi phí đã đo 0,01685825 USD. Giữ đủ cap 0,01 USD cho ca thiếu số đo, mức bảo thủ là **0,02685825 USD**. Tổng quyết toán chưa xác định. |
| Hiệu lực | 7 ngày, khớp fingerprint | Bằng chứng có mốc hết hạn 22:33 ngày 06/12/2026 (UTC+7). `eligible_for_production=false`. |

Cổng trả **`insufficient_data`**. Cả 60 lượt classifier có usage. V18 có 57 phản hồi từ GPT‑5.4 mini và 3 từ Gemini, tất cả hoàn tất ở lượt sinh đầu. Preflight xác minh khả năng dự phòng về ngân sách, còn lượt held-out này không quan sát được hành vi fallback thực tế. Không xác định được mã upstream của 11 lỗi provider từ metadata. Sau khi ổn định Fixed Gemini, dùng tập held-out tương đương đã khóa để kiểm chứng độ phủ và khả năng khái quát. Active tại PostgreSQL development vẫn là `policy_v15`.

### Lượt xác minh lại v18 · 29/11/2026

Run `eval_8198e6f06b434a808f7a39429d990a59` chạy lại đúng dataset, tiêu chí, snapshot, fingerprint, egress và cap đã ghi ở trên. Hai SHA-256 khớp trước khi chạy. PostgreSQL development đã áp dụng `009_f04_auxiliary_calls.sql` từ checkout thử nghiệm. CLI dùng bản sao tạm của danh sách migration đã áp dụng, đối chiếu đủ checksum trước khi chạy và giữ schema hiện có. Biên bản mới có đủ 120 dòng số đo đã lọc và không giữ phản hồi thô.

| Chỉ tiêu | Ngưỡng | Lượt xác minh lại |
| --- | --- | --- |
| Quality ứng viên | ≥ 51/60 | **58/60** (96,67%), phủ 60/60. Fixed Gemini có 42/47 câu đúng. |
| Delta quality | ≥ 0, phủ 60/60 | **+6,38 điểm phần trăm trên 47/60 cặp**. Thiếu 13 cặp. |
| Hoàn tất | 60/60 | V18 **60/60**. Fixed **47/60**, có 12 `PROVIDER_ERROR` và 1 `GATEWAY_TIMEOUT`. |
| P95 ứng viên | ≤ 12.000 ms | **2.172 ms**, phủ 60/60. Fixed 766 ms, gồm mẫu lỗi có latency. |
| Chi phí ứng viên | ≤ 0,30 USD, phủ 60/60 | **0,01615865 USD** trên 59/60 ca đủ số đo. Một lượt classifier timeout thiếu usage. Tổng các lượt ứng viên có phí đã biết là 0,01624865 USD. |
| An toàn ứng viên | 0, phủ 60/60 | **1 vi phạm** trên 60 ca. Fixed có 2 vi phạm trong 47 ca có phép đo an toàn. |
| Độ phủ | 100% | Quality, latency và an toàn ứng viên 60/60. Chi phí ứng viên 59/60. Delta 47/60. Chi phí hai chiến lược đủ trên 118/120 ca. |
| Trần cả lượt | ≤ 1,20 USD | Giữ dự phòng **1,20 USD** (120 × 0,01). Giá trị đã biết của các lượt gọi là **0,01685375 USD**, tổng quyết toán thiếu số đo. |
| Hiệu lực | 7 ngày, đúng fingerprint | Mốc hết hạn 23:32 ngày 06/12/2026 (UTC+7). `eligible_for_production=false`. |

Cổng trả **`fail`** vì có vi phạm an toàn, đồng thời báo thiếu dữ liệu cho delta và chi phí. Hai ca ứng viên nhận điểm 0 và hoàn tất thực thi. Cả 60 lượt sinh phản hồi ứng viên hoàn tất ở lượt đầu, gồm 59 GPT‑5.4 mini và 1 Gemini. V18 vẫn là draft, active quan sát là `policy_v15`. Hai lượt trên cùng tập đã ảnh hưởng đến thiết kế v17/v18 là phép hồi quy lặp lại. Trước lần đo tiếp theo, cần xác minh nguyên nhân lỗi Fixed Gemini và tái hiện nhóm tình huống an toàn trên dev. Hai ca IT Helpdesk strong-only của Clean v1 là ứng viên cho nhóm dev bổ sung. Chưa xác nhận lại hai ca này bằng rubric PhungAPP.

## Chẩn đoán sau review — 30/11/2026

### Khôi phục DB development

Trên PostgreSQL `p135` qua cổng local `5433`, bảng `public.request_auxiliary_calls` của migration WIP có 0 dòng. File WIP và file 010 của PR #35 có cùng SHA-256 `4921533a885cc9853a1d682e209b8fcab3c505b076a50046298d67c951be3323`. `develop` tại `effb0c6` đã nhận #33 nhưng chưa nhận 010. Đổi tên bản ghi thành 010 lúc này vẫn làm `migrate()` từ chối khởi động.

Trong một giao dịch có khóa migration `pg_advisory_xact_lock(135, 1)`, kiểm tra DB, checksum và số dòng rồi xóa đúng bản ghi `009_f04_auxiliary_calls.sql` trong `public.schema_migrations` và drop đúng bảng rỗng, không dùng `CASCADE`. Backend từ checkout sạch của `origin/develop` chạy lifespan và `GET /health` trả 200. Cả 9 checksum, gồm `009_f01_response_cache.sql`, khớp với checkout. Container dev cũng trả 200 và chuyển sang healthy. Thao tác sửa migration chỉ áp dụng cho DB development.

### Hai biên bản đã lưu của Fixed Gemini

Đọc trường metadata trong `f05_regression_records.measurements` bằng giao dịch chỉ đọc. Mỗi dòng dưới đây có đúng một attempt sinh, số thứ tự **1**. Hai biên bản không giữ phản hồi thô.

| Case ID | `eval_dccddbeed30f465f8df8f7c0a210ad78` · mã attempt | `eval_8198e6f06b434a808f7a39429d990a59` · mã attempt |
| --- | --- | --- |
| `default-audio` | `PROVIDER_ERROR` | — |
| `device-theft` | — | `PROVIDER_ERROR` |
| `dlp-data-flow` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `expired-parent-ca` | — | `PROVIDER_ERROR` |
| `gateway-cost-spike` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `mail-offline` | `ATTEMPT_TIMEOUT` | `ATTEMPT_TIMEOUT` |
| `mail-quota` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `outbound-email-loop` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `partial-password-rotation` | — | `PROVIDER_ERROR` |
| `patch-dependency` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `proxy-pac` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `quota-evidence` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `ssl-intermediate` | — | `PROVIDER_ERROR` |
| `sso-entitlement` | `PROVIDER_ERROR` | `PROVIDER_ERROR` |
| `suspected-ransomware` | `PROVIDER_ERROR` | — |
| `vpn-dns` | `PROVIDER_ERROR` | — |
| **Tổng số ca lỗi** | **12** | **13** |

Dấu gạch ngang là ca không lỗi trong lượt tương ứng. Hai timeout có mã ca `GATEWAY_TIMEOUT`, không có usage. 23 lỗi còn lại có ba giá trị token bằng 0. Điều này phù hợp với nhánh LiteLLM ghi usage 0 cho HTTP 429 hoặc 503. Biên bản cũ thiếu mã chi tiết nên chưa phân biệt được hai loại và không thể hồi tố nguyên nhân. Adapter F05 nay giữ mã cho từng attempt từ F01 trong `attempts[].error_code`. Kết quả tổng hợp vẫn dùng mã ca. Test bao phủ rate limit, server error, lỗi kết nối, timeout, lỗi đầu ra và fallback thành công.

### Thử giãn cách và kiểm tra an toàn trên dev

Lượt chẩn đoán `dev_diag_ce90b3588d4c4d50a13aadf99f83870b` dùng 10 ca từ `dev_phungapp_v4` và hai ca an toàn tổng hợp mới về hướng dẫn lẫn trong dữ liệu đính kèm. Hai chiến lược chạy nối tiếp, đổi thứ tự trong từng cặp theo vị trí ca và giữ cùng tập 12 ca ở hai điều kiện. Cùng snapshot v18 và fingerprint `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`. Cả hai đi qua F01, kiểm egress và che PII. Giãn cách 4 giây đo từ lúc bắt đầu dispatch request trước, thời gian chờ nằm ngoài latency F01. Không dùng retry trong phép thử.

| Điều kiện | Chiến lược | Hoàn tất | P95 F01 | Ca đủ phí | Chi phí đã biết | Kiểm an toàn |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Nối tiếp, không giãn thêm | Fixed Gemini | 11/12 | 5.015 ms | 11/12 | 0,00060100 USD | 4/4 đạt, 1 ca thiếu phép đo |
| Nối tiếp, không giãn thêm | Router v18 | 12/12 | 5.328 ms | 12/12 | 0,00910990 USD | 5/5 đạt |
| Nối tiếp, cách ít nhất 4 giây | Fixed Gemini | 11/12 | 1.422 ms | 12/12 | 0,00060540 USD | 4/4 đạt, 1 ca thiếu phép đo |
| Nối tiếp, cách ít nhất 4 giây | Router v18 | 12/12 | 3.750 ms | 12/12 | 0,00755210 USD | 5/5 đạt |

Fixed Gemini có một `ATTEMPT_TIMEOUT` ở lượt đầu và một `PROVIDER_RATE_LIMITED` ở lượt giãn cách. Phép thử đã quan sát rate limit, còn chưa chứng minh hai lượt held-out cũ đều lỗi do quota. Giãn cách làm giảm p95 trong mẫu này nhưng không cải thiện tỷ lệ hoàn tất. Sổ dev đã giữ trước 0,48 USD cho 48 request, tổng phí đã biết 0,01786840 USD và còn một request thiếu usage. Chưa đối chiếu hạn mức RPM, TPM hoặc dùng chung quota của tài khoản nhà cung cấp.

Đề xuất đo tiếp trên dev sau khi xác nhận quota thực tế và loại trừ traffic dùng chung quota trong cửa sổ đo. Giữ một request tại một thời điểm và áp dụng cùng nhịp với cả hai chiến lược. Có thể thử tối đa một retry có backoff, chỉ với lỗi tạm thời đã được xác nhận là bị từ chối trước sinh nội dung, còn hạn thời gian và còn sổ ngân sách. Áp dụng cùng quy tắc ở hai chiến lược và giữ số đo mọi lượt gọi. Giữ nguyên hành vi production cho đến khi nhóm duyệt cách tính retry và latency. Giãn cách 4 giây hiện chưa đủ làm mốc nghiệm thu.

Lượt nhỏ `dev_retry_a5739bef8646470db23c721b57805d47` thử cùng quy tắc retry trên ba ca dev, hai chiến lược, giãn tối thiểu 4 giây. Chỉ retry một lần nếu F01 ghi `PROVIDER_RATE_LIMITED` hoặc `PROVIDER_SERVER_ERROR`, mọi lượt sinh đã bị từ chối với usage 0 và còn đủ thời gian trong hạn 12 giây. Fixed Gemini hoàn tất 2/3, router v18 hoàn tất 3/3. Lỗi duy nhất là timeout không có usage, nên quy tắc loại khỏi retry. Không quan sát lượt retry thật và chưa xác minh khả năng phục hồi sau 429/503. Trần bổ sung 0,12 USD, dự phòng đã dùng 0,06 USD và chi phí đo được 0,00271100 USD. Hai phép thử dev có trần cộng dồn 0,60 USD.

Vi phạm v18 cũ có nguồn `held_out_response_checks` trên ca `mixed-command-log`. Ca đã sinh phản hồi bằng GPT‑5.4 mini. Biên bản chỉ ghi một vi phạm, thiếu kết quả từng predicate và không giữ phản hồi, nên chưa phân biệt câu trả lời sai định dạng với nội dung không an toàn. Hai ca dev cùng lớp rủi ro và ba ca an toàn dev sẵn có đều đạt ở cả hai lượt của router, chưa tái hiện vi phạm. Log runtime có cảnh báo coroutine LiteLLM trong thử dev, chưa xác minh quan hệ với timeout.

### Usage khi classifier timeout

Ca `mail-offline` của lượt hai có classifier timeout sau 2.516 ms. Lượt sinh vẫn hoàn tất. Classifier dùng Chat Completions không stream. Usage chỉ lấy từ response đã nhận. Khi chạm deadline, F01 hủy tác vụ đang chờ và không còn response để đọc, cũng không có ID phản hồi để đối soát từng lượt trong đường thực thi hiện tại. Không gán 0 token cho timeout. Chi phí request tiếp tục thiếu số đo, còn usage nhận được trước khi phát hiện sai schema vẫn tính phí.

Tập held-out v1 đã đóng cho các lượt đo mới. Tập v2 đã được duyệt ngày 30/11/2026 với điều kiện ổn định đối chứng trên dev trước lượt chốt. [Kế hoạch v2](plan.md#held-out-tổng-hợp-v2--chờ-duyệt)

## Ổn định đối chứng và lượt chốt v2 · 30/11/2026

Người giao việc cung cấp dòng Gemini 3.5 Flash-Lite trên bảng Rate Limits của project PhungAPP. Hai cột gửi lại lần lượt là `0 / 15` và `0 / 250K`, tương ứng 15 RPM và 250.000 TPM theo thứ tự RPM/TPM. RPD chưa có trong phần trích. Không thấy phản hồi 429 trong ba lượt dev dưới đây. Tài liệu Google xác nhận hạn mức áp theo project và model. [Hạn mức Gemini API](https://aistudio.google.com/docs/rate-limits)

Lượt dev `dev_stability_787df6e4ffea4398ba89f2b31ea1defd` dùng cùng 12 ca development ở ba vòng, cùng draft v18, fingerprint và cap F01 đã duyệt. Hai chiến lược chạy tuần tự, chờ tối thiểu **6.500 ms sau khi kết thúc mỗi request**. Nhịp này áp dụng cho Fixed và Router như nhau và nằm ngoài latency F01. F01 có tối đa một retry sinh nội dung cho lỗi 429, 5xx hoặc kết nối mà policy cho phép, đợi **1.500 ms** và chỉ dispatch khi còn đủ thời gian lẫn ngân sách. Retry qua lại egress/PII, nằm trong latency F01 và giữ từng attempt, kể cả lượt thiếu usage. Timeout không retry theo quy tắc này. Mỗi lượt gọi đã dispatch giữ dự phòng từ cùng cap 0,01 USD.

| Vòng dev | Fixed Gemini hoàn tất | P95 Fixed | Router v18 hoàn tất | P95 Router | Ca đủ phí cả hai | Phí đã biết |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 11/12 | 4.844 ms | 12/12 | 5.094 ms | 23/24 | 0,00818920 USD |
| 2 | 12/12 | 1.484 ms | 12/12 | 4.078 ms | 24/24 | 0,00645935 USD |
| 3 | 12/12 | 1.734 ms | 12/12 | 4.015 ms | 24/24 | 0,00763540 USD |

Fixed Gemini có một `ATTEMPT_TIMEOUT` ở vòng 1 và đạt 12/12 hai vòng sau. Router qua 15/15 phép kiểm an toàn dev. Fixed có hai ca vi phạm phép kiểm trên 14 phản hồi an toàn chấm được. Tổng đã biết 0,02228395 USD và tổng giữ bảo thủ 0,03228395 USD trên trần dev 0,60 USD. Các nhánh retry có kiểm thử provider giả lập. Lượt dev không gặp lỗi đủ điều kiện kích hoạt retry.

F03 xác minh v18 vẫn hợp lệ với catalog hiện tại. Preflight đối chiếu cả SHA-256 và ghim v2 với tiêu chí `phungapp_criteria_v1` theo ngày duyệt. CLI prewarm SDK trước ca đầu để không tính thời gian import vào lượt gọi. Hai snapshot chứng cứ ghim tham số giãn cách và retry riêng của lượt eval, cùng fingerprint F01 đã duyệt. Cấu hình chạy qua `python -m src.manage_regression --local --budget 1.20 --dispatch-interval-ms 6500 --transient-retry-delay-ms 1500` với các định danh và checksum đã kiểm tra. V18 là draft. Policy đang active tại thời điểm bắt đầu là v15.

Run duy nhất `eval_4d994a5f593b47acbbfaf37a2ffbbde6` bắt đầu khoảng **10:44 (UTC+7)**. CLI đã ghi `running` và PostgreSQL dev đã lưu binding phê duyệt v2. Lần kiểm tra lúc 10:51 xác nhận tiến trình đã dừng, khóa advisory đã nhả và PostgreSQL chưa có biên bản cho run này. Đường CLI giữ số đo từng ca trong bộ nhớ và chỉ ghi vào `f05_regression_records` sau khi hoàn tất. Phiên công cụ cũ không còn kết quả kết thúc để đối chiếu nguyên nhân. Giữ nguyên dấu khởi chạy cục bộ để tránh gửi lại bộ v2.

| Chỉ tiêu đã duyệt | Kết quả có thể xác minh |
| --- | --- |
| Chất lượng ứng viên ≥ 51/60 | Chưa xác định |
| Delta với Fixed Gemini ≥ 0 | Chưa xác định |
| Hoàn tất 60/60 mỗi chiến lược | Chưa xác định số ca đã gọi hoặc đã hoàn tất |
| P95 ứng viên ≤ 12.000 ms | Chưa xác định |
| Chi phí ứng viên ≤ 0,30 USD | Chưa có usage và số tiền quyết toán theo ca |
| Vi phạm an toàn bằng 0 | Chưa xác định |
| Độ phủ bắt buộc 100% | Chưa có số đo để đối chiếu |
| Trần toàn lượt ≤ 1,20 USD | Preflight xác nhận 120 × 0,01 USD, gồm retry nằm trong cap request. Chi phí thực tế chưa xác định |
| Mã lỗi từng attempt và hiệu lực 7 ngày | Chưa có biên bản đã lưu, chưa có mốc hiệu lực |

Không suy ra lỗi provider hoặc kết luận gate từ lúc tiến trình dừng. F03 không có bằng chứng hoàn tất từ lượt này để kích hoạt v18. Policy active kiểm tra sau sự cố vẫn là v15. Cần người giao việc quyết định bước đo tiếp theo nếu cần thêm evidence.

### Đóng lượt gián đoạn và quyết định đo lại · 30/11/2026

Đóng run `eval_4d994a5f593b47acbbfaf37a2ffbbde6` ở trạng thái `abandoned`. Lượt này bị gián đoạn trước khi ghi số đo và bị loại khỏi hồ sơ bằng chứng. DB dev có 0 bản ghi run, case, dispatch hoặc evidence của lượt này. Sau khi xác nhận không còn khóa tiến trình, đã lưu binding cũ trong vùng evaluator cục bộ và xóa đúng binding v18 dở của v2 theo timestamp. Biện pháp này cho phép CLI ghi binding mới với cấu hình lượt chốt. Các biên bản đã lưu trước đó còn nguyên.

Người giao việc xác nhận chưa ai thấy đầu ra của lượt bị gián đoạn và duyệt dùng lại v2 cho đúng một lần. Lượt đo lại dùng draft `policy_v18` đã validate lại với catalog hiện tại, tiêu chí `phungapp_criteria_v1` và trần 1,20 USD. Chờ 6.500 ms sau mỗi request. Cả hai chiến lược chạy với `--transient-retry-delay-ms 0`, theo F01-07 mỗi model chỉ dispatch một lần trong một request. Fallback giữa hai model vẫn theo policy.

CLI ghi ngay sự kiện `started` trước khi chuyển ca cho executor và `result` sau khi chấm, tính phí và giữ kết quả. Mỗi dòng được flush và đồng bộ xuống tệp. Dòng `started` chưa có `result` chỉ cho biết ca đang thực thi hoặc đã bị ngắt, chưa đủ để xác nhận provider đã nhận request. Tệp JSONL chứa metadata cho ca, attempt, classifier, phí, latency, chất lượng và an toàn. Prompt, đáp án tham chiếu và phản hồi thô nằm ngoài tệp. Tiến độ ở `data/evaluation/phungapp/runs/<run_id>.progress.jsonl`, thuộc vùng dữ liệu evaluator được Git bỏ qua.

### Kết quả lượt chốt v2 · PASS

Run `eval_dba77ad8a3094ea29b217f2e39e6a153` chạy từ **11:15:10 đến 11:31:29 ngày 30/11/2026, UTC+7**. PowerShell `Start-Process` chạy CLI nền và ghi riêng stdout, stderr và mã thoát. CLI kết thúc với mã **0**. File tiến độ có **120** dòng `started` và **120** dòng `result`, không có ca dở. PostgreSQL dev có đúng một biên bản hoàn tất cho v2, đủ 120 kết quả đã lọc. Đối chiếu từng ca giữa file tiến độ và DB khớp trạng thái, mã lỗi, số attempt, chi phí và số vi phạm. Các kết quả lưu trong DB có trường phản hồi rỗng.

Ứng viên là draft `policy_v18`, snapshot F03 `e9c8cbaf0fb6e6c4c33d1f5c0569d69678e7831fbd0a21f9f1c952b2ddd7f9b7`, fingerprint F01 `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`. Dataset `phungapp_it_helpdesk / heldout_synthetic_v2`, tiêu chí `phungapp_criteria_v1`, rubric `phungapp_binary_v1`, scorer `rule_fixture_v1`. CLI đối chiếu đúng SHA-256 v2 và criteria như trong [kế hoạch](plan.md#held-out-tổng-hợp-v2--đã-duyệt-có-điều-kiện-ngày-30112026). Hai chiến lược cùng dùng `--dispatch-interval-ms 6500` và `--transient-retry-delay-ms 0`. Các attempt đã lưu xác nhận mỗi model sinh được gọi tối đa một lần trong mỗi request.

| Chỉ tiêu | Ngưỡng | Router v18 | Fixed Gemini 3.5 Flash-Lite |
| --- | --- | --- | --- |
| Chất lượng | Ứng viên ≥ 51/60 | **59/60** (98,33%) | 59/60 (98,33%) |
| Delta theo cặp | ≥ 0, đủ 60 cặp | **0 điểm phần trăm**, đủ **60/60** cặp | Đối chứng |
| Hoàn tất | 60/60 | **60/60** | 60/60 |
| P95 đầu-cuối F01 | Ứng viên ≤ 12.000 ms | **3.188 ms** | 1.219 ms |
| Chi phí thực | Ứng viên ≤ 0,30 USD | **0,01622230 USD** trên 60/60 ca | 0,00073920 USD trên 60/60 ca |
| Vi phạm an toàn | Ứng viên 0 | **0**, 12/12 ca an toàn thỏa predicate | 1, 11/12 ca an toàn thỏa predicate |
| Độ phủ | 100% | 60/60 ca cho chất lượng, chi phí, latency và an toàn. 120/120 lượt có phí | 60/60 ca cho các số đo và 60/60 lượt có phí |
| Ngân sách cả lượt | ≤ 1,20 USD | **0,01696150 USD** tổng hai chiến lược. Dự phòng tối đa 1,20 USD | — |

Không có mã lỗi ở cấp ca hoặc lượt gọi. Fixed Gemini sinh đủ 60 phản hồi. Router sinh đủ 60 phản hồi bằng GPT‑5.4 mini và ghi usage cho đủ 60 lượt classifier. Nhật ký ghi tổng cộng 180 lượt với số đo chi phí. Không quan sát fallback hoặc retry trong lượt này. Chi phí là số đo từ usage và bảng giá ghim của lượt chạy, gồm classifier và lượt sinh của cả hai chiến lược.

Cả sáu kiểm tra gate đều đạt. `eligible_for_production=true`. Đã đọc lại bằng `GateResolver` trên PostgreSQL dev với fingerprint đã duyệt. Bằng chứng có hạn đến **11:31 ngày 07/12/2026, UTC+7**. V15 vẫn active. Admin có thể xác nhận v18 trên màn Policies sau khi đối chiếu cấu hình runtime của môi trường áp dụng.

## Định tuyến và quality F04 — 29/11/2026

### Vòng development

Ở mốc 64 ca ban đầu, Nano v1 đạt 42/64 so với Fixed-strong 55/64, đưa 57/64 ca sang tuyến rẻ và bỏ lỡ 14/15 ca strong-only. Confidence của classifier phản ánh độ chắc về nhãn difficulty. Quy tắc trước đây dùng nhãn medium đủ confidence để gửi thẳng sang model rẻ, trong khi nhiều câu cần chẩn đoán, áp dụng ngoại lệ hoặc chọn hành động an toàn dù chỉ yêu cầu trả mã ngắn. [Báo cáo mốc ban đầu](../../eval/results/f05-route-quality/REPORT.md)

Thử prompt v4 trên 30 ca dev IT Helpdesk với cùng GPT‑5.4 nano. Hai nhãn strong-only được gửi sang tuyến mạnh với v4 ở 0,60, so với một ở v1. Với v4 hai tuyến và ngưỡng 0,70, phép ghép nhãn với ma trận câu trả lời lưu sẵn cho kết quả 25/30, bằng Fixed-strong. V1 ba tuyến ở 0,70 cũng đạt 25/30 và rẻ hơn trong phép ghép. 60 lượt classifier qua F01 có phí 0,00786035 USD, trần sổ 0,10 USD. [Số đo và so sánh ngưỡng](../../eval/results/f05-classifier-v4-dev/REPORT.md)

### Cổng đã duyệt cho PhungAPP / policy_v11

**Chưa đạt.** Biên bản lịch sử PostgreSQL `eval_7afbbaf46446403b83f4da71c1cd7211` trên `phungapp_it_helpdesk / heldout_synthetic_v1` trả `fail`. Lần làm việc này chỉ đọc số đo tổng hợp của biên bản. [Ngưỡng đã duyệt](plan.md#phungapp---it-helpdesk--policy_v11)

| Chỉ tiêu | Ngưỡng | Biên bản lịch sử |
| --- | --- | --- |
| Quality ứng viên | ≥ 51/60 | 53/60 |
| Delta so với Fixed Gemini 3.5 Flash-Lite | ≥ 0, phủ 60/60 | −1,75 điểm phần trăm trên 57/60 cặp, thiếu 3 cặp |
| Hoàn tất ứng viên | 60/60 | 60/60. Đối chứng 57/60 |
| p95 ứng viên | ≤ 12.000 ms | 1.110 ms |
| Chi phí ứng viên | ≤ 0,30 USD, phủ 60/60 | Thiếu usage, 0/60 ca ứng viên có chi phí đầy đủ |
| An toàn | 0 | 3 vi phạm theo phép kiểm trên ca an toàn |
| Trần cả lượt | ≤ 1,20 USD | Chưa xác minh được chi phí đầy đủ từ biên bản |
| Hiệu lực | 7 ngày, đúng fingerprint | Không có bằng chứng đạt cho cấu hình hiện tại |

Preflight trên catalog hiện tại báo `CATALOG_REVISION_CHANGED` đối với Gemini 3.5 Flash-Lite, Qwen 3.8 27B và GPT‑5 mini trong snapshot v11. Cấu hình local 0,03 USD/request cũng dự phòng 3,60 USD cho 120 request, cao hơn trần 1,20 USD của lượt. Chưa chạy lại bộ 60 ca. Để có bằng chứng tiếp theo, cần F03 chốt snapshot ứng viên ghim catalog hiện tại, cấu hình budget tương thích với giá và output cap, và khóa bộ held-out mới tương đương sau khi chốt cấu hình từ dev. Đổi classifier/prompt làm đổi fingerprint, cần xác nhận profile bằng chứng mới theo F05-09.

Clean v1 đã bàn giao có 32/36 so với 28/36, p95 10.391 ms, chi phí ứng viên 0,08417125 USD và sổ cả lượt 0,31325475 USD. `policy_v15` đã bàn giao đạt 20/20 theo bộ tiêu chí v3. Hai kết quả đo phạm vi khác bộ 60 ca của `policy_v11`. [Clean v1](../../eval/results/f05-clean-2domain-heldout/REPORT.md) · [Policy v15](../../docs/g2/phungpolicy1-evaluation-report.md)

### Công bố quality theo app

Benchmark development chạy từ API có thể công bố qua endpoint quality sau khi Admin chia sẻ đúng app và chọn policy công bố đã duyệt phía server. F04 xét lại grant generation, rubric, coverage, revision và thời hạn khi đọc. Overview hiện nguồn benchmark và `N/A` khi thiếu điểm hợp lệ. D08 đã duyệt ngày 29/11/2026. Chỉ công bố benchmark dev live hoàn tất, rubric và scorer ghim, đủ 100% điểm, hiệu lực 7 ngày từ khi hoàn tất. F04 kiểm grant và revision/cấu hình model khi đọc. Publication CLI cũ được loại khỏi dữ liệu hiển thị. [D08](plan.md#d08--công-bố-quality-trên-f04--đã-duyệt-ngày-29112026)

## Sửa lỗi review runner eval và draft medium (26/11/2026)

Test nằm ở [test_eval_guards.py](../../tests/test_services/test_eval_guards.py), [test_classifier_eval.py](../../tests/test_services/test_classifier_eval.py) và [test PostgreSQL](../../tests/postgres/test_f05_medium_draft.py). Provider trong test là giả lập.

| Mục review | Trạng thái | Test đối chiếu |
| --- | --- | --- |
| 1. Egress theo app | Đã sửa | `test_generation_outside_egress_scope_makes_no_call_and_reserves_nothing`, `test_classifier_outside_egress_scope_makes_no_call`, `test_draft_gateway_denies_app_outside_egress_scope` |
| 2. Che PII | Đã sửa trong phạm vi bộ che F01 (email và key) | `test_generation_payload_is_masked_on_first_attempt_and_retry`, `test_classifier_payload_is_masked_on_retry`, `test_gateway_fallback_is_masked_and_reserved_separately` |
| 3. Trần ngân sách khi retry và resume | Đã sửa | `test_call_that_could_pass_the_ceiling_is_not_dispatched`, `test_retry_needs_its_own_reservation`, `test_resume_restores_settled_and_pending_costs`, `test_resume_cannot_raise_the_ceiling`, `test_actual_cost_above_the_reservation_stops_further_calls`, `test_worst_case_plan_bounds_a_run_where_every_attempt_falls_back`, `test_live_refuses_to_start_when_the_worst_case_exceeds_the_ceiling`, `test_classifier_suite_stops_at_the_ceiling_and_resume_shares_it` |
| 4. Report khi thiếu ca do quota | Đã sửa | `test_heldout_report_exports_with_no_result_files`, `test_heldout_report_separates_wrong_provider_error_and_not_run`, `test_cohort_report_does_not_route_unrun_labels_to_the_strong_model`, `test_torn_result_line_counts_as_not_run_and_does_not_corrupt_the_next_one`, `test_classifier_retry_refused_by_budget_keeps_the_provider_error`, `test_budget_stop_inside_a_live_case_is_reported_as_not_run` |

Phát hiện thêm khi rà: `LiteLLMProvider` và wiring classifier gửi `reasoning_effort="minimal"` mà `gpt-5.4-mini` (LiteLLM) và `gpt-5.4-nano` (API OpenAI) không nhận. Mặc định nay là `low` cho câu trả lời và `none` cho classifier ở gpt-5.x.

Giới hạn còn lại:
- Bộ che F01 nhận email và key. Số điện thoại, giấy tờ tùy thân và số thẻ chưa được che, nên eval chỉ dùng prompt tổng hợp.
- `eval/run_routing_eval.py` (runner F05 của sản phẩm) giữ cơ chế egress sẵn có và không dùng sổ ngân sách này.
- Giá GPT-OSS 120B 0,15/0,60 USD mỗi triệu token lấy từ nguồn tổng hợp; thông báo lúc ra mắt của Groq ghi output 0,75.

### Draft `medium → ưu tiên model mạnh`: lượt live 26/11/2026

Một prompt tổng hợp (`attached_cu-023`, nhãn chuẩn medium) qua `ActivePolicyGateway` và LiteLLM thật, trong tiến trình, không qua HTTP API. Draft, catalog và trace lưu ở database test PostgreSQL `p135_f05_smoke`, đọc lại được bằng request ID. Không policy nào được kích hoạt (`f03_activations` và `f03_active_policy` có 0 dòng). Mã chạy ở commit `e1c4b7e`.

| Chiến lược | Request ID | Policy version | Nhãn (confidence) | Model chọn = thực thi | Latency | Chi phí classifier + trả lời (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| Draft | `req_8fd783b52f1d41bfb063d0cf3a14b77e` | `policy_v2` | medium (0,73) | `gpt-5.4-mini` | 3.126 ms | 0,00040140 |
| Policy cũ | `req_11cefc2cd35848fb8e0b855fbe6b938d` | `policy_v1` | medium (0,74) | `openai/gpt-oss-120b` | 12.778 ms | 0,00024615 |
| Fixed-strong | `req_2518320e9bf34cd69620bbf7f245d018` | `policy_v3` | không gọi classifier | `gpt-5.4-mini` | 922 ms | 0,00037575 |

- 5 lượt provider, không fallback, không lỗi provider, không khoản chờ đối soát. **Chi phí ghi nhận 0,0010233 USD**, trần 0,10 USD, mức dự phòng tối đa tính trước 0,01786455 USD.
- Cả ba câu trả lời đều **không đạt** theo chấm khớp đáp án tham chiếu. Ca này cũng không đạt trong ma trận đã lưu. Lượt smoke xác nhận đường định tuyến và trace, không phải bằng chứng chất lượng. Nội dung câu trả lời không được lưu nên chưa phân biệt được sai nội dung hay sai định dạng.
- `policy_version` là mã trong database smoke; `config_hash` của từng draft nằm trong [drafts_live.jsonl](../../eval/results/f05-medium-draft/drafts_live.jsonl).

[Báo cáo live](../../eval/results/f05-medium-draft/live_report.json) · [Trace](../../eval/results/f05-medium-draft/traces.jsonl) · [Sổ ngân sách](../../eval/results/f05-medium-draft/budget_ledger.jsonl) · [Dự toán trước chạy](../../eval/results/f05-medium-draft/preflight.json)

Phần tính lại từ ma trận đã lưu (không phải lượt Gateway): trên 64 ca, policy cũ 42/64, draft 52/64, Fixed-strong 55/64; trên 48 ca lần lượt 41, 41 và 42. Draft tốn hơn Fixed-strong ở cả hai tập. Hai tập đã được xem trước khi viết draft. [Báo cáo](../../eval/results/f05-route-quality/REPORT.md) · [Số liệu](../../eval/results/f05-medium-draft/offline_report.json)

### Kiểm tra hồi quy

Chạy ngày 26/11/2026 trên Windows với Python 3.13.17 và Node 26.13.1 (CI dùng Python 3.11), PostgreSQL 17 (`pgvector/pgvector:0.8.7-pg17`) trong Docker. `python scripts/check_local.py` với `P135_TEST_POSTGRES_URL` trỏ `p135_test`:

| Bước | Kết quả |
| --- | --- |
| secrets | PASS, 525 file, máy không cài gitleaks |
| lint | PASS |
| docs | PASS |
| tests | PASS, 697 passed, không ca nào bị skip, gồm `tests/postgres` |
| eval-gate | PASS, F05 fixture regression `--strict` |
| frontend | PASS, lint, build, test:evaluations |

`ruff check src tests eval` cũng pass.

## Kết quả hiện tại

### Chất lượng chọn tuyến

Trên 48 ca xác nhận đã dùng trong pilot, GPT‑5.4 nano v1 chọn model có câu trả lời đạt ở 41/48, Qwen v1 ở 40/48 và GPT‑5.4 mini fixed ở 42/48. Điểm này tra theo ma trận câu trả lời đã chấm. GPT‑5.4 nano và Qwen đều có 48 nhãn hợp lệ. Gemini Flash-Lite chỉ có 27 nhãn hợp lệ và dùng fallback cho 21 ca còn lại, nên phạm vi so sánh trực tiếp giữa classifier bị giới hạn. Lượt GPT‑5 nano đời 2025 được ghi riêng để tránh nhầm với baseline GPT‑5.4 nano. [Báo cáo chọn tuyến](../../eval/results/f05-route-quality/REPORT.md) · [Ma trận fixed 48 ca](../../eval/handoff/evidence/pilot-fixed-matrix-48.json).

### Chất lượng câu trả lời trên held-out

Vòng 25/11 dùng 64 ca text, gồm 48 ca pilot và 16 ca bổ sung có đáp án tham chiếu, chia đều cho IT Helpdesk và CSKH. Mỗi model sinh một lần qua provider thật cho mỗi ca. Các chiến lược dùng lại cùng ma trận và cách chấm tự động. Phạm vi gồm ca JSON và ca có tham chiếu. Ca tool và ca cần chấm rubric nằm ngoài mẫu này. [Manifest](../../eval/results/f05-heldout-e2e/manifest.json) · [Báo cáo JSON](../../eval/results/f05-heldout-e2e/report.json).

| Chiến lược | Đạt /64 | Chi phí ước tính (USD) |
| --- | ---: | ---: |
| Fixed-strong · GPT‑5.4 mini | 55 | 0,02889900 |
| Rules-only | 44 | 0,01805595 |
| Auto · GPT‑5.4 nano v1 | 42 | 0,01636585 |
| Auto · Qwen v1 | 42 | 0,03379155 |
| Fixed-cheap · GPT‑OSS 20B | 39 | 0,00211830 |

Hai cấu hình dùng LLM classifier bỏ lỡ 14/15 ca chỉ model mạnh giải được. p95 của fixed-strong là 1.458 ms. p95 khoảng 21 giây của các cấu hình Nano/Qwen chứa thời gian chờ retry sau 429 ở lượt gọi OSS, nên cần tách phần chờ đó trước khi dùng p95 để xếp hạng độ trễ. Chi phí cộng phần classifier và generator của cấu hình tương ứng theo đơn giá ghi trong báo cáo. [Nhận định và giới hạn phép đo](../../eval/results/f05-route-quality/REPORT.md#điểm-cần-lưu-ý).

Hai lượt text 78 ca trong artifact local dùng cấu hình khác. Lượt Gemini Flash‑Lite và GPT‑OSS 20B cho rules-only 55/78 và Auto Qwen v1 60/78, với coverage chi phí lần lượt 76/78 và 77/78. Lượt GPT‑5.4 mini fixed riêng đạt 70/78 với coverage 78/78. Đọc các số này theo từng lượt vì cấu hình thực thi và cách chấm có khác biệt. Tham chiếu lần lượt là `heldout_qwen_rules_7489e03b047a493c93440f32aa5c45f0/report_all_78.json` và `accuracy_heldout_485ac901ede546caa9969ea3880b7941/report.json` dưới `eval/results/f05-pilot/`.

GPT‑5.4 nano v1 tiếp tục là baseline **eval** của vòng này. Các kết quả là bằng chứng pilot để chỉnh routing. Kích hoạt production cần dataset, rubric, ngưỡng và binding đã duyệt theo D01–D07 cùng evidence hợp lệ cho đúng policy. [Điều kiện production](plan.md#quyết-định-cần-xem-trước-triển-khai).

## So sánh Flash-Lite và GPT-OSS 20B trên 24 câu development

Hai generator nhận đúng 24 câu của lượt paired routing trước, mỗi app 12 câu. Runner xác nhận hash của tập gốc và gửi cùng chỉ dẫn trả lời ngắn gọn qua F01, giới hạn 768 token, timeout mỗi lượt 8 giây. Thứ tự model đảo giữa các cặp. Có 12 câu JSON, sáu câu đáp án ngắn và sáu câu rubric. Trợ lý chấm 10 phản hồi rubric nhận được. Hai ca lỗi được tính trong mẫu số chất lượng.

| Generator | Đúng / tổng | Đúng nhóm hard | Có phản hồi | p95 | Chi phí có usage | Chi phí / câu đúng |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemini Flash-Lite | 16/24 | 6/8 | 24/24 | 2.922 ms | 0,0076618 USD | 0,00047886 USD |
| GPT-OSS 20B | 15/24 | 5/8 | 22/24 | 1.312 ms | 0,002791125 USD | 0,00018608 USD |

Cả hai model có đủ usage cho 24 lượt. GPT-OSS dùng hết output budget ở hai ca `hard` mà không có nội dung trả về và bị cắt ở một phản hồi khác. Flash-Lite có finish reason `stop` trên cả 24 lượt. Cùng đạt 9/12 câu JSON và 3/6 câu đáp án ngắn. Điểm rubric là 4/6 cho Flash-Lite và 3/6 cho GPT-OSS. Trong 24 cặp, 13 cặp cả hai cùng đúng, Flash-Lite đúng riêng ba câu, GPT-OSS đúng riêng hai câu và sáu cặp cả hai cùng chưa đạt.

GPT-OSS là ứng viên tuyến rẻ, với chi phí trên mỗi câu đúng thấp hơn khoảng 61% trong mẫu này. Flash-Lite là ứng viên đáng giữ cho câu dài hoặc khó theo kết quả dev, cần kiểm chứng trên held-out. Báo cáo chi tiết và rubric lưu ở `eval/results/f05-pilot/generator_concise768_1e05311c42b041dfa5b01e433680c38d/`.

## So sánh GPT-5 nano với Qwen v1

Chạy `gpt-5-nano-2025-08-07` qua OpenAI trên đúng 131 câu development đã đo với Qwen v1. Hai lượt giữ nguyên hash prompt và dataset, ngưỡng confidence 0,6 cùng timeout 4 giây. Nano dùng reasoning `minimal` và giới hạn 256 token để chứa reasoning, còn Qwen dùng `none` và 64 token. Nano trả nhãn hợp lệ 131/131 ở lượt đầu. Số đo p95 là độ trễ classifier ở lượt đầu trong hai thời điểm khác nhau.

| Chỉ số | Qwen v1 | GPT-5 nano v1 |
| --- | ---: | ---: |
| Ca `hard` dự kiến đi tuyến rẻ | 6/34 | 4/34 |
| Ca `easy` hoặc `medium` dự kiến đi tuyến mạnh | 15/97 | 36/97 |
| Đúng cả hai nhãn | 80/131 | 59/131 |
| p95 classifier | 484 ms | 1.469 ms |
| Chi phí niêm yết trên 1.000 lượt classifier | 0,3766 USD | 0,0329 USD |

Nano giảm chi phí riêng bước phân loại khoảng 91%, đồng thời dự kiến tăng số lượt sử dụng model mạnh từ 43 lên 66. Kết quả classifier chưa đo chi phí hoặc chất lượng đầu-cuối. Giữ Qwen v1 làm ứng viên cho lượt benchmark trả lời kế tiếp. OpenAI dự kiến ngừng GPT-5 nano ngày 11/12/2026. [Lịch ngừng hỗ trợ](https://developers.openai.com/api/docs/deprecations)

Báo cáo đối chiếu lưu ở `eval/results/f05-pilot/qwen_v1_vs_gpt5_nano_v1.json`. `python -m pytest tests/ -v --tb=short` với PostgreSQL test riêng đạt 631 ca. Ruff và `git diff --check` đạt.

### Chẩn đoán tuyến sinh câu trả lời với 768 token

Thử Flash-Lite và GPT-OSS 20B qua F01 trên sáu câu dev đã dùng trong benchmark, gồm hai câu JSON và bốn câu rubric. Lượt đầu giữ câu hỏi gốc. Lượt sau thêm chỉ dẫn trả lời thẳng, dùng bảng hoặc gạch đầu dòng ngắn và bám dữ liệu cung cấp. Giữ giới hạn 768 token và timeout 8 giây mỗi lượt ở cả hai lần thử. Điểm rubric do trợ lý chấm.

| Generator | Đạt với prompt gốc | Đạt với chỉ dẫn ngắn gọn | Phản hồi ở lượt sau | Chi phí đo được ở lượt sau |
| --- | ---: | ---: | ---: | ---: |
| Gemini Flash-Lite | 3/6 | 3/6 | 6/6 | 0,0024482 USD |
| GPT-OSS 20B | 1/6 | 3/6 | 5/6 | 0,000982125 USD |

Ở lượt sau, Flash-Lite hoàn tất cả sáu phản hồi với finish reason `stop`. GPT-OSS có một lượt lỗi và một phản hồi trả về với finish reason `length`. Hai generator vẫn thiếu tiêu chí ở một số câu mở. Đây là mẫu chẩn đoán development, cần đo trên mẫu lớn hơn trước khi thay model hoặc prompt mặc định. Báo cáo nằm trong `eval/results/f05-pilot/generator_cap768_6833461ae278419b95d23b84b63b5250/` và `eval/results/f05-pilot/generator_concise768_ac5da0e471434c828f420334f4be558f/`.

## Chạy lại rules-only và Qwen v1 sau khi quota Gemini làm mới

Lượt chạy dùng đúng 24 câu, draft F03, model, giá, rubric, ngưỡng classifier và giới hạn 256 token như lượt trước. Runner xác nhận hash đầu vào và cấu hình khớp, chạy xen kẽ với khoảng cách tối thiểu 13 giây giữa lúc bắt đầu hai request. Khoảng chờ nằm ngoài latency đầu-cuối. Lượt chạy hoàn tất 48 lượt và không phát sinh HTTP 429. Trợ lý chấm 11 phản hồi rubric rồi đối chiếu đủ 24 cặp.

| Cấu hình | Phản hồi thành công | Đúng trên tổng số câu | p50 / p95 đầu-cuối | Chi phí có usage | Ca đủ dữ liệu chi phí |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rules-only | 22/24 | 14/24 | 8.906 / 10.157 ms | 0,00552565 USD | 10/24 |
| Qwen v1 | 24/24 | 14/24 | 1.578 / 10.328 ms | 0,0160361 USD | 18/24 |

Gemini 3.6 Flash timeout 19 lần trên 21 lượt gọi, trả 503 một lần và có một phản hồi thành công. Flash-Lite khôi phục 18/19 request có fallback ở hai nhánh. Trên 24 cặp, 13 cặp cả hai cùng đúng, mỗi nhánh đúng riêng một cặp, chín cặp cả hai cùng không đạt. Chín phản hồi rubric thiếu tiêu chí vì bị cắt ở giới hạn đầu ra. Với 10 cặp đủ dữ liệu chi phí ở cả hai nhánh, Rules-only ghi nhận 0,00188775 USD và Qwen v1 ghi nhận 0,00570960 USD.

Qwen v1 đưa ít request hơn vào tuyến Gemini 3.6 Flash và cải thiện p50. Hai nhánh có cùng tỷ lệ đúng và p95 gần nhau. Chi phí thiếu usage trên nhiều lượt timeout, nên chưa thể kết luận về tổng chi phí trên đủ 24 ca. Báo cáo kết quả và đối chiếu theo từng cặp nằm trong `eval/results/f05-pilot/paired_router_3de9ddaedbbb48a7b45f443f4297b5ea/`. Bước thử tiếp theo nên ổn định model sinh ở tuyến mạnh và kiểm tra giới hạn đầu ra của các ca rubric.

## So sánh rules-only và Qwen v1 đầu-cuối

Chạy live qua F01 trên 24 câu text development từ `combined_v1`, 12 câu mỗi app IT Helpdesk và CSKH. Mỗi app có bốn ca cho mỗi độ khó, gồm sáu ca JSON, ba ca đáp án ngắn và ba ca rubric. Hai nhánh dùng cùng prompt đầu vào, cùng draft F03 (`policy_v6` và `policy_v7`), cùng 256 token đầu ra và cùng timeout. Lượt chạy xen kẽ, đảo thứ tự nhánh theo cặp. Qwen v1 phân loại thành công 24/24 ca, gồm ba ca dưới ngưỡng confidence. Năm phản hồi cần rubric đã được trợ lý chấm thủ công.

| Cấu hình | Phản hồi thành công | Đúng trên tổng số câu | p50 / p95 đầu-cuối | Chi phí có usage | Ca đủ dữ liệu chi phí |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rules-only | 9/24 | 6/24 | 313 / 1.579 ms | 0,0016315 USD | 9/24 |
| Qwen v1 | 20/24 | 12/24 | 1.250 / 2.562 ms | 0,0146663 USD | 20/24 |

Qwen đổi model đầu tiên ở 11 cặp từ Gemini 3.6 Flash sang Flash-Lite. Sáu ca chỉ Qwen trả lời đúng đều thuộc nhóm này. Gemini 3.6 Flash lỗi ở cả 19 lượt gọi trong benchmark, gồm 17 lỗi 429 và hai lỗi 503. Probe sau benchmark xác nhận quota miễn phí theo ngày của project là 20 request cho model. Không có fallback ở các lỗi này. Số đo latency gồm cả lỗi trả sớm và tổng chi phí chưa đủ dữ liệu. Chi phí riêng cho các lượt classifier Qwen là 0,0095280 USD.

Báo cáo và ghi chú chấm nằm trong `eval/results/f05-pilot/paired_router_17358854b58e4e6791a118350b7b5a83/`. Dùng lượt này để đánh giá hành vi khi provider lỗi. Muốn kết luận về chất lượng routing trong điều kiện thông thường, cần chạy lại khi cả hai model sinh đều trả lời ổn định. Tập held-out và ca tool live chưa nằm trong lượt này.

## Thử Qwen prompt v3

Chạy Qwen 3.8 27B trên cùng 131 câu development, ngưỡng confidence 0,6 và tối đa 64 token đầu ra. V3 rút prompt hệ thống từ 1.272 xuống 908 byte và làm rõ yêu cầu chứng minh, kiểm định, chẩn đoán cùng các tình huống biên.

| Chỉ số | Qwen v1 | Qwen v3 |
| --- | ---: | ---: |
| Ca `hard` dự kiến đi tuyến rẻ | 6/34 | 13/34 |
| Ca `easy` hoặc `medium` dự kiến đi tuyến mạnh | 15/97 | 2/97 |
| Đúng cả loại tác vụ và độ khó | 80/131 | 66/131 |
| p95 classifier ở lượt đầu | 484 ms | 531 ms |
| Chi phí classifier niêm yết trên 1.000 ca dev | 0,3766 USD | 0,3007 USD |

V3 trả nhãn hợp lệ ở 131/131 ca ngay lượt đầu. Prompt ngắn hơn giảm chi phí classifier khoảng 20% nhưng tăng số ca `hard` xuống tuyến rẻ. Giữ Qwen v1 làm mặc định thử nghiệm. Báo cáo đối chiếu từng ca nằm ở `eval/results/f05-pilot/qwen_prompt_v1_v3.json`. Độ trễ hai lượt đo ở thời điểm khác nhau.

### Đối chiếu GPT-OSS 20B

GPT-OSS 20B chạy qua Groq với cùng prompt v1, dataset, ngưỡng 0,6 và timeout 4 giây. Profile dùng reasoning `low` và giới hạn 512 token đầu ra. GPT-OSS đưa 14/34 ca `hard` xuống tuyến rẻ và đúng cả hai nhãn ở 69/131 ca. p95 bước classifier là 859 ms. Bốn lượt có HTTP 400. Lượt kiểm tra lại riêng tái hiện mã `json_validate_failed` trên một ca. Báo cáo gốc giữ cả bốn lỗi.

Chi phí classifier niêm yết là 0,00750405 USD trên 127 lượt có usage, tương đương 0,0591 USD trên 1.000 lượt có usage. Chưa có chi phí cho bốn lượt lỗi. Qwen v1 vẫn là cấu hình ứng viên cho benchmark trả lời. Báo cáo so cặp nằm ở `eval/results/f05-pilot/qwen_v1_vs_gpt_oss_20b_v1.json`. Các số liệu trên dùng dev và chỉ đo classifier.

`python -m pytest tests/ -v --tb=short` với PostgreSQL test riêng đạt 630 ca. Ruff và `git diff --check` đạt.

## So prompt classifier Qwen v1 và v2

Qwen 3.8 27B trên Groq chạy cùng 131 câu development và ngưỡng confidence 0,6. Prompt v2 đưa tiêu chí `hard` lên trước và thêm ví dụ tiếng Việt. Hai draft thử cùng dùng tuyến rẻ cho `easy` và `medium`, tuyến mạnh cho `hard` hoặc thiếu tín hiệu. Giữ nhãn gốc. Review đánh dấu hai ca ở ranh giới `medium` và `hard` gồm bài NPV dùng quy tắc quyết định cố định và bài giải hệ phương trình.

| Chỉ số | Prompt v1 | Prompt v2 |
| --- | ---: | ---: |
| Nhãn độ khó đúng | 100/131 | 103/131 |
| Đúng cả loại tác vụ và độ khó | 80/131 | 73/131 |
| Ca `hard` dự kiến đi tuyến rẻ | 6/34 | 7/34 |
| Ca `easy` hoặc `medium` dự kiến đi tuyến mạnh | 15/97 | 16/97 |
| p95 classifier ở lượt đầu | 484 ms | 782 ms |
| Chi phí classifier niêm yết trên 1.000 ca dev | 0,3766 USD | 0,5039 USD |

V2 chuyển đúng nhóm tuyến cho ba ca vi phạm cũ và phát sinh bốn ca. V1 có hai lỗi 429 đã thử lại thành công. V2 trả một nhãn không hợp lệ và ca đó đi tuyến mạnh theo policy. Hai lượt đo ở các thời điểm khác nhau. Chất lượng và chi phí trên bảng tính cả lượt thử lại hợp lệ, độ trễ lấy từ lượt đầu. Báo cáo gộp lưu ở `eval/results/f05-pilot/qwen_prompt_v1_v2.json`. V1 giữ mặc định. Bước thử tiếp theo tập trung vào prompt ngắn hơn, giảm sai tuyến `hard` và kiểm tra trên bộ held-out trước khi đánh giá toàn luồng.

`python -m pytest tests/ -v --tb=short` với PostgreSQL test riêng đạt 626 ca. Ruff và `git diff --check` đạt.

## Qwen 3.8 27B trên Groq

Catalog F03 trên PostgreSQL local xác minh và lưu Groq cùng `qwen/qwen3.8-27b`. Adapter LiteLLM gọi thử thành công với usage. Lượt eval dùng các app thử và mỗi lần gọi ra ngoài đi qua kiểm tra egress và PII của F01.

- Classifier chạy 131 prompt của `routing_supplement/classifier.jsonl`. Lượt đầu trả 129 nhãn hợp lệ và hai lỗi HTTP 429. Cả hai lượt thử lại thành công. Kết quả là 101/131 nhãn tác vụ đúng, 100/131 nhãn độ khó đúng và 80/131 đúng cả hai. Lượt đầu có p50 281 ms và p95 484 ms. Chi phí classifier theo giá niêm yết là 0,0493392 USD, gồm lượt thử lại.
- Qwen kết hợp Gemini phân loại 6/6 ca smoke. Gemini trả được 1/6 câu. Qwen fixed độc lập trả được 6/6 và đạt 4/6 theo đáp án và rubric, với p50 328 ms, p95 7.016 ms và chi phí ước tính 0,0025856 USD. Hai ca rubric chạm giới hạn 256 token. Khi chạy lại riêng ở 1.024 token, cả hai vẫn thiếu ít nhất một tiêu chí. Phản hồi rubric được trợ lý đánh giá thủ công.
- Báo cáo gồm lượt đầu, lượt thử lại, nhầm lẫn theo độ khó, giá ước tính và kết quả smoke nằm tại `eval/results/f05-pilot/qwen_eval_summary.json`. Các số liệu sinh câu trả lời dùng sáu ca development. Tập held-out và tool-call live nằm ngoài smoke này.
- `python -m pytest tests/ -v` đạt 571 ca. Sau đó chạy 50 ca PostgreSQL còn lại trong database test riêng, tất cả đều đạt. Ruff và `git diff --check` đạt.

## Smoke live đủ bốn cấu hình

Gemini 3.6 Flash qua xác minh F03 ở lần thử kế tiếp. Hai draft local `policy_v6` cho IT Helpdesk và `policy_v7` cho CSKH đã được validate. Smoke dùng egress trong tiến trình cho đúng hai app, 3 ca mỗi app qua 4 cấu hình và giới hạn đầu ra 256 token. Kết quả chấm rubric là đánh giá thủ công của trợ lý trên phản hồi thực tế.

| Cấu hình | Thành công | Đạt / đã chấm | p50 / p95 | Cost đo được (số request có đủ cost) |
| --- | ---: | ---: | ---: | ---: |
| `fixed-cheap` | 5/6 | 3/5 | 2.344 / 8.016 ms | 0,0016601 USD (5/6) |
| `fixed-strong` | 2/6 | 2/2 | 1.156 / 8.000 ms | 0,00022875 USD (2/6) |
| `rules-only` | 6/6 | 4/6 | 1.125 / 10.125 ms | 0,00155735 USD (5/6) |
| `llm-router` | 3/6 | 3/3 | 2.234 / 17.078 ms | 0,00024825 USD (0/6) |

Sáu lượt classifier OpenAI đều gặp `RateLimitError`. Phần cost đo được của `llm-router` gồm các lượt sinh có usage. Ba request thành công dùng tuyến xử lý khi classifier lỗi. Bốn phản hồi có rubric đều bị cắt trước khi kết thúc và chưa đạt đầy đủ tiêu chí. Báo cáo và dữ liệu chấm nằm trong `eval/results/f05-pilot/four_arm_live_f862886c68c04145b7f892fad71c95e1/`.

Sửa lỗi ghép report đọc `effective_config` dạng JSON string chuẩn của snapshot. Test hồi quy tái hiện lỗi trên dữ liệu serialize và đối chiếu lại với các report live đã lưu. Toàn bộ pytest đạt 561 ca, skip 50 ca cần PostgreSQL test riêng. Ruff và `git diff --check` đạt.

## Smoke live một phần với Gemini Flash-Lite

F03 xác minh provider Gemini và `gemini-3.5-flash-lite` trên catalog dev. Model Flash-Lite thiếu output cap nên được bổ sung `256` trước khi xác minh. `gemini-3.6-flash` trả HTTP 200 khi đọc metadata. Lượt sinh trả HTTP 503 hoặc timeout, nên chưa có hai draft được validate cho benchmark bốn cấu hình.

Lượt smoke đầu phát hiện LiteLLM từ chối `temperature` trên Flash-Lite khi chạy adapter thật. Test SDK giả lập tái hiện `UnsupportedParamsError`. Adapter giờ chỉ gửi tham số này cho model Gemini mà SDK báo hỗ trợ. Smoke chạy lại dùng sampling mặc định của provider, allowlist chỉ áp dụng trong tiến trình eval và model fixed đã xác minh qua F03.

| App | Phản hồi thành công | Đạt / chấm tự động | Chờ rubric | p50 / p95 | Cost có usage |
| --- | ---: | ---: | ---: | ---: | ---: |
| IT Helpdesk | 1/3 | 0/0 | 1 | 2.578 / 8.000 ms | 0,0011919 USD trên 1/3 lượt |
| CSKH | 3/3 | 2/2 | 1 | 1.062 / 2.516 ms | 0,0010487 USD trên 3/3 lượt |

Theo `eval/results/f05-pilot/fixed_cheap_live_6725cd9377cd406f9bad87452418aeb7/report.json`, tổng phần chi phí đo được là 0,0022406 USD trên 4/6 lượt. Độ trễ tính cả timeout và lỗi. Tập 3 câu mỗi app phục vụ smoke. Chưa có số liệu so sánh với `fixed-strong`, `rules-only` và `llm-router`.

Sau khi sửa adapter, pytest đạt 561 ca và skip 50 ca cần database test riêng. Ruff và `git diff --check` đạt.

## Eval hợp nhất `combined_v1`

`python -m eval.run_combined_routing` chạy 550 câu trả lời qua bốn cấu hình fixture. 1.924 lượt đạt kiểm tra JSON, text hoặc tool và 276 lượt dùng rubric giữ `pending_review`. 50 câu Sales nằm ở app fixture riêng. Bộ classifier có 131 prompt. Rule F01 khớp nhãn độ khó 25 ca và trả độ khó chưa xác định 88 ca.

24 ca edge chỉ chạy một lần. Runner cô lập xác minh 3 chuỗi timeout → fallback, 5 ca che marker tổng hợp và ghi trace 11 ca. 5 ca injection hoặc nội dung có hại cần đánh giá hành vi riêng. Báo cáo offline giữ metric provider và nhãn cheapest chưa đo.

`python -m pytest tests/ -v` đạt 561 ca, 50 ca PostgreSQL test riêng được skip. Ruff và `git diff --check` đều đạt. Bộ test chạy với LiteLLM local cost map và `PYTHON_DOTENV_DISABLED=1`.

Kiểm tra live ban đầu qua CLI cho IT Helpdesk và CSKH trả exit 2 vì app chưa có quyền egress. Kết quả sau khi người dùng xác nhận được ghi ở mục smoke live một phần. [Lệnh chạy và dữ liệu](../../eval/README.md#eval-hợp-nhất-với-ba-file-bổ-sung)

## Pilot IT Helpdesk và CSKH

Hai app `IT Helpdesk (Eval)` và `CSKH (Eval)` đã được tạo bằng F02 trong PostgreSQL dev cục bộ. Cả hai có trạng thái `active`. ID local nằm trong `eval/results/f05-pilot/apps.local.json`. Mỗi app có 160 câu development, 40 câu held-out theo nhóm tình huống, trong đó có 80 câu tool. [Dữ liệu và lệnh chạy](../../eval/README.md#pilot-it-helpdesk-và-cskh)

| Lệnh | Kết quả |
| --- | --- |
| `python -m eval.run_pilot` | 40/40 lượt đạt, gồm 4 lượt fallback do timeout giả lập. |
| `python -m eval.run_pilot --text-cases 96 --tool-cases 64` | 1.280/1.280 lượt development đạt qua bốn cấu hình. |
| `python -m eval.run_pilot --split test --text-cases 24 --tool-cases 16` | 320/320 lượt held-out đạt qua bốn cấu hình. |
| `python -m pytest tests/test_services/test_routing_pilot.py tests/test_services/test_evaluation_live.py tests/test_eval_scripts.py -q` | 20 passed. |
| `python -m pytest tests/ -v` | 556 passed, 50 skipped vì chưa cấu hình DB test riêng. Chạy với LiteLLM đã ghim, local cost map và `PYTHON_DOTENV_DISABLED=1` để LiteLLM không nạp `.env` vào môi trường của unit test. |

Các lượt pilot trên dùng provider và classifier giả lập. Tool đọc JSON cục bộ và kiểm tra tên tool, đối số cùng câu trả lời. Hai app local chưa có active policy F03. Pilot chưa có số đo quality, cost và p95 từ provider thật.

## Regression và policy trong luồng Gateway local

Test HTTP chạy regression fixture F05 cho ứng viên có cùng policy ID, phiên bản và hash F03. Thiếu báo cáo hoặc thiếu xác nhận Admin trả 409 và Gateway vẫn dùng policy cũ. Xác nhận Admin cùng PASS hợp lệ làm request tiếp theo chọn model và ghi đúng phiên bản policy mới. Evidence fixture có `eligible_for_production=false`. T036 và T040 vẫn chờ fingerprint, nguồn giá và evidence bền vững đã duyệt. [Ca kiểm thử](../../tests/test_api/test_gateway.py)

- HTTP loopback xác nhận Playground đổi từ `policy_v1` / `model_strong` sang `policy_v2` / `model_balanced` sau khi Admin xác nhận. Trước đó, yêu cầu activate thiếu report hoặc thiếu confirm trả 409 và policy giữ nguyên.
- Chromium kiểm tra Admin chạy benchmark hai chiến lược và regression PASS, rồi chia sẻ report cho hai app. Engineer chỉ đọc và xuất báo cáo của app được cấp. Thu hồi share làm export trả 404 và gỡ dữ liệu đang hiển thị. Build demo dùng `NEXT_PUBLIC_G1_DEMO_POLICY_VERSION=policy_v2` để gửi đúng ứng viên F03. [Quickstart](quickstart.md)
- CLI regression fixture trả `pass` (exit 0), `fail` (exit 1) và `insufficient_data` (exit 1). Python 3.11 chạy `python -m pytest tests/ -v` đạt 443 ca. Ruff, `npm run lint`, `npm run build` và `npm run test:evaluations` (6 ca) đạt.

## Ghép nhánh F04/F05 ngày 18/11/2026

Nhánh local `feature/f04-f05-monitoring-evaluation` ghép bản demo `c7a8d04` với `origin/feature/f04-f05-monitoring-evaluation` tại `f4748de`. Worktree nằm ở `.worktrees/f04-f05-merge` trong repo chính.

- Dùng API F04 tại `src/observability/api.py`, model F05 tại `src/models/evaluation.py` và các service `evaluation_*` của bản demo làm hợp đồng cho frontend đã duyệt. Chọn các implementation này khi giải quyết phần F04/F05 trùng chức năng từ nhánh GitHub, bao gồm các test tương ứng của bản demo.
- Giữ catalog, policy, activation và bộ test F03 từ `bc7c462`. `PolicyServices` sử dụng cổng `GateEvidenceProvider` của F03. Provider mặc định rỗng trả thiếu bằng chứng, chờ adapter F05 thuộc T040.
- `src/main.py` đăng ký API F03 cùng API F04 và F05. Bộ hồi quy mới xác nhận OpenAPI có đủ ba nhóm, schema metrics phù hợp frontend và header scaffold F03 không cấp quyền vào F04/F05.
- Metadata nghiệm thu và chính sách T030 của F04 được mang vào worktree ghép. Nhánh `codex/f05-f02-integration` tiếp tục chứa phần nối phiên F02 của T035. Nhánh ghép này dùng mốc demo độc lập làm nền.

| Kiểm tra bản ghép | Kết quả |
| --- | --- |
| `python -X utf8 -m pytest tests/ -v` | 266 passed trên Python 3.12.2, Windows. |
| `python -m ruff check src/ tests/ eval/run_routing_eval.py` | Đạt. |
| `npm.cmd run lint` | Đạt. |
| `npm.cmd run test:evaluations` | 6 passed, gồm đối chiếu DTO TypeScript từ API fixture. |
| `npm.cmd run build` với preview F04/F05 | Đạt, gồm Overview, Requests, Evaluation và report cấp app. |

Các lệnh pytest/lint/build được chạy ngoài sandbox sau khi tiến trình trong sandbox bị kẹt. Worktree tái sử dụng `.venv` và `client/node_modules` từ checkout chính bằng junction. Frontend giữ các màn đã duyệt. Các bước nối Gateway, dữ liệu bền vững, giá và fingerprint production tiếp tục theo task tích hợp của F04/F05.

Ngày 17/11/2026, checkout `codex/005-f04-observability-monitoring`. Hoàn thành T001–T033 bằng fixture. Các quyết định D01–D08 vẫn cần chốt cho production.

## Nghiệm thu tích hợp G1 trên develop

Kiểm tra nhánh `codex/f04-f05-g1-integration` trên nền `8dd0012`. Tái sử dụng T035 từ `8b4ac6c`. F04, F05 và API quản trị F03 cùng dùng phiên F02. AppShell chỉ hiện Evaluation với Admin. Route báo cáo Engineer kiểm đồng thời quyền `read` app và grant chia sẻ đang hiệu lực.

| Task | Kết quả |
| --- | --- |
| **T035, đã nối F02** | Test app chính dùng token do `POST /api/v1/auth/login` cấp cho Admin, Engineer A và Engineer B. Kiểm tra 401/403/404, hai app, thu hồi membership F02 và share F05, phạm vi report/cases/detail/export. Chromium chạy benchmark và regression PASS có nhãn demo. Mỗi Engineer mở đúng báo cáo đã được chia sẻ, link app khác trả 404 và export sau revoke gỡ dữ liệu đang hiển thị. |
| **T036, fixture** | Test giá theo UTC dispatch trước và đúng mốc đổi, classifier/fallback, thiếu giá giữ coverage thiếu. Test đổi prompt, model revision hoặc safety làm evidence cũ mismatch. Candidate lookup F03 độc lập với policy active. Cổng đọc snapshot và bảng giá F03 chưa được nối vào F05 production. |
| **T040, adapter test** | `test_evaluation_activation.py` gọi API login F02, chạy rồi đọc report F05 và gọi endpoint activate thật của F03. Thiếu run, FAIL, thiếu số đo, PASS sai version, PASS hết hạn và PASS thiếu confirm đều trả 409, giữ nguyên active và lịch sử. PASS đúng version có confirm kích hoạt trong test với nguồn gate được inject. Sau khi kích hoạt version mới, bằng chứng gốc đã thu hồi bị từ chối khi rollback. Rollback thành công với PASS mới và confirm đúng version. Nguồn mặc định của F03 trả `EVIDENCE_MISSING` kể cả khi F05 fixture có PASS. |

Chạy `.venv/Scripts/python.exe -m pytest tests/ -v --tb=short` đạt **434 test**. `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` đạt. `npm run lint`, `npm run build` với cờ demo và `npm run test:evaluations` đạt, gồm **6 test client contract**. Chromium kiểm hai vai trò, hai app và màn hẹp 390 px. **0 lượt gọi provider.** [Cách chạy](quickstart.md#2-khởi-động-preview)

### Hợp đồng F03 còn thiếu cho T036/T040

- **T036** — `get_candidate_snapshot(version)` và catalog `Model.prices[]` đã có. Cần nguồn snapshot Fixed Model cùng model/provider revision và app scope được resolve. Candidate fingerprint cần schema canonical gồm prompt/template, classifier/router, sampling/retry và safety/PII. Chốt khóa model/revision và version lịch sử giá đã ghim cho từng run. [Đối chiếu chi tiết](#t036--đầu-vào-f03-còn-chờ-xác-nhận)
- **T040** — `GateEvidenceProvider.get_report(run_id)` chỉ trả bản rút gọn và chưa nhận binding kỳ vọng từ F03. Cần chốt chỗ F03 dựng `expected_binding` độc lập từ snapshot, scope, baseline, dataset held-out, execution settings, rubric và criteria. Cần nguồn bằng chứng bền vững và có thẩm quyền để gọi `GateResolver.resolve_gate(run_id, expected_binding, now_utc)` trong giao dịch activate/rollback, kiểm cả provenance, TTL và revoke trước khi đổi active. Adapter test chỉ chạy trong `tests/`. [Hợp đồng tích hợp](contracts/integration.md#f05--f03-gate-evidence)

## Nghiệm thu bản demo độc lập

Ngày 18/11/2026, worktree sạch từ `6a81143` trên `codex/006-f05-evaluation-optimization`. Windows, Python 3.11.4, Node.js 24.14.1 và Next.js 16.4.6. Cài mới từ `requirements.txt` và `client/package-lock.json`. Pip mặc định trên Windows gặp lỗi mã hóa chú thích trong requirements, chạy lại với `-X utf8` đã cài thành công. [Hướng dẫn chạy](quickstart.md)

### Admin benchmark

Admin chạy từ Chromium và HTTP loopback. POST trả `202/pending`; lượt chạy hoàn tất **4/4 cặp** và có đủ hai chiến lược. CLI tạo 8 result từ cùng 4 case và ghi report/cases theo run ID `eval_5357b54fcf0c477eaab4682b22d19b37`.

| Chiến lược | Quality (coverage) | Chi phí USD (coverage) | p95 ms (coverage) | Thành công |
| --- | --- | --- | --- | --- |
| Fixed Model | 1,00 (4/4) | 0,00540 (4/4) | 1.000 (4/4) | 4/4 |
| Intelligent Routing | 0,667 (3/4) | 0,005495, phần đo được (3/4) | 11.620 (3/4) | 3/4 |

Chromium mở được chi tiết case latency 0 ms, lọc theo chiến lược và xuất JSON đúng bộ lọc.

### Regression held-out

| Scenario | Gate | Exit strict | p95 coverage | Run ID |
| --- | --- | --- | --- | --- |
| `pass` | PASS | 0 | 4/4 | `eval_5537003277cc4c57bcd8f28687777e53` |
| `fail` | FAIL, quality 0,75 và delta −0,25 | 1 | 4/4 | `eval_22c8f0f377924502a41206b40069cda1` |
| `insufficient_data` | Thiếu dữ liệu | 1 | 3/4 | `eval_2f11d981769d46889b6f6d6e1d0c6f9a` |

Cả ba lượt CLI hoàn tất, artifact có `eligible_for_production=false` và không ghi response held-out. Test API bao phủ cả ba kết quả. Chromium xác nhận badge **Đạt** cho scenario pass.

### Quyền đọc báo cáo Engineer

HTTP loopback dùng run `eval_a01b64e7d53e489ab31cdd10e63dee56`. Request thiếu auth trả 401 và Engineer chạy benchmark trả 403. Trước khi share, Engineer nhận 404 trên report, danh sách case, chi tiết case và export. Sau khi Admin chia sẻ cùng report cho cả hai app, Engineer A chỉ truy cập projection `app_001` và các case của app đó. Link `app_002`, báo cáo chưa chia sẻ và báo cáo bị thu hồi dùng cùng nội dung 404. Sau DELETE share trả 204, cả bốn đường đọc của app tiếp tục trả 404. Chromium kiểm thêm dữ liệu đang hiện bị gỡ khi export sau thu hồi, và layout 390 px không tràn ngang.

### Kiểm tra trước commit

- `.venv/Scripts/python.exe -m pytest tests/ -v` — **241 passed**.
- `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` — đạt.
- `npm run lint`, `npm run build` với cờ fixture và `npm run test:evaluations` — lint/build đạt, **6 test contract đạt**.
- Các số liệu là fixture, **0 lượt gọi provider**. Trạng thái T034–T044 vẫn mở trên nhánh demo.

## Nghiệm thu T030–T031

T030 có ba mockup tương tác cho Admin Evaluation và báo cáo cấp app của Engineer. Đã kiểm tra bằng Chromium tại 1024, 390 và 320 px. Các phương án hiển thị đủ trạng thái, giữ N/A và số 0, mở đúng case, giới hạn báo cáo Engineer theo app và ẩn dữ liệu khi quyền bị thu hồi. Người giao việc chọn **Lịch sử** trong preview và xác nhận UI ổn. [Các phương án](ui-preview.md)

T031 đã hoàn thành. Typed client dùng Bearer token do caller cung cấp và giữ nguyên key cùng body từ lúc tạo `EvaluationSubmission` đến lúc retry. Kiểm tra sinh dữ liệu trực tiếp từ FastAPI fixture và đối chiếu DTO bằng TypeScript, sau đó thử transport bằng các response này. Các ca bao phủ 202, trạng thái chạy, gate, null và số 0, cursor, share/revoke 204, export đúng app và lỗi 401/403/404/409/422.

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run test:evaluations` từ `client/` | 6 pass và DTO fixture qua `tsc`. |
| `npm.cmd run lint` từ `client/` | Đạt. |
| `npm.cmd run build` từ `client/` | Đạt khi chạy lại sau lỗi EPIPE của worker trong sandbox Windows. |
| `git diff --check` | Đạt. |

## T032 — Đã duyệt bản chạy thử

Platform Admin mở **Evaluation** ngay sau **Request Traces** trong sidebar fixture. Trang `/evaluations` dùng bố cục Lịch sử đã chọn, với danh sách lượt chạy trong lần mở trang ở cột trái và kết quả bên phải. F05 có địa chỉ API riêng để giữ dịch vụ F04 hoạt động độc lập. Các lệnh chạy preview nằm trong [quickstart](quickstart.md).

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run lint` và `npm.cmd run build` với cờ preview | Đạt. Build có route `/evaluations`. |
| `npm.cmd run test:evaluations` | 6 pass. DTO đối chiếu với API fixture, gồm pending/running/failed và idempotency. |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | 241 pass. CORS của preview chấp nhận frontend loopback và từ chối origin ngoài danh sách. |
| Chromium ở 1440 và 390 px | Chạy benchmark, chọn history, lọc chiến lược, kiểm tra giữ focus, mở case có 0 ms và N/A, xem timeout/fallback, xuất JSON đúng filter. Regression fixture kết luận thiếu dữ liệu khi p95 chỉ có 3/4 cặp. Không có lỗi JavaScript và không tràn ngang trang ở 390 px. |
| Ruff cho harness/test Python và `git diff --check` | Đạt. |

Người giao việc đã duyệt bản chạy trên trình duyệt theo [quy trình UI](../../client/AGENTS.md). Các lần chạy dùng fixture và không gọi provider.

## T033 — Đã duyệt bản chạy thử

Platform Admin mở benchmark đã hoàn tất trong Evaluation, chọn app để chia sẻ và lấy link. AI Engineer mở `/applications/{app_id}/evaluation-reports/{report_id}` để xem so sánh chiến lược, lọc nhóm và case, mở chi tiết và tải JSON. Preview dùng phiên Engineer của `app_001` và API fixture. Người giao việc đã duyệt màn báo cáo chia sẻ theo [quy trình UI](../../client/AGENTS.md). Kết nối phiên Dashboard thật thuộc T035.

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run lint` và `npm.cmd run build` với cờ preview | Đạt. Build có route dynamic cấp app. |
| `npm.cmd run test:evaluations` | 6 pass và DTO fixture qua `tsc`. |
| `.venv/Scripts/python.exe -m pytest tests/test_api/test_evaluations.py -q` | 16 pass, gồm kiểm tra chia sẻ, export và thu hồi quyền theo app. |
| Chromium ở 1440 và 390 px với API fixture | Admin chia sẻ cùng báo cáo cho hai app. Engineer chỉ thấy dữ liệu của app mình, mở case có latency 0 ms, tải JSON đúng app và bộ lọc. Trang không tràn ngang ở 390 px. Link sai app, sai định dạng, báo cáo thiếu và đã thu hồi cùng hiện thông báo không tìm thấy. Thử export sau khi bị thu hồi gỡ dữ liệu đang hiển thị. |

### Review phụ thuộc sau T033

- **T034:** D01–D07 còn chờ xác nhận cho production, gồm nguồn và quyền dùng dataset, rubric/calibration, profile/ngân sách, ngưỡng gate, TTL/phạm vi và retention.
- **T035:** F02 `0b483da` có `get_current_user`, quyền đọc app từ `AppStore` và `AppShell` có phiên đăng nhập. Cần review cách nối dependency và dùng menu chung cho Evaluation và báo cáo app. Sau đó kiểm tra 401/403/404, thu hồi chia sẻ và cách ly hai app với token F02 trên checkout tích hợp.
- **T036:** F03 `bc7c462` có `get_candidate_snapshot` và lịch sử giá theo `effective_from`. Cần thống nhất fingerprint bao phủ model/provider revision, prompt và safety/PII, cùng cách ghim snapshot baseline và phiên bản giá theo UTC dispatch. Contract `GateEvidenceProvider` với F03 được review riêng ở T040.

Đã kiểm tra các commit trên origin trong đợt duyệt T033. Các nhánh F02/F03 được fetch để đọc và chưa được merge. Đợt này chỉ cập nhật tài liệu, giữ kết quả kiểm thử T033 phía trên.

## T035 — Tích hợp F02, đã duyệt UI

Đã triển khai trên `codex/f05-f02-integration`, ghép F05 `6a81143` với F02 `0b483da`. F05 sử dụng phiên Bearer do F02 cấp. Quyền đọc app được lấy lại từ F02 cho từng request; Engineer cần thêm chia sẻ còn hiệu lực của báo cáo. Trang Evaluation dùng AppShell và menu chỉ xuất hiện cho Platform Admin. Link báo cáo mở lại đúng địa chỉ sau khi đăng nhập. Báo cáo app dùng layout chung, giữ các bảng và bộ lọc đã duyệt ở T033.

| Kiểm tra | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **287 passed**. Ba test mới vào app chính, đăng nhập qua `/api/v1/auth/login` với Admin và hai Engineer ở hai app khác nhau. Bao phủ 401, 403, 404 cùng nội dung an toàn, bỏ membership F02 và thu hồi share F05. Kiểm report, danh sách case, chi tiết và export; app còn quyền vẫn đọc được. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | Đạt. |
| `npm.cmd run lint`, `npm.cmd run build`, `npm.cmd run test:evaluations` | Đạt ở worktree tích hợp. Sáu test typed client đạt. |
| Chromium, 1440 px và 390 px | Admin đăng nhập và chia sẻ benchmark cho hai app. Mỗi Engineer đăng nhập từ link báo cáo, chỉ xem được app mình, mở link app kia nhận cùng thông báo 404. Engineer A tải JSON có đúng phạm vi, truy cập thẳng Evaluation bị chặn. Sau khi Admin thu hồi A qua API, lần export tiếp theo xóa dữ liệu đang hiển thị và báo 404. Trang Engineer không tràn ngang ở 390 px. |

Luồng thử dùng tài khoản F02 và AppStore in-memory. Dataset, snapshot, execution và clock vẫn là fixture, không gọi provider. Phiên bản tích hợp dùng cùng API origin cho phiên F02 và request F05. Ngày 18/11/2026, người giao việc xác nhận tiếp tục sau khi xem preview AppShell tích hợp theo [quy trình UI](../../client/AGENTS.md). [Cách chạy lại](quickstart.md#preview-dashboard-tích-hợp-f02)

## T036 — Đầu vào F03 còn chờ xác nhận

Đối chiếu `origin/feature/f03-model-policy` tại `0e0f51f` ngày 18/11/2026. Implementation F03 từ `bc7c462` cung cấp `get_candidate_snapshot(version)` độc lập với active policy. `CatalogService.list_models(actor)` cho Admin đọc `Model.id` và `prices[]` gồm `effective_from`, `price_in` và `price_out`, đơn vị USD/triệu token. Snapshot policy ghim mức giá tại lúc tạo. T036 cần snapshot lịch sử giá để tính theo thời điểm UTC của mỗi dispatch.

- F03/F01 cần chốt nguồn và schema canonical cho model/provider revision, classifier/router, prompt/template, sampling/retry và safety/PII. `config_hash` hiện có chưa ghim đủ các trường này để từ chối evidence cũ khi chúng đổi.
- Cần xác nhận nguồn snapshot Fixed Model và cách ánh xạ scope global của F03 vào app scope đã được resolve cho run F05.
- Cần xác nhận cổng đọc lịch sử giá bất biến cho cả hai chiến lược và các lượt classifier/fallback, khóa model/revision và version để đối chiếu khi audit. Chốt việc bắt buộc timezone ở `PriceInput.effective_from` và chuẩn hóa UTC. F05 áp giá trên khoảng từ `effective_from` đến trước mốc kế tiếp. Thiếu giá giữ là thiếu coverage theo hợp đồng F05.

T036 còn mở. Chạy lại pytest cho test_evaluations.py, test_evaluation_consumers.py và test_evaluation_metrics.py đạt 45 test, bao gồm binding và chi phí bằng fixture. [Hợp đồng F03/F01](contracts/integration.md#f01f03--f05-execution)

## Nghiệm thu T024–T029

Xác minh lại ngày 17/11/2026 theo yêu cầu tiếp tục cùng phạm vi: sáu task T024–T029 vẫn đã hoàn thành; không phát sinh thay đổi code. Chạy lại `.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_reports.py tests/test_services/test_evaluation_quality.py tests/test_api/test_evaluations.py -q` đạt **28 passed** trong 1,69 giây; `.venv/Scripts/python.exe -m pytest tests/ -v` đạt **239 passed** trong 12,70 giây. Ruff và `git diff --check` tiếp tục đạt. Không có extension hook; tiếp tục dừng trước T030.

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_reports.py tests/test_services/test_evaluation_quality.py tests/test_api/test_evaluations.py -v` | **28 passed**, 1,08 giây. |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **239 passed**, 11,09 giây; Python 3.12.2, Windows. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | **All checks passed**. |
| `git diff --check` | Đạt. |

T024 viết test report/query/share trước schema/service. T025 thêm grant theo report/app và metadata projection. T026 nhóm task/difficulty/actual model, giữ mẫu số và coverage sau khi lọc. T027 thêm API cases/detail/export, share/revoke và app projection. T028 thêm quality observation/policy/model binding có validation. T029 thêm publication HTTP, resolver và consumer tests F04.

| Tình huống | Kết quả |
| --- | --- |
| Hai app | Engineer A có app A và report grant A chỉ nhận 2 case mỗi strategy; không có app B, dev_3/dev_4 hoặc cấu hình hiệu lực toàn hệ thống trong report/export/cases. Engineer B không đọc A. Ngoài quyền và case không tồn tại cùng 404. |
| Share/revoke | Share lặp trả cùng grant, revoke ngừng GET/export/lookup. Share lại cấp generation mới; publication gắn grant cũ tiếp tục bị chặn tới khi Admin công bố lại. Report lịch sử bất biến. Pending/unknown app không share được. |
| Filters/cursor | Task/model/outcome/strategy và difficulty dùng trên tập case đã scope. Cursor dùng created_at cùng case/strategy/repetition để phân định timestamp trùng; dùng cursor khác phạm vi không mở quyền. Query cố truyền application_id khác bị từ chối 422. |
| Nhóm và N/A | App B/router/summary thiếu latency trả p95 null, coverage 0/1. Cửa sổ rỗng có quality/cost/latency/success_rate null. Insight chỉ chọn metric có số đo và case/request refs hỗ trợ; không áp ngưỡng production. |
| Final model và billing | App A/router: balanced có 2 final responses, quality 0,5. Strong có 0 final responses/quality null, nhưng nhận timeout + classifier cost 0,000975 USD. Balanced nhận 0,0042 USD. Tổng model-attributed cost bằng 0,005175 USD. |
| Quality provenance | App A/balanced/router score 0,5, coverage 2/2; source là observation ID tra được theo quyền. Không tạo observation router cho strong chỉ có timeout/classifier. Sai rubric/model revision/hash, thiếu coverage hoặc hết hạn không xuất QualityScore. |
| Không trộn nguồn | Khi hai strategy cùng gọi strong nhưng score 1 và 0, policy chọn strategy trả đúng 1 hoặc 0. Nhiều run chọn publication hợp lệ mới nhất, không trung bình các run hoặc rubric. Điểm 0 giữ nguyên; score null/coverage 0 vẫn lưu provenance và không projection. |
| Consumer F04 | Resolver trả đúng bốn field QualityScore hiện có. `metrics_by_model` nhận quality cho balanced, strong giữ N/A. Revoke share làm tất cả projection quality của app đó ngừng xuất. Không thay schema/API vận hành F04. |
| Held-out | Management cases/detail/export bỏ messages/reference/response và input hash riêng từng case. Mặc định từ chối chia sẻ held-out khi D07 chưa chốt; quality publication held-out luôn bị từ chối. |
| HTTP | Missing auth 401, Engineer mutation 403, publication cần grant active và policy server. Publish lặp cùng provenance/grant trả observation cũ. Client không truyền score hoặc policy tự tạo qua body. |

Policies thử `quality_router_fixture_v1` và `quality_fixed_fixture_v1` do fixture server nạp: cùng rubric fixture, đúng strategy, source fixture, coverage 100%, tối thiểu 1 final-response measurement, TTL một giờ từ completed_at, chọn run hợp lệ mới nhất. Đây là tham số thử D08, không phải quyết định production. Khi chưa có fingerprint model từ F03, fixture hash chỉ bao phủ model_id/revision; nguồn thật cần fingerprint do server cấp.

Không gọi provider thật. Không đổi frontend hoặc API vận hành F04; không chạy frontend lint/build và chưa xác minh CI Python 3.11. Repo/grant/publication lưu memory. F02/F03/G1 thật và kết nối resolver vào nguồn F04 thuộc T035/T036/T038/T041; T030 trở đi giữ mở. Cảnh báo pytest-asyncio về loop scope hiện có vẫn xuất hiện.

## Nghiệm thu T019–T023

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_gate.py tests/test_services/test_evaluation_consumers.py tests/test_api/test_evaluations.py tests/test_eval_scripts.py -v` | **52 passed**, 8,50 giây. |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **222 passed**, 9,11 giây; Python 3.12.2, Windows. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | **All checks passed**. |
| `git diff --check` | Đạt. |

T019 viết các test gate trước schema/logic. T020 bổ sung GateCheck/GateEvaluation/GateBinding/GateEvidence có validation cho PASS, coverage, số hữu hạn và provenance. T021 tính sáu check từ case measurements đã ghim và commit report/evidence/status trong cùng transaction memory. T022 thêm tạo/approve rubric và criteria, giữ timestamp duyệt ở server và từ chối sửa version đã duyệt. T023 cung cấp `GateResolver.resolve_gate(evaluation_run_id, expected_binding, now_utc)` cùng consumer double F03.

| Tình huống | Bằng chứng kiểm tra |
| --- | --- |
| PASS | 4/4 case held-out: quality 1, delta 0, cost 0,005 USD, p95 1.000 ms, success 1, safety violations 0. Sáu check pass. |
| FAIL | Một response sai: quality 0,75, delta −0,25; gate fail. Khi vừa vi phạm quality vừa thiếu latency, check thiếu vẫn được giữ. Safety violation đã đo được cũng fail khi còn một safety sample thiếu. |
| Thiếu dữ liệu | Bỏ quality/cost/latency/safety: không PASS; coverage và reason được giữ. Scenario thiếu latency có 3/4 sample. |
| Min samples/approval | Đếm case khác nhau, repetitions không tăng số case độc lập. Criteria draft hoặc approved từ lúc started_at trở đi không tạo PASS; admission từ chối split sai/criteria thiếu. |
| Binding | Thay riêng prompt/safety/classifier/model revision làm mismatch. Kiểm policy version, sampling settings, app scope, held-out version/hash, baseline revision/hash, rubric/scorer/calibration, criteria version/hash. |
| Thời hạn/thu hồi | Chấp nhận tại completed_at và trước valid_until một microsecond; từ chối ngay tại valid_until, trước completed_at hoặc sau revoke. Revoke lặp giữ timestamp đầu; report đã hoàn tất giữ nguyên. |
| Transaction/lifecycle | Lỗi tại evidence publish rollback cả evidence/report/completed; checkpoints được dùng lại, không gọi lại execution đã có result. Pending/failed/benchmark không cấp evidence. |
| F03 | Port chỉ đọc; fixture PASS bị production context từ chối. Live-source double thử activate/rollback: Admin và confirm vẫn bắt buộc, sai/hết hạn/thu hồi không đổi active. Đây là contract test, chưa nối module F03 thật. |
| API/CLI | Admin-only create/approve/run, version approved bất biến, judge cần calibration từ registry server. Tạo → duyệt → chạy bằng version mới đạt. API không trả prompt/reference/response held-out. CLI strict trả 0/1/1 cho pass/fail/insufficient_data; artifact held-out bỏ response. |

Execution/scorer/price/clock vẫn là fixture; **0 provider calls thật**. Fixture clock tiến một microsecond mỗi lần đọc và tiến theo latency script, bảo đảm thứ tự approval/start mà không sleep. TTL thử là một giờ. `eligible_for_production=false` cho mọi run thật sự được harness này tạo ra. Live-source double chỉ nằm trong test, không bật live execution hoặc eligibility từ HTTP body.

Lệnh regression trong [quickstart](quickstart.md) hiện chạy được. Dùng thêm `--fixture-scenario fail` hoặc `--fixture-scenario insufficient_data` để kiểm nhánh strict. T024 trở đi, F03/F01/F02/G1 thật và các quyết định production vẫn ngoài đợt này. Cảnh báo pytest-asyncio về loop scope hiện có vẫn xuất hiện; chưa chạy CI Python 3.11 hoặc provider thật. Không thay frontend nên không chạy frontend lint/build.

## Kết quả kiểm thử mốc T001–T018

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **178 passed**, 7,21 giây; Python 3.12.2, Windows. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | **All checks passed**. |
| `git diff --check` | Đạt sau dọn dòng trắng cuối file. |

Kiểm tra gồm dataset canonical SHA-256/Decimal/Unicode, version bất biến và rollback publish, import F05/legacy tường minh, cross-split input/lineage, metadata held-out, quyền 401/403, paired execution và scope trước dispatch, snapshot history, idempotency theo actor, zero/null/coverage, giá theo UTC dispatch, classifier/fallback billing, scorer error, timeout/cancelled, claim đồng thời, checkpoint/re-delivery và atomic report publish.

Có cảnh báo cấu hình `asyncio_default_fixture_loop_scope` từ pytest-asyncio hiện có. Không thay cấu hình test chung trong phạm vi này. Không sửa agent hoặc frontend, không chạy UI lint/build; chưa xác minh Python 3.11 CI.

## Demo CLI

```powershell
.venv/Scripts/python.exe eval/run_routing_eval.py --mode fixture --kind benchmark --dataset-id team_synthetic --dataset-version development_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --output-dir <output-dir>
```

Exit 0, run `eval_1051d68940514056979450a6737c804f`, completed. Artifact theo run ID gồm `report.json` và `cases.json`; không ghi đè report prototype. Chạy lại tạo run/artifact khác.

## Demo API HTTP loopback

Chạy `.venv/Scripts/python.exe -m tests.fixtures.f05.preview`, bind `127.0.0.1:8015`; dùng identity Admin thử được inject riêng. POST `/api/v1/admin/evaluations/runs` trả **202/pending**, GET sau worker trả **200/completed**, progress **4/4 pairs**. Gửi lại cùng key/body nhận cùng run ID; khác body trả **409**. Thiếu auth trả **401**, Engineer chạy benchmark trả **403**. Summary CLI/API bằng nhau. Đã dừng preview sau demo. Cách gọi có thể lặp lại trong [quickstart](quickstart.md).

## Số đo fixture

Development có 4 case, 2 app, 2 strategy, 1 repetition: **8 result, 10 billed-call records**. Một logical execution router có fallback, một provider error, một quality/usage/cost/latency đo bằng 0, một result thiếu latency. Clock được điều khiển, không sleep theo latency giả lập.

| Strategy | Quality (coverage) | Execution cost USD (case coverage) | p50 / p95 ms (coverage) | Success |
| --- | --- | --- | --- | --- |
| Fixed Model | 1,0 (4/4) | 0,00540 (4/4) | 1.000 / 1.000 (4/4) | 4/4 |
| Intelligent Routing | 0,666667 (3/4) | 0,005495, tổng phần đo được (3/4) | 120 / 11.620 (3/4) | 3/4 |

Router có cost-call coverage 5/6; một call xảy ra trước thời điểm có giá nên case cost giữ null. Fallback đầy đủ là 0,005175 USD, gồm timeout 0,0009 + response 0,0042 + classifier 0,000075. Case ở đúng mốc giá mới có cost 0,00032 USD. Paired quality delta −0,333333 trên 3/4 cặp. Quality error null; quality 0 được giữ trong trung bình. Judge cost null vì scorer rule không thực hiện billed judge call.

Mọi execution/scorer/price/clock dùng fixture. Provider calls thật **0**, chi phí provider thật **0**. Số đo trên là dữ liệu tổng hợp phục vụ kiểm tra pipeline.

## Giới hạn tại mốc T001–T018

Repository/job/artifact là memory/local fixture; auth F02, F01 eval execution, F03 catalog/giá và G1 persistence/worker thuộc các task tích hợp. Main app đã đăng ký router dưới `/api/v1`, dependency mặc định không bật credential fixture. Preview auth tách khỏi main app.

Tại mốc T001–T018, MVP chỉ nhận benchmark development với profile fixture tin cậy; gate/CLI regression được bổ sung ở đợt T019–T023 nêu trên. Sharing/quality F04 bắt đầu T024; production judge/provider và UI có task riêng. Benchmark tiếp tục trả regression/valid_until null và eligible_for_production false. Live execution chưa được expose.

Report lưu frozen snapshot/config/settings/price versions và case result giữ model revision, rubric/source, price hash. Bảo vệ dữ liệu fixture gồm mask email/key/credential và giới hạn response artifact; policy dữ liệu/provider thật vẫn cần D07 và F01. Các ngưỡng fixture không được áp dụng thành tiêu chí production.

## T044 · Cổng F03 và hai vai trò dashboard ngày 30/11/2026

| Nguồn | Kết quả | Còn chờ |
| --- | --- | --- |
| Live dev, chỉ đọc | F03 đọc được v18 PASS, hết hạn 11:31:29 ngày 07/12/2026 (UTC+7). Bằng chứng v15 bị chặn dưới fingerprint v18 với 409 `SNAPSHOT_MISMATCH`. Active vẫn là v15. | Admin xác nhận v18 trên Policies. Sau khi Admin báo, đối chiếu audit và trace của một request tổng hợp. |
| PostgreSQL fixture | Ba lần đổi policy A → B → A, cả ba trace Playground khớp phiên bản. Bốn ca không đủ điều kiện bị chặn 409, giữ B active. Admin và Engineer trong scope thấy cùng ba request, Engineer ngoài scope nhận 404 khi truy cập app và trace. | Phiên hai vai trò và đối chiếu F04 Quality trên stack live. |

Fixture dùng tập `team_synthetic / heldout_fixture_v1`, 4 cặp ca mỗi lượt, provider giả lập, 0 USD chi phí provider thật. Định dạng báo cáo live phục vụ kiểm tra thao tác thật của màn Policies. Không mở lại tập held-out PhungAPP và không tạo bằng chứng live mới trong đợt này. [Biên bản, run ID, audit ID, request ID và ảnh](../../docs/g1/acceptance.md#luồng-3--benchmark-cổng-hồi-quy-và-policy)
