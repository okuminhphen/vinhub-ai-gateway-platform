# Implementation Plan — F01 định tuyến prompt và fallback khi timeout

**Branch**: develop | **Date**: 2026-11-15 | **Spec**: [F01](spec.md)

**Input** — Phân loại `easy`, `medium`, `hard`, chọn model theo policy và fallback khi timeout. Nghiệm thu thứ tự gọi, ngân sách request và che PII tại từng lượt với provider giả lập.

Phần đầu ghi lại thiết kế router giả lập. [Demo local với một model thật](#demo-local-với-một-model-thật) mô tả bước T022. Các tiêu chí tích hợp đầy đủ nằm ở [nghiệm thu G1](spec.md#nghiệm-thu-tích-hợp-g1) và task T023.

## Summary

Triển khai dịch vụ định tuyến bất đồng bộ trong tầng services. Dịch vụ xác nhận quyền ứng dụng, chốt phiên bản policy, phân loại prompt cục bộ và duyệt model theo tuyến của nhãn. Nếu kết quả phân loại không chắc chắn, dùng nhãn an toàn trong snapshot policy. Trước mỗi lượt, kiểm tra điều kiện policy, chi phí và thời gian còn lại. Mọi payload gửi ra ngoài đi qua kiểm tra quyền gửi và che PII ngay tại lượt gọi. Dùng đồng hồ giả lập và ba model có kịch bản để kiểm tra các nhánh, kể cả timeout và phản hồi muộn.

Prototype hiện chọn model theo vai trò của tác vụ agent và dùng mã phiên cho chat. `002` có điểm gọi Python riêng với ngữ cảnh ứng dụng đã xác thực. Gateway API, Small LLM classifier, LiteLLM và tích hợp Playground/Trace nằm trong phần tích hợp tiếp theo. [Đối chiếu PRD](spec.md#đối-chiếu-yêu-cầu-f01-trong-g1) · [Căn cứ thiết kế](research.md)

## Technical Context

| Mục | Quyết định |
| --- | --- |
| Language/Version | Python 3.11 theo CI. Môi trường cục bộ hiện dùng Python 3.12. |
| Primary Dependencies | Kiểu dữ liệu Python và điều phối bất đồng bộ trong thư viện chuẩn. Dùng pytest và pytest-asyncio hiện có. |
| Storage | Policy, quyền ứng dụng và trace dùng fixture trong bộ nhớ cho lát cắt nghiệm thu. Mỗi request giữ snapshot policy và ngân sách riêng. |
| Testing | Unit test cho phân loại, điều kiện policy, ngân sách, redaction và quyền. Integration test gọi dịch vụ thật với đồng hồ và provider giả lập. |
| Target Platform | Windows cục bộ và Linux CI. Bộ thử chạy offline với dependencies đã cài. |
| Project Type | Dịch vụ Python trong backend hiện có. |
| Performance Goals | T05 hoàn tất trong tối đa 350 ms giả lập. Các ca khác tuân hạn toàn request theo fixture. |
| Constraints | Timeout là tín hiệu kích hoạt fallback. Chi phí lượt timeout vẫn tính. Quyền gửi, che PII và điều kiện ngân sách được kiểm tra trước mỗi lượt. |
| Scale/Scope | Ba nhãn `easy`, `medium`, `hard`, ba model giả lập và policy thử P1/P2/P3. P2 đổi tuyến `easy`. P3 dùng tuyến an toàn `medium` có model ưu tiên khác tuyến `hard`. Các mốc thử được thiết lập theo spec F01. |

## Constitution Check

Đạt trước nghiên cứu và sau khi đối chiếu thiết kế Phase 1.

| Nguyên tắc | Cách đáp ứng |
| --- | --- |
| I. Spec dẫn dắt thay đổi | Kịch bản T01–T12 và các ca biên truy vết tới FR và SC. [Spec](spec.md) · [Kiểm thử](quickstart.md) |
| II. Trách nhiệm giữa FE, BE và AI | Dịch vụ xử lý riêng quyết định định tuyến và biên provider. Chat và HITL tiếp tục dùng hợp đồng của prototype. [Hợp đồng dịch vụ](contracts/f01-routing.md) |
| III. Duyệt hành động rủi ro | Dùng policy thử nội bộ cho nghiệm thu. Áp dụng policy production vẫn yêu cầu hồi quy trên dữ liệu held-out và duyệt đúng phiên bản theo AIP-01. |
| IV. Dữ liệu thử | Test bằng pytest với provider giả lập ở biên gửi, clock điều khiển được và dữ liệu tổng hợp. Chạy cả bộ hồi quy backend sau triển khai. [Kiểm thử](quickstart.md) |
| V. Cấu hình và dữ liệu vận hành | Tách quyền theo ứng dụng, chỉ ghi metadata đã cho phép, chặn egress khi không che an toàn và bảo vệ phản hồi cuối. [Hợp đồng dịch vụ](contracts/f01-routing.md) |

## Project Structure

### Documentation (this feature)

~~~text
specs/002-f01-prompt-routing/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/
│   └── f01-routing.md
└── quickstart.md
~~~

### Source Code (repository root)

~~~text
src/
├── models/
│   └── routing.py                            # Dữ liệu request, policy và trace
└── services/
    └── prompt_routing.py                     # Điểm gọi F01 và điều phối lượt thử
tests/
├── conftest.py                               # Fixture quyền, policy, clock và provider
└── test_services/
    ├── test_prompt_routing.py                # Unit test điều kiện và phân loại
    └── test_prompt_routing_integration.py    # Kiểm tra dịch vụ tại biên provider
~~~

**Structure Decision**: Dùng các thư mục backend sẵn có. Điểm gọi F01 nhận dependency để dùng provider giả lập và nguồn quyền, policy thử, theo mẫu injection mà fixture graph hiện có sử dụng.

## Implementation Sequence

1. Chốt kiểu dữ liệu và hợp đồng điểm vào. Dựng fixture quyền ứng dụng, danh mục, policy P1/P2/P3 và provider ghi lượt nhận. Kiểm tra phạm vi truy cập, phân loại, tuyến an toàn theo policy và lựa chọn model ban đầu với T01–T04, T11 và T12.
2. Thêm vòng thử tuần tự và ngân sách. Tách hạn mỗi lượt khỏi thời hạn tuyệt đối của request. Kiểm thử timeout, loại ứng viên, chi phí đã dùng, mốc 39/40 ms, danh sách trống hoặc trùng, và một kết quả duy nhất khi phản hồi muộn. Dùng T05–T08 và các ca biên.
3. Hoàn thiện kiểm tra egress ở từng lần gửi, lọc phản hồi và trace theo quyền. Kiểm tra payload thực nhận ở A1 và B1, chặn B1 khi chính lượt fallback không che an toàn, và kiểm tra nhánh nội bộ với T09–T11.
4. Chạy suite theo quickstart và đối chiếu SC-001–SC-003. Khi bàn giao implementation, ghi kết quả suite đầy đủ và điều kiện production cần team chốt. [Quickstart](quickstart.md)

## Demo local với một model thật

Mục tiêu T022 là chạy một lượt thật từ Playground và đọc đúng trace F04 trong PostgreSQL. Dùng tài khoản Admin và Engineer tạo qua CLI `src.manage_user` của F02. Engineer tạo app IT Helpdesk; cấu hình thử F03 cấp model và policy cho đúng ID app đó. [Quickstart F02](../003-f02-application-integration/quickstart.md#chạy-với-postgresql) · [F03 T010](../004-f03-model-routing-policy/tasks.md#phase-4--us2-tạo-và-kiểm-tra-policy-p1)

| Hạng mục | Cấu hình khởi đầu cho demo |
| --- | --- |
| Phạm vi | Bật rõ ràng trong backend local với `APP_ENV=development`, giới hạn đúng một app. Quyền egress, key và quota phải được xác nhận trước lượt thử thật. |
| Provider | OpenAI `gpt-5-nano`. Adapter nhận `OPENAI_API_KEY` từ môi trường backend. DB lưu `secret_ref`. |
| Policy thử | Ba nhãn `easy`, `medium`, `hard` cùng trỏ về model thử. Mỗi request có tối đa một lượt dispatch, kể cả khi SDK hỗ trợ retry. Khi quá hạn, Gateway trả lỗi kèm request ID. |
| Thời hạn và token | Mặc định đề xuất 15 giây cho lượt gọi và 20 giây cho routing. Giới hạn 2.048 token input và 256 token output cho một request thử. Cấu hình các giới hạn này ở backend. |
| Chi phí | Trần server mặc định `0.10` USD/request theo quyết định ngày 08/12/2026. Routing policy có thể đặt mức thấp hơn. Kiểm tra trước dispatch bằng giới hạn token và giá đã xác nhận cho model thử. Trace hiển thị chi phí khi có đủ usage và giá hợp lệ. Lịch sử giá và ghim giá vào từng lượt thuộc F04 T027. |

1. **F02 T023.** Dùng CLI hiện có để tạo hai vai trò trong PostgreSQL. Xác nhận Engineer quản lý được app thử theo quyền.
2. **F03 T010.** Nạp provider, model, giá và policy version cho app thử bằng thao tác có thể chạy lặp. Dùng dữ liệu từ các bảng nền đã có để bảo đảm khóa ngoại của `requests` và `request_attempts`. Nguồn policy thử chỉ phục vụ local và giữ snapshot ổn định trong mỗi request.
3. **F01 T022.** Khởi tạo cùng một `Gateway` cho Playground và Gateway API, nối adapter thật với kho trace PostgreSQL. Thực hiện che PII và kiểm tra egress tại biên dispatch. Dùng prompt tổng hợp khi gọi thử.
4. **F02 T024 cùng F04.** Engineer gửi prompt trong Playground, nhận phản hồi thật và mở đúng trace theo request ID. Gọi Gateway API bằng key hợp lệ, rồi xác minh key đã thu hồi và app ngoài quyền bị chặn trước dispatch. Test tự động dùng provider giả lập để kiểm tra cả thành công, timeout và ứng xử khi thiếu cấu hình.

T022 giữ bộ phân loại cục bộ cho mốc một model. T023 mở rộng sang classifier có `task_type` và `confidence`, policy active và nhiều provider. Luồng đổi hoặc khôi phục policy production vẫn yêu cầu hồi quy held-out F05 và xác nhận Admin.

## Fallback Gemini trong demo local

Giữ OpenAI `gpt-5-nano` làm model chính và nối Gemini `gemini-3.5-flash-lite` làm dự phòng khi model chính timeout. Snapshot hai model của F03 chỉ dùng cho app demo đã cấu hình. Áp dụng kiểm tra quyền egress và che PII trước từng lần dispatch. Khi bật hai provider, mỗi lượt nhận tối đa 40% thời hạn request, trong giới hạn attempt đã cấu hình. Gateway kiểm tra ngân sách đủ cho cả hai lượt trước khi nạp snapshot.

Kiểm chứng qua Playground, mô phỏng timeout ở biên HTTP OpenAI và nhận Gemini response fixture có usage. F04 lưu cả hai attempt dưới một request ID. Mốc T023 tiếp tục theo tiêu chí nghiệm thu G1. [Quickstart fallback Gemini](quickstart.md#fallback-gemini-local)

## Complexity Tracking

Các bước trên nằm trong kiến trúc backend hiện có và đáp ứng các nguyên tắc dự án.

## T023 — Snapshot active và LiteLLM

Gateway PostgreSQL đọc snapshot active của F03 một lần sau kiểm tra quyền app. Metadata catalog chỉ được đọc cho các model tham chiếu và phải khớp `catalog_revision` khi tính cùng lịch giá đã ghim. Router ghim policy, binding provider và giá cho cả request. Với classifier thiếu tín hiệu, dùng `default/<uncertain_difficulty>` trong policy active. Local demo giữ cấu hình riêng và rubric dự phòng hiện có. [Hợp đồng F03](../004-f03-model-routing-policy/contracts/integration.md)

LiteLLM dispatch model OpenAI và Gemini qua các endpoint chính thức đã ghép đúng tham chiếu key backend. Giới hạn token dựa trên kích thước payload, context limit, giới hạn output của catalog và thời hạn/chi phí còn lại. Giá và usage của các lượt generation dùng bảng giá đã ghim. Chi phí classifier được dự trữ trong ngân sách F01 nhưng chưa tách thành attempt trong trace F04.

Hợp đồng F03 hỗ trợ thứ tự fallback và xử lý khi hết tuyến. Ở mốc T023 chỉ timeout được fallback. Cổng activate/rollback tiếp tục dùng F05 và xác nhận Admin.

## F01-07 — Fallback theo loại lỗi

Policy F03 thêm `fallback_on` trong `snapshot_config` JSONB, không cần migration. `litellm_provider.classify_error` quy ngoại lệ về loại lỗi công khai và ném `ProviderTimeoutError` hoặc `ProviderCallError` (giữ `status_code` cho công cụ eval). Router chỉ xét model tiếp theo khi loại lỗi của lượt nằm trong `fallback_on`; vòng chọn ứng viên giữ nguyên kiểm tra ngân sách, deadline, egress và che PII. Gateway ghi mã lỗi từng lượt vào trace F04. [Bảng loại lỗi](spec.md#f01-07--fallback-theo-loại-lỗi)
