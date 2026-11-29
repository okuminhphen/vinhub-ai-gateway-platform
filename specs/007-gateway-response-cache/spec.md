# Feature Specification: Cache phản hồi của Gateway

**Feature Branch**: `feature/f01-response-cache`

**Created**: 2026-11-29

**Status**: Đã duyệt 29/11/2026 · Đang triển khai

**Input**: Cache phản hồi theo ứng dụng cho Gateway API và Playground; key gồm phiên bản policy, fingerprint runtime và nội dung đã che PII; có TTL; không cache khi có PII hoặc lỗi; trace ghi cache hit và chi phí 0; cấu hình cache nằm trong fingerprint của cổng hồi quy.

Ứng dụng nội bộ thường gửi lại cùng một câu hỏi. Mỗi lần gửi lại, Gateway gọi classifier và model, tốn chi phí và thời gian cho một câu trả lời đã có. Tính năng này cho phép Gateway trả lại phản hồi đã lưu khi request mới trùng khớp hoàn toàn và vẫn đủ điều kiện theo cấu hình đang áp dụng. Spec liên quan F01, F03, F04 và F05. [PRD G1](../../docs/g1/PRD.md) · [Spec F01](../002-f01-prompt-routing/spec.md) · [Spec F04](../005-f04-observability-monitoring/spec.md)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Nhận lại phản hồi cho request trùng (Priority: P1)

AI Engineer gửi từ ứng dụng đã bật cache một request giống hệt request thành công trước đó. Gateway trả lại phản hồi đã lưu, không gọi provider, và vẫn cấp mã request mới.

**Why this priority**: Đây là giá trị chính của tính năng: giảm chi phí và độ trễ cho request lặp.

**Independent Test**: Dùng provider giả lập đếm lượt gọi. Gửi một request hai lần trong thời hạn lưu và so sánh nội dung, số lượt gọi và metadata.

**Acceptance Scenarios**:

1. **Given** app đã bật cache và chưa có mục lưu, **When** gửi request hợp lệ thành công, **Then** Gateway gọi provider như thường, đánh dấu `miss` và lưu phản hồi.
2. **Given** mục lưu còn hạn, **When** cùng app gửi lại request giống hệt, **Then** Gateway trả cùng nội dung, đánh dấu `hit`, không gọi classifier hay model, và response có mã request mới.
3. **Given** mục lưu đã quá TTL, **When** gửi lại, **Then** Gateway xử lý như `miss`.
4. **Given** hai app khác nhau gửi cùng nội dung, **When** app thứ hai gửi sau app thứ nhất, **Then** app thứ hai không nhận mục lưu của app thứ nhất.
5. **Given** request khác một ký tự, khác vai trò hoặc thứ tự message, khác `model` hoặc khác `temperature`, **When** gửi, **Then** Gateway xử lý như `miss`.

---

### User Story 2 - Giữ an toàn dữ liệu và quyền khi dùng cache (Priority: P1)

Việc trả phản hồi đã lưu không được làm yếu các kiểm tra mà một lượt gọi thật phải qua: xác thực key, quyền ứng dụng, giới hạn tần suất, quyền gửi dữ liệu ra ngoài, che PII và lọc phản hồi.

**Why this priority**: Cache lưu nội dung phản hồi, là loại dữ liệu mà PRD chỉ cho lưu khi chính sách cho phép và đã xử lý dữ liệu nhạy cảm. Sai ở đây gây lộ dữ liệu.

**Independent Test**: Gửi prompt có PII tổng hợp, ép lỗi bộ che, thu hồi key và tắt quyền egress giữa hai request; kiểm tra kho cache và lượt gọi provider.

**Acceptance Scenarios**:

1. **Given** bất kỳ message nào chứa PII hoặc bí mật mà bộ che nhận diện, **When** gửi request, **Then** Gateway không đọc và không ghi cache, đánh dấu `bypass` với lý do `pii`, và vẫn che PII trước khi gọi provider ngoài.
2. **Given** phản hồi của provider chứa dữ liệu bị bộ lọc che, **When** request hoàn tất, **Then** phản hồi đó không được lưu.
3. **Given** request kết thúc bằng lỗi, timeout, hủy, phản hồi rỗng hoặc `finish_reason` khác `stop`, **When** request hoàn tất, **Then** không có mục nào được lưu.
4. **Given** key đã bị thu hồi, app bị tắt, app mất quyền egress hoặc vượt giới hạn tần suất, **When** gửi request trùng với mục lưu, **Then** request bị từ chối như khi không có cache và không nhận nội dung đã lưu.
5. **Given** kho cache không trả lời, **When** gửi request, **Then** Gateway xử lý như `bypass` và phục vụ bằng lượt gọi thật.

---

### User Story 3 - Không dùng lại phản hồi của cấu hình cũ (Priority: P1)

Platform Admin đổi policy, cấu hình runtime hoặc quy tắc an toàn. Phản hồi tạo bởi cấu hình cũ không được trả cho request chạy theo cấu hình mới, và việc bật hoặc đổi cache cũng phải qua cổng hồi quy.

**Why this priority**: AIP-01 yêu cầu mọi thay đổi ảnh hưởng production có bằng chứng hồi quy cho đúng cấu hình.

**Independent Test**: Lưu một mục, rồi lần lượt kích hoạt policy khác, đổi cấu hình F01, đổi quy tắc an toàn và đổi TTL; kiểm tra kết quả `miss` và trạng thái bằng chứng.

**Acceptance Scenarios**:

1. **Given** mục lưu thuộc policy version A, **When** Admin kích hoạt version B, **Then** request mới không nhận mục của A.
2. **Given** fingerprint runtime đổi do cấu hình, prompt classifier, quy tắc an toàn hoặc cấu hình cache, **When** gửi request trùng, **Then** kết quả là `miss`.
3. **Given** bằng chứng hồi quy được tạo khi cache tắt, **When** bật cache hoặc đổi TTL rồi kích hoạt bằng bằng chứng đó, **Then** cổng hồi quy từ chối vì fingerprint lệch.
4. **Given** model đã tạo phản hồi bị tắt hoặc không còn trong tuyến gọi được của app, **When** gửi request trùng, **Then** kết quả là `miss`.

---

### User Story 4 - Thấy cache hit trong trace và số liệu (Priority: P2)

AI Engineer và Platform Admin phân biệt được request lấy từ cache với request gọi provider, để chi phí và độ trễ không bị hiểu sai.

**Why this priority**: Cần để đo lợi ích và để truy nguyên một câu trả lời, nhưng không chặn việc phục vụ request.

**Independent Test**: Tạo một `miss` và một `hit`, rồi đối chiếu response, lịch sử, trace và metrics theo hai vai trò.

**Acceptance Scenarios**:

1. **Given** một cache hit, **When** mở trace, **Then** trace ghi `cache=hit`, chi phí 0, không có lượt gọi model, policy version và mã request đã tạo mục lưu.
2. **Given** cửa sổ có cả hit và miss, **When** xem metrics, **Then** thấy tỷ lệ cache hit; tổng chi phí không tính lại chi phí của lượt đã tạo mục lưu.
3. **Given** Engineer không có quyền trên app, **When** đọc trace cache hit, **Then** bị từ chối như trace thường.

### Edge Cases

- Hai request giống nhau đến cùng lúc khi chưa có mục lưu: cả hai được gọi provider, lượt ghi sau thay lượt trước; không request nào phải chờ request kia.
- Mục lưu hỏng, không đọc được hoặc sai định dạng: coi là `miss` và xoá mục đó.
- Policy đổi trong lúc một request đang xử lý: request ghi mục lưu theo snapshot đã chốt, nên request mới không đọc được mục này.
- Rollback về một phiên bản đã từng chạy trong thời hạn TTL: xem câu hỏi Q6.
- Request qua Playground dùng bản nháp (preview), lượt đánh giá F05 và lượt gọi thử catalog: luôn `bypass`.
- Request có tín hiệu `prompt_injection`: `bypass`.

## Requirements *(mandatory)*

### Functional Requirements

**Phạm vi và điều kiện**

- **FR-001**: Cache MUST tắt theo mặc định. Chỉ app được bật rõ ràng theo quyết định của nhóm mới đọc và ghi cache.
- **FR-002**: Gateway MUST hoàn tất xác thực key, kiểm tra app đang hoạt động, giới hạn tần suất, chọn policy snapshot và quyền egress trước khi đọc cache. Cache hit vẫn tính vào giới hạn tần suất.
- **FR-003**: Gateway API và Playground MUST dùng chung hành vi cache trong luồng F01. Lượt đánh giá F05, preview bản nháp và gọi thử catalog MUST NOT đọc hoặc ghi cache.
- **FR-004**: Việc tra cache MUST diễn ra trước classifier, để cache hit không tạo lượt gửi ra ngoài nào.

**Key**

- **FR-005**: Mỗi mục lưu MUST thuộc đúng một app. Key MUST được dẫn xuất từ: ID ứng dụng, policy version, fingerprint runtime, `model` được yêu cầu, `temperature` và toàn bộ message (vai trò, thứ tự, nội dung) sau bước che PII.
- **FR-006**: Key MUST NOT chứa nội dung đọc được. Dùng hàm băm có khoá bí mật phía server, để người đọc được kho cache không thể dò lại prompt bằng cách thử.
- **FR-007**: So khớp MUST là khớp chính xác. Cache theo độ giống ngữ nghĩa nằm ngoài phạm vi.

**Không được cache**

- **FR-008**: Gateway MUST NOT đọc hoặc ghi cache khi bộ che nhận diện PII hoặc bí mật ở bất kỳ message nào, kể cả message `system` và `assistant`. Nhờ vậy hai request chỉ khác dữ liệu cá nhân không thể dùng chung mục lưu dù bản đã che giống nhau.
- **FR-009**: Gateway MUST NOT lưu phản hồi khi request không thành công, phản hồi rỗng, `finish_reason` khác `stop`, hoặc bộ lọc phản hồi đã phải che nội dung.
- **FR-010**: Gateway MUST NOT đọc hoặc ghi cache khi request có tín hiệu an toàn.
- **FR-011**: Lỗi của kho cache MUST NOT làm request thất bại.

**Hết hạn và vô hiệu**

- **FR-012**: Mỗi mục lưu MUST có TTL hữu hạn cấu hình được và tự hết hạn. TTL tính từ lúc ghi; lượt đọc không gia hạn.
- **FR-013**: Kích thước một mục và tổng dung lượng mỗi app MUST có giới hạn.
- **FR-014**: Platform Admin MUST xoá được toàn bộ mục lưu của một app. Thao tác được ghi audit.
- **FR-015**: Trước khi trả cache hit, Gateway MUST xác nhận model đã tạo phản hồi vẫn gọi được cho app theo snapshot hiện tại.

**Cổng hồi quy**

- **FR-016**: Theo Q1, cấu hình cache theo app (bật/tắt, TTL, loại dữ liệu) MUST nằm trong **config_hash** của snapshot F03. Quy tắc loại trừ, phiên bản quy tắc và thiết lập runtime có ảnh hưởng hành vi MUST nằm trong fingerprint runtime mà cổng hồi quy so sánh. Đổi cấu hình liên quan MUST làm bằng chứng cũ hết khớp.
- **FR-017**: Lượt hồi quy MUST đo chất lượng, chi phí và độ trễ của đường gọi thật. Bằng chứng gắn với cấu hình cache của ứng viên qua **config_hash** và phiên bản snapshot bất biến, từ đó tra được cấu hình đầy đủ.

**Trace và hiển thị**

- **FR-018**: Mỗi request MUST ghi trạng thái cache `hit`, `miss` hoặc `bypass`, kèm lý do bỏ qua. Response MUST nêu trạng thái này trong metadata của Gateway.
- **FR-019**: Trace của cache hit MUST có mã request riêng, chi phí 0, không có lượt gọi model, độ trễ đo được, policy version, model đã tạo phản hồi và mã request nguồn.
- **FR-020**: Metrics MUST tách được số cache hit. Chi phí tiết kiệm, nếu hiển thị, MUST được gắn nhãn ước tính và không cộng vào chi phí thực.
- **FR-021**: Trace, log và audit MUST NOT chứa nội dung phản hồi, prompt hoặc key cache đầy đủ.

### Key Entities *(include if feature involves data)*

- **Mục cache**: Thuộc một app. Gồm phản hồi đã qua bộ lọc, `finish_reason`, model đã tạo phản hồi, kết quả phân loại, mã request nguồn, thời điểm ghi và hạn.
- **Cấu hình cache**: Trạng thái bật theo app, TTL, giới hạn kích thước và phiên bản quy tắc loại trừ. Là một phần của cấu hình được hồi quy.
- **Trạng thái cache của request**: `hit`, `miss` hoặc `bypass` cùng lý do, lưu trong trace F04.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Với bộ thử gửi lại cùng request trong TTL ở app đã bật cache, 100% lượt lặp trả đúng nội dung đã lưu với 0 lượt gọi classifier và model.
- **SC-002**: Với bộ mẫu PII đã gắn nhãn, 0 mục lưu được tạo hoặc đọc, và 0 giá trị PII gốc xuất hiện trong kho cache.
- **SC-003**: 0 trường hợp trả mục lưu chéo app, sau khi đổi policy version hoặc fingerprint, sau khi hết TTL, hoặc cho request bị từ chối quyền.
- **SC-004**: 100% cache hit đối chiếu được giữa response, lịch sử và trace với chi phí 0 và mã request nguồn.
- **SC-005**: Khi kho cache ngừng hoạt động, tỷ lệ request thành công không giảm so với khi tắt cache trong cùng bộ thử.
- **SC-006**: Trên bộ thử Q9 bên dưới, P95 đầu cuối của hit ≤ **180 ms** và tổng chi phí sinh phản hồi theo trace giảm ≥ **85%** so với lượt bypass cùng đầu vào. Hai ngưỡng chỉ áp dụng cho bộ thử này.

## Kiểm chứng Q9

- Dùng Gateway HTTP, PostgreSQL và Redis 7.4 cục bộ. Classifier và model giả lập. Model giả lập chờ 25 ms và trả usage cố định. Mỗi nhánh gửi cùng 100 request tuần tự trên 10 đầu vào, mỗi đầu vào lặp 10 lần trong TTL 300 giây. Nhánh đối chứng dùng header bỏ qua cache. Đo từ trước khi gửi HTTP đến khi nhận đủ response.
- Lượt thăm dò ngày 29/11/2026 cho P95 hit 136,57 ms, miss 160,48 ms và bypass 156,32 ms. Chi phí sinh phản hồi theo trace giảm 90%, từ 0,0100 xuống 0,0010 USD theo đơn giá giả lập. Dùng kết quả thăm dò để đặt ngưỡng 180 ms và 85% trước lượt kiểm chứng lại.
- Lượt kiểm chứng sau khi đặt ngưỡng đạt cả hai mục tiêu. P95 đo được là 132,91 ms (hit), 167,45 ms (miss) và 172,15 ms (bypass). 90/90 lượt lặp trả đúng phản hồi và mã trace nguồn. 10 lượt miss gọi classifier và model, so với 100 lượt trong đối chứng. Chi phí sinh phản hồi giảm 90% (0,0100 → 0,0010 USD). Chưa đo trên đường mạng production hoặc với provider thật.
- Chạy **test_response_cache_q9_benchmark** trong **tests/postgres/test_active_policy_gateway.py** với **P135_TEST_F01_CACHE_BENCHMARK=1**, **P135_TEST_REDIS_URL** và **P135_TEST_POSTGRES_URL** trỏ tới kho kiểm thử. Đo cả 100 lượt đối chứng và 100 lượt có cache. Chi phí chỉ tính model sinh phản hồi trong trace F04. Kết quả áp dụng cho dữ liệu tổng hợp và môi trường cục bộ.
- Khi vận hành, kho yêu cầu Redis ≥ 7.4 để hết hạn từng mục. Mỗi mục mã hóa tối đa 64 KiB, tối đa 128 mục mỗi app (8 MiB nội dung mã hóa). Khi đã đầy, Gateway tiếp tục phục vụ các mục hiện có và bỏ ghi mới cho đến lúc có chỗ. Xóa theo app cũng ngăn lượt miss đang gọi model ghi lại vào vùng vừa xóa.

## Assumptions

- Gateway tiếp tục là non-streaming. Cache cho streaming nằm ngoài phạm vi.
- Redis trong **infrastructure.yml** dùng chung giữa các tiến trình. Kho trong bộ nhớ chỉ dùng trong test.
- Quy tắc che PII dùng chung với F01; cache không định nghĩa bộ nhận diện riêng. Bộ che theo mẫu không phát hiện mọi dữ liệu cá nhân, nên việc bật cache cho một app cần xác nhận loại dữ liệu của app đó.
- Trace cache hit cần mở rộng schema F04 bằng migration mới (số 009 trở đi) và thống nhất với chủ sở hữu F04.
- Fingerprint runtime tiếp tục là cơ chế của cổng hồi quy F05; người phụ trách F05 review phần đưa cấu hình cache vào bằng chứng.

## Quyết định đã chốt (29/11/2026)

| Mã | Câu hỏi | Quyết định | Người phụ trách |
| --- | --- | --- | --- |
| Q1 | Bật cache theo app ở đâu: biến môi trường, thiết lập app (F02) hay trường trong policy F03? | Trường trong policy, để thuộc `config_hash` và đi qua xác nhận của Admin. | F01 + F03 |
| Q2 | Lưu nội dung phản hồi trong cache có được chính sách dữ liệu cho phép không, với loại dữ liệu nào, có cần mã hoá khi lưu? | Chỉ bật cho app dữ liệu tổng hợp hoặc nội bộ không nhạy cảm; mã hoá nội dung bằng khoá server. | Tech Lead + F01 |
| Q3 | TTL mặc định và tối đa là bao nhiêu? Giới hạn kích thước mỗi mục và mỗi app? | TTL 5 phút, tối đa 24 giờ. | F01 + F03 |
| Q4 | Request có `temperature` lớn hơn 0 hoặc bỏ trống có được cache không? | Cache khi app đã bật, kể cả `temperature` lớn hơn 0 hoặc bỏ trống; tài liệu tích hợp ghi rõ câu trả lời sẽ lặp lại trong TTL. | F01 + F05 |
| Q5 | Phản hồi tạo bởi model dự phòng có được lưu không? | Không lưu, để chất lượng của lượt sự cố không kéo dài hết TTL. | F01 |
| Q6 | Sau rollback, mục lưu cũ của đúng phiên bản đó còn hạn có được dùng lại không? | Không: thêm mã lần kích hoạt vào key. | F03 |
| Q7 | Đổi giá hoặc catalog mà không đổi policy version có cần vô hiệu cache không? | FR-015 loại model không còn gọi được; đổi giá không vô hiệu. | F03 + F04 |
| Q8 | Cache hit tính vào latency p50/p95, success rate và cảnh báo ngân sách thế nào? | Tính vào số request; hiển thị latency tách theo hit và miss. | F04 |
| Q9 | Ngưỡng độ trễ cache hit và tỷ lệ tiết kiệm dùng để nghiệm thu? | Đo trên bộ thử trước, rồi ghi ngưỡng vào spec này trước khi nghiệm thu. | F04 + F05 |
| Q10 | Kho cache khi chạy nhiều tiến trình: chỉ Redis, hay cho phép bộ nhớ trong một tiến trình ở môi trường development? | Redis cho production; bộ nhớ chỉ cho test. | Tech Lead |
| Q11 | `usage` trong response của cache hit trả `null`, 0 hay usage gốc? Client nội bộ nào đang dựa vào trường này? | `usage=null`, usage gốc đọc qua trace nguồn. | F01 + F02 |
| Q12 | Client có được yêu cầu bỏ qua cache cho một request không? | Có, bằng header; không cho client ép ghi hoặc đọc khi app chưa bật. | F01 |
