# Prompt giao Claude Code: README theo đúng sản phẩm đang chạy, Live URL, nhật ký và worklog

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy bạn. Prompt tự đủ ngữ cảnh.

Mentor review 07/12 (chấm trên `main` ngày 06/12) ghi các thiếu sót sau ở phần hồ sơ:

- `README.md` lỗi thời: vẫn tả "phân loại tác vụ" và "Classifier LLM nhỏ", không nhắc Jev, trong khi lõi định tuyến `model=auto` đã chuyển sang Dynamic Jev từ 06/12.
- Bảng Live URL trong README để trống, nên bản live không được tính là deliverable trên `main`.
- `JOURNAL.md` và `WORKLOG.md` dừng ở 30/11, không có ghi chép nào về quyết định chuyển sang Jev.

Đây là PR chỉ sửa tài liệu. Bạn viết lại các phần lỗi thời dựa trên code và lịch sử Git, không dựa trên trí nhớ hay suy đoán.

## Trước khi bắt đầu

1. Đọc `AGENTS.md`, `CLAUDE.md` và `CONTRIBUTING.md`. Hook ghi log vào `.ai-log/` phải giữ nguyên, không tắt, không dùng `--no-verify`.
2. Chạy `git fetch origin` rồi `git status`.
   - Cây làm việc sạch: `git switch -c docs/readme-jev-live-url origin/develop`.
   - Có thay đổi chưa commit: không đụng vào chúng. Tạo worktree bằng `git worktree add .worktrees/docs-readme-jev-live-url -b docs/readme-jev-live-url origin/develop`.
3. Nếu trên GitHub có PR mở khác đang sửa `README.md`, `JOURNAL.md` hoặc `WORKLOG.md`, nêu ra trước khi sửa.

## Quy tắc về sự thật

- Mọi câu mô tả hành vi phải kiểm được trong code của `origin/develop` tại thời điểm bạn viết. Nguồn chính: `docs/SMART_ROUTING_ARCHITECTURE.md`, `docs/ROUTING_MIGRATION.md`, `docs/architecture_diagram.md`, `src/services/smart_routing/`, `src/services/gateway.py`, `.env.example`.
- Điều gì không tìm thấy trong repo hay lịch sử Git thì **hỏi người dùng**. Người dùng không biết thì ghi "chưa ghi nhận", không tự điền. Đặc biệt là: lý do chuyển sang Jev, ai quyết định, lý do bỏ cổng hồi quy, và URL bản live.
- Không ghi tài khoản, mật khẩu, key hay địa chỉ IP máy chủ vào bất kỳ file nào.
- Không tô đẹp số liệu. Con số nào đưa vào phải dẫn tới file báo cáo trong `eval/results/` hoặc `docs/g3/`.

## Bối cảnh

Số dòng theo `origin/develop` tại `9de804d`; tìm lại theo nội dung nếu đã lệch.

README:

- Dòng 13 (mục "Giải pháp"): "Gateway kiểm tra quyền trên ứng dụng, phân loại tác vụ và chọn model theo policy".
- Dòng 62 (bảng Tech stack): "Classifier LLM nhỏ, routing theo policy, LiteLLM".
- Dòng 136–141: bảng Live URL có hai ô trống (Dashboard, Gateway).
- Dòng 153–161: bảng cấu hình classifier (`F01_CLASSIFIER_*`).
- Dòng 182: bảng prompt thử còn ghi "Kiểm tra classifier, routing reason…".
- README không có chữ "Jev" nào.

Sản phẩm đang chạy, cần bạn tự kiểm lại trong code trước khi viết:

- Với `model=auto`, Gateway lọc model hợp lệ theo ràng buộc cứng (model tắt, provider, egress, ngân sách, context, khả năng), gửi yêu cầu và mô tả các model sang API quyết định Jev của TypeSafe (bên thứ ba), nhận xác suất phù hợp cho từng model, rồi kết hợp với điểm giá và độ trễ theo trọng số của policy để chọn model và lập chuỗi dự phòng.
- Chỉ có một model hợp lệ thì bỏ qua Jev. Jev lỗi hoặc trả kết quả không hợp lệ thì dùng xếp hạng xác định trước.
- Routing Policy và Guardrail Policy đã tách thành hai loại, có phiên bản riêng.
- Trang `/evaluations` đã gỡ khỏi dashboard; benchmark chạy bằng công cụ ngoài dòng lệnh trong `eval/`.
- Kích hoạt policy không còn bắt buộc bằng chứng hồi quy (`docs/ROUTING_MIGRATION.md`).

Mốc trong Git (tài khoản `bububu051-ui`):

- `fc4cb6c`, 06/12 03:09: tách Routing/Guardrail Policy và thêm Dynamic Jev smart routing.
- `92735b8`, 06/12 19:12: chỉ còn định tuyến Jev, gỡ `/evaluations`, cập nhật tài liệu.
- `4e7bdc3`, 06/12 20:21: gỡ các mục hồi quy policy và held-out Router v2 khỏi tài liệu G3.

Phản hồi mentor 07/12, để ghi vào nhật ký tuần:

- Điểm sơ bộ Demo Day 43/70 (lượt trước 45/70).
- Lỗi P0: prompt có SĐT/CCCD đi sang Jev khi app chưa gắn Guardrail Policy.
- Trên MMLU-Pro 300 ca, router đúng 243, "luôn dùng Flash-Lite" đúng 241, nhưng router tốn khoảng 1,9 lần phí của Flash-Lite. Mentor kết luận chưa có bằng chứng router hơn model rẻ.
- PRD, README, tài liệu G3 và bản live mô tả sản phẩm theo bốn cách khác nhau.

## Việc cần làm

### 1. `README.md`

- Viết lại mục "Giải pháp" và dòng Tech stack theo cơ chế Jev ở trên. Nói thẳng Jev là dịch vụ quyết định của bên thứ ba, và phần của nhóm là lọc ứng viên, kiểm đầu ra của Jev, xếp hạng dự phòng, fallback, guardrail, trace và đo chi phí.
- Mô tả dữ liệu gửi sang Jev đúng như code hiện tại. Trước khi viết, kiểm tra PR "che PII trước khi gửi sang Jev" đã merge vào `develop` chưa (tìm bước che trong `src/services/smart_routing/`). Chưa merge thì không viết rằng Jev nhận bản đã che.
- Bảng cấu hình: thêm các biến Jev đang có trong `.env.example` (ví dụ `JEV_BASE_URL`). Với các biến `F01_CLASSIFIER_*`, kiểm tra trong code xem còn được dùng ở đường nào; còn dùng thì ghi rõ phạm vi, không còn dùng thì ghi là cấu hình của đường cũ.
- Bảng prompt thử: sửa cột kỳ vọng cho khớp những gì Playground hiển thị hôm nay.
- Bảng Live URL: hỏi người dùng URL Dashboard và URL Gateway hiện hành rồi điền vào. Nếu người dùng cho phép, gọi `GET <URL>/health` một lần để xác nhận URL còn sống và ghi ngày kiểm.
- **Không sửa** dòng "Che PII và bí mật trước khi gửi" trong bảng tính năng và không thêm dòng `GATEWAY_PUBLIC_BASE_URL`: hai PR khác đang sửa đúng các dòng đó.
- Mọi link tương đối trong README phải trỏ tới file có thật.

### 2. `JOURNAL.md`

- Giữ đúng khuôn của các tuần đã có (Mục tiêu, Đã hoàn thành, Khó khăn & Giải pháp, Bài học, Kế hoạch tuần sau). Thêm các tuần còn thiếu, từ sau tuần cuối cùng đang có tới tuần hiện tại.
- Tuần chứa ngày 06/12 phải có mục về quyết định chuyển lõi định tuyến sang Jev: ngày, commit, phạm vi thay đổi, và lý do do người dùng cung cấp. Ghi cả hệ quả đã biết: bỏ yêu cầu bằng chứng hồi quy khi kích hoạt policy, gỡ trang `/evaluations`.
- Ghi phản hồi mentor 07/12 vào mục Khó khăn của tuần tương ứng, đúng như bốn ý ở phần Bối cảnh, kèm việc nhóm đang làm để xử lý (dựa trên các PR đang mở; xem bằng `gh pr list`).

### 3. `WORKLOG.md`

- Giữ đúng khuôn bảng theo ngày (Member, Task, Status, Output, Time). Cột Member dùng tài khoản Git như phần đã có.
- Dựng các ngày còn thiếu từ `git log origin/develop` và danh sách PR đã merge (`gh pr list --state merged --base develop`). Mỗi dòng phải dẫn tới commit hoặc PR có thật.
- Ghi đúng ai làm gì theo Git. Không chia lại công việc cho người khác và không thêm dòng cho việc không có dấu vết.

### 4. Phạm vi không đổi

- Không sửa `docs/g1/PRD.md`, `docs/g3/`, `presentation/` hay bất kỳ file code nào.
- Không thêm ảnh màn hình trừ khi người dùng đưa sẵn file ảnh và yêu cầu.
- Không sửa các số liệu benchmark đã công bố.

## Kiểm tra trước khi bàn giao

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`):

```
python scripts/check_local.py --only secrets,docs
```

- Đọc lại từng câu mới trong README và chỉ ra file code hoặc tài liệu chứng minh câu đó. Liệt kê bảng đối chiếu này trong báo cáo.
- Tìm trong README xem còn câu nào tả classifier là cơ chế của `model=auto` không.
- Xác nhận không có IP, tài khoản, mật khẩu hay key trong diff.
- Không báo "pass" khi chưa chạy. Lệnh nào không chạy được thì nói rõ lệnh đó và lý do.

## Commit và PR

- Một PR duy nhất vào `develop`, chỉ gồm `README.md`, `JOURNAL.md` và `WORKLOG.md`.
- Hỏi người dùng trước khi push và trước khi mở PR. Không force push, không push thẳng `develop` hay `main`, không merge PR, không bật auto-merge.
- Mô tả PR gồm: ba thiếu sót mentor nêu, tóm tắt thay đổi ở từng file, và danh sách các chỗ ghi "chưa ghi nhận".
- GitHub Actions của repo hiện không chạy (tài khoản chưa bật billing), nên không có CI kiểm PR này. Dán kết quả lệnh kiểm tra ở trên vào mô tả PR. Bỏ qua trạng thái đỏ hoặc "không chạy" của Actions trên PR, không tìm cách sửa nó.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Bảng đối chiếu: câu mới trong README ↔ nguồn chứng minh.
- Những câu hỏi đã hỏi người dùng và câu trả lời đã dùng.
- Các chỗ còn "chưa ghi nhận".
- Kết quả lệnh kiểm tra.
- Mọi chỗ bạn phải tự quyết.
