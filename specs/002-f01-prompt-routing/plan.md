# Implementation Plan — F01 định tuyến prompt và fallback khi timeout

**Branch**: develop | **Date**: 2026-11-15 | **Spec**: [F01](spec.md)

**Input** — Phân loại `easy`, `medium`, `hard`, chọn model theo policy và fallback khi timeout. Nghiệm thu thứ tự gọi, ngân sách request và che PII tại từng lượt với provider giả lập.

Plan và `tasks.md` hiện tại dành cho mốc router giả lập. [Nghiệm thu tích hợp G1](spec.md#nghiệm-thu-tích-hợp-g1) cần các công việc tích hợp riêng.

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

## Complexity Tracking

Các bước trên nằm trong kiến trúc backend hiện có và đáp ứng các nguyên tắc dự án.
