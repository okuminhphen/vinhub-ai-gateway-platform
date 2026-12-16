# Research — F01 định tuyến prompt

Các quyết định dưới đây áp dụng cho lát cắt nghiệm thu tại chỗ. Căn cứ là [spec F01](spec.md), [AIP-01](../001-aip-01-gateway/spec.md), [spec kỹ thuật](../../docs/team-spec.md) và hành vi của mã hiện tại.

## R01 — Điểm vào và phạm vi ứng dụng

**Quyết định** — Cung cấp dịch vụ Python bất đồng bộ trong tầng services. Bên gọi nội bộ truyền danh tính đã xác thực từ phía server và ID ứng dụng. Dịch vụ dùng cùng quy tắc phân quyền cho định tuyến và đọc trace. Bộ thử cấp danh tính, quyền, policy và kho trace trong bộ nhớ.

**Lý do** — Prototype chat chỉ nhận tin nhắn và mã phiên. Mã phiên không chứng minh quyền của ứng dụng. Hàm get_llm đang chọn model theo vai trò classify, generate hoặc judge, trong khi F01 chọn theo độ khó của prompt và policy ứng dụng. [Gateway hiện tại](../../src/gateway/api.py) · [Cascade tham khảo](../../src/evaluation/llm.py)

**Phương án đã cân nhắc** — Đổi get_llm cho cả graph sẽ ảnh hưởng reason, generate và eval. Thêm HTTP endpoint hoặc gắn F01 vào chat đòi hỏi hợp đồng xác thực và hợp đồng HTTP ngoài phạm vi spec. Kiểm thử tích hợp đi qua điểm vào dịch vụ để thực thi logic F01 và quan sát biên provider.

## R02 — Phân loại và chọn policy

**Quyết định** — Chụp policy sau khi xác nhận quyền rồi phân loại cục bộ một lần bằng rubric của spec. Thao tác trực tiếp có đầu vào rõ đi theo `easy`, vài bước xác định đi theo `medium`, còn so sánh đa tiêu chí hoặc cần cân nhắc đánh đổi đi theo `hard`. Khi thiếu ngữ cảnh hoặc không đủ căn cứ, dùng nhãn an toàn của policy. Giữ snapshot và nhãn đến hết request. Duyệt theo thứ tự đã cấu hình và kiểm tra điều kiện từng model.

**Lý do** — T01–T04 và T12 cần kết quả lặp lại được. Phân loại cục bộ giữ prompt trong dịch vụ trước bước kiểm tra egress. Fixture phân biệt ba nhãn dù P1 dùng chung thứ tự model cho `medium` và `hard`. P2 kiểm chứng đổi tuyến `easy`; P3 kiểm chứng thay đổi nhãn an toàn.

**Phương án đã cân nhắc** — Gọi model ngoài để phân loại tạo thêm một lượt xử lý dữ liệu và cần thêm ngân sách. Chấm điểm động hoặc chỉ dựa vào số ký tự của prompt không phản ánh thứ tự đã duyệt hoặc độ khó đã mô tả.

## R03 — Thứ tự, thời hạn và hạch toán chi phí

**Quyết định** — Thử tuần tự. Lấy deadline tuyệt đối từ đồng hồ đơn điệu ở đầu request. Dùng hạn chờ theo ứng viên làm mức thời gian cần để được phép bắt đầu. Sau chuẩn bị payload, kiểm tra lại ngay trước gửi. Đồng thời hạch toán đủ chi phí đã khai báo cho lượt khi bắt đầu gửi, kể cả timeout. Cả hai giới hạn chấp nhận đúng bằng phần còn lại khi thời gian còn dương. Chỉ timeout của lượt được phép chuyển sang ứng viên tiếp theo. Hết hạn request kết thúc toàn bộ xử lý.

**Lý do** — Giữ đúng thứ tự, tránh chi vượt ngân sách khi không biết chi phí thực của lượt timeout, và không cho một lượt dự phòng tiêu lại phần ngân sách đã dùng. Deadline luôn thắng kết quả đến đúng mốc hoặc sau mốc. Lượt đã đóng không thể sửa kết quả hoặc trace. Adapter phải kết thúc việc chờ khi tới deadline, kể cả khi provider chưa xác nhận hủy.

**Phương án đã cân nhắc** — Gọi song song làm thay đổi thứ tự và có thể chi cho nhiều model. Đếm số lượt hoặc đặt lại timeout của request sau mỗi lần lỗi làm mất giới hạn tổng. Chờ provider xác nhận hủy có thể làm quá hạn.

## R04 — Biên che PII và kiểm tra phản hồi

**Quyết định** — Áp dụng kiểm tra quyền gửi dữ liệu và che PII trên payload sắp gửi của từng lượt ngoài. Ở bộ thử, cấu hình nhận diện mẫu email tổng hợp và che bằng [EMAIL]. Khi kết quả xử lý không xác minh được, chặn gửi ra ngoài và chỉ xét model nội bộ được phép. Trước khi trả phản hồi, che PII và bí mật nhận diện được, hoặc chuyển sang lỗi công khai nếu nội dung không thể làm sạch. Trace và log chỉ chứa metadata được phép.

**Lý do** — Lượt dự phòng là một lần gửi mới, có provider, quyền và payload riêng. Bảo vệ phản hồi cần bao phủ cả trường hợp model nội bộ nhắc lại prompt. Guardrails hiện tại kiểm tra một số mẫu và có đường log chứa đoạn input trùng mẫu, nên cần biên xử lý riêng cho F01. [Nhận diện prompt injection hiện tại](../../src/guardrail/prompt_safety.py)

**Phương án đã cân nhắc** — Che một lần rồi bỏ kiểm tra ở fallback không chứng minh an toàn cho payload thực gửi. Chỉ kiểm tra trace cũng không chứng minh provider nhận được nội dung đã che. Mẫu nhận diện của bộ thử không xác định phạm vi PII hoặc quyền egress production, vốn do team chốt theo AIP-01.

## R05 — Kiểm thử tại biên provider

**Quyết định** — Dùng fixture pytest để gắn A1, A2 và B1 theo kịch bản và ghi lại thứ tự, thời điểm và payload thực nhận. Dùng đồng hồ và bộ chờ giả lập chung một trục thời gian. Test tích hợp chạy dịch vụ thật với phân loại, điều kiện policy, che PII và kiểm soát truy cập. Fixture chuẩn bị tình huống không thể che an toàn tại biên xử lý dữ liệu.

**Lý do** — Repo đã dùng injection cho reason và generate trong [fixture chung](../../tests/conftest.py). Dời vị trí giả lập xuống biên provider cho phép xác minh thời điểm gọi và nội dung thực nhận, gồm phản hồi đến muộn, mà các fixture graph đang che đi.

**Phương án đã cân nhắc** — Chờ bằng thời gian thật dễ dao động tại biên 39/40 ms. Giả lập toàn bộ router chỉ kiểm tra dữ liệu do test tự tạo. Test gọi mạng cần key và không kiểm soát được timeout hoặc dữ liệu phản hồi.

## R06 — So sánh rule, embedding và LLM routing

**Câu hỏi** — Cách gắn nhãn nào cho tỷ lệ chọn tuyến đạt cao nhất với chi phí và độ trễ thấp nhất, kể cả khi nhiều request đến cùng lúc.

**Cách đo** — Ba cách chạy qua cùng `PromptRouter` và policy nghiên cứu. `easy`/`medium` đi model rẻ. `hard`, confidence dưới 0,60 hoặc lỗi classifier đi model mạnh. Rule là rubric từ khóa. Embedding dùng OpenAI `text-embedding-3-small` với k láng giềng trên câu mẫu dev. LLM dùng `gpt-4o-mini` với prompt v1. Chất lượng tuyến lấy từ ma trận trả lời đã chấm của 48 ca xác nhận.

**Kết quả** — Lượt đo ngày 25/11/2026 dùng `gpt-4o-mini` với prompt v1 và ngưỡng 0,60. Cấu hình production hiện tại dùng GPT-5.4 nano, prompt v4 và ngưỡng 0,70. Embedding dùng vector 512 chiều và k = 7. Embedding và LLM chạy 3 lượt, lấy tỷ lệ đúng nhãn từ lượt đầu. Nhãn tham chiếu chưa được người kiểm tra lại. [Báo cáo](comparison-report.md) · [Biên bản lượt đo](validation.md#t024t027--so-sánh-ba-cách-định-tuyến)

**Dữ liệu chấm** — 259 câu, đưa vào repo ở commit `14b6e55`.

| Bộ | Số câu | easy / medium / hard | Nguồn và nhãn |
| --- | --- | --- | --- |
| A | 131 | 48 / 49 / 34 | `eval/datasets/routing_supplement/classifier.jsonl`, 13 lĩnh vực. Nhãn có sẵn trong file nguồn. |
| B | 80 | 38 / 10 / 32 | `eval/datasets/routing_pilot/*/test.jsonl`, câu tổng hợp từ 8 mẫu câu. Nhãn gắn theo mẫu câu. |
| C | 48 | 20 / 12 / 16 | `eval/handoff/evidence/pilot-cohort-48.json`: 30 câu pilot dev và 18 câu `answers.jsonl` có nhãn `difficulty_guess`. Câu trả lời đã chấm ở `pilot-fixed-matrix-48.json`. |

**Câu mẫu embedding** — Kho 636 câu gồm A, B, 320 câu pilot dev và 105 câu dev của `answers.jsonl`. Kiểm định chéo 5 phần: mọi câu cùng mẫu câu pilot hoặc cùng ca thuộc một phần; khi chấm một phần, câu mẫu lấy từ 4 phần còn lại và loại câu cùng nhóm hoặc trùng nội dung. Lần đo đầu không tách theo mẫu câu nên embedding đạt 80/80 ở B; kết quả đó đã bị thay.

| Chỉ số | Rule | Embedding | LLM |
| --- | --- | --- | --- |
| **Cả 259 câu: nhãn router dùng đúng** | **110 · 42%** | **103 · 40%** | **185 · 71%** |
| A: nhãn router dùng đúng / 131 (KTC 95%) | 48 · 37% (29–45%) | 57 · 44% (35–52%) | 118 · 90% (85–95%) |
| A: macro-F1 | 0,32 | 0,41 | 0,90 |
| A: không chắc, đi tuyến an toàn | 88 | 74 | 0 |
| A: câu `hard` xuống model rẻ / 34 | 7 | 2 | 0 |
| A: câu easy/medium lên model mạnh / 97 | 67 | 67 | 4 |
| B: nhãn đúng / 80 | 38 · 48% | 29 · 36% | 33 · 41% |
| B: câu `hard` xuống model rẻ / 32 | 4 | 6 | 26 |
| C: nhãn đúng / 48 | 24 · 50% | 17 · 35% | 34 · 71% |
| C: model được chọn trả lời đạt / 48 | 40 | 41 | 41 |
| C: chọn đúng model rẻ nhất vẫn đạt / 43 | 18 | 19 | 34 |
| C: tổng phí trả lời và gắn nhãn | 0,0381 USD | 0,0354 USD | 0,0389 USD |
| C: tiết kiệm so với luôn dùng model mạnh | 24% | 30% | 23% |
| Phí gắn nhãn / 1.000 request | 0 | 0,0014 USD | 0,075 USD |
| Gắn nhãn p50 / p95 / p99 | ~0 ms | 261 / 395 / 722 ms | 897 / 1.173 / 1.775 ms |
| Gắn nhãn chiếm thời gian request, C | 0% | 21% | 45% |
| 100 request đồng thời: p50, thông lượng | 6 ms, ~9.500 req/s | 1.173 ms, 73 req/s | 1.228 ms, 31 req/s |
| Cùng nhãn ở cả 3 lượt | — | 259/259 | 228/259 |

Trên bộ C, luôn dùng model rẻ đạt 38 câu với 0,0115 USD, luôn dùng model mạnh đạt 42 câu với 0,0504 USD, oracle 43 câu. McNemar: LLM hơn Rule và Embedding về nhãn ở A (p < 0,001) và C (p = 0,041 và 0,0015). Không cặp nào khác biệt có ý nghĩa ở B và ở chất lượng câu trả lời bộ C (p = 1,0). Bài tải không gặp 429; LLM có 1–2 trên 300 request vượt hạn 4 giây ở mức 25 trở lên.

**Nhận xét**

- LLM gắn nhãn tốt nhất trên dữ liệu độc lập và gần như không gửi thừa lên model mạnh ở bộ A. Ở bộ B, LLM gửi 26/32 câu `hard` theo nhãn mẫu câu xuống model rẻ; nhãn này dựa trên số tool cần gọi chứ không dựa trên câu chữ.
- Rule và Embedding hiếm khi gửi thiếu nhưng gửi thừa 47–69% câu easy/medium lên model mạnh, vì nhiều câu không chắc đi tuyến an toàn.
- Ba cách cho chất lượng câu trả lời ngang nhau trên 48 câu. Tổng phí của LLM không thấp hơn dù chỉ gửi 11/48 câu lên model mạnh, vì 11 câu đó là câu khó có câu trả lời dài và bước gắn nhãn tốn khoảng 50 lần embedding.
- Trong lượt đo này, LLM không báo confidence dưới 0,60. LLM đổi nhãn ở 31/259 câu giữa các lượt dù temperature 0.
- Thông lượng embedding dừng quanh 70 req/s vì phép so với 636 câu mẫu chạy trong event loop bằng Python thuần.

**Đề xuất** — Giữ LLM classifier làm mặc định. Chưa dùng Embedding thay thế. Bước tiếp: có người rà nhãn bộ B và C, đo trên bộ lớn hơn, hiệu chỉnh ngưỡng confidence của LLM, và xem lại vì sao nhãn LLM đổi giữa các lượt.

**Giới hạn** — Chất lượng câu trả lời chỉ đo trên 48 câu bằng bảng đã chấm, không gọi lại qua Gateway. Thời gian cả request là ước tính từ thời gian gắn nhãn cộng thời gian trả lời trong bảng. Bài tải dùng generator giả lập và một tài khoản OpenAI tại một thời điểm.
