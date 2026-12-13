# Video Demo & Tài liệu thuyết trình — VinHub (P-135)

## Liên kết Google Drive

- **Video Demo (Deliverable 6):** [Thư mục Google Drive `video_demo`](https://drive.google.com/drive/folders/1VUHNrw-efmua77LFoN4oOYwQXHpixTZq)
- **Pitch Deck & Slide thuyết trình (Deliverable 7):** [Thư mục Google Drive `slide_p135`](https://drive.google.com/drive/folders/1-HNXgzsBwSEf3ZhmnAUr_kUX8r3NJPFL) · [Bản PDF trong repo](pitch-deck.pdf) · [Danh mục presentation](../presentation/README.md)

## Nội dung chính của Video Demo (3–5 phút)

1. Giới thiệu đội ngũ & bài toán **AIP-01 AI Agent Gateway** (VinHub).
2. Demo định tuyến tự động `model=auto` qua **Router IRT v3 tự host** (so sánh câu dễ / câu khó, chế độ policy, chi phí và xác suất từng model).
3. Demo bảo mật **che PII tự động** (SĐT, CCCD, email được che trước khi gửi router và provider, kể cả khi app chưa gắn Guardrail Policy) và **chặn prompt injection** (`safety-5`).
4. Đối chiếu **Request Traces** trên Dashboard (xem luồng xử lý, bảng phân phối xác suất router, từng lượt gọi model và chi phí).
5. Tình huống biên (edge case): chuyển sang model dự phòng (`fallback`) hoặc từ chối rõ lý do (`NO_ROUTE`).
6. Bản ghi dự phòng cho Demo Day phòng trường hợp môi trường live gặp sự cố mạng.
