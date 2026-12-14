# Pitch Deck & Demo Materials — VinHub (P-135)

## Tài liệu thuyết trình (Deliverable 7) & Video Demo (Deliverable 6)

- **Pitch Deck PDF (trong repo):** [docs/pitch-deck.pdf](../docs/pitch-deck.pdf)
- **Slide nguồn PPTX (trong repo):**
  - [pitch_deck.pptx](pitch_deck.pptx) — Slide thuyết trình Demo Day
  - [pitch_deck_system_design.pptx](pitch_deck_system_design.pptx) — Slide kiến trúc hệ thống, Router IRT v3, Benchmark 2 server, DB Hardening, Pilot 5 user & Định hướng mở rộng (20 slide gồm 16 slide chính + 4 slide Phụ lục Q&A không trùng lặp)
- **Google Drive — Pitch Deck (`slide_p135`):** https://drive.google.com/drive/folders/1-HNXgzsBwSEf3ZhmnAUr_kUX8r3NJPFL
- **Google Drive — Video Demo (`video_demo`):** https://drive.google.com/drive/folders/1VUHNrw-efmua77LFoN4oOYwQXHpixTZq · [Chi tiết Video Demo](../docs/video-demo.md)

## Khung 10 slide Demo Day (theo ch13 §13.8)

1. **Title** — VinHub (P-135): AI Agent Gateway định tuyến đa nhà cung cấp & giới thiệu nhóm
2. **Problem** — Chi phí cố định model mạnh, lặp lại tích hợp, rủi ro lộ PII và thiếu truy vết
3. **Solution** — Một cổng API tương thích OpenAI với Router IRT v3 tự host, che PII vô điều kiện, Guardrail & Policy phiên bản
4. **Demo** — Luồng Playground `model=auto`, PII masking, prompt injection blocking, Request Traces
5. **Architecture** — FastAPI modular monolith + Router IRT v3 tự host + PostgreSQL + Redis + Next.js Dashboard ([sơ đồ](../docs/architecture_diagram.md))
6. **AI Approach** — Embedding `multilingual-e5-small` + LightGBM + IRT 2PL + hiệu chỉnh isotonic + quy tắc `P − λ × giá` ([ADR 001](../docs/adr/001-irt-router-thay-jev.md))
7. **Technical Highlights** — Kết quả 96,4% với 8,7% chi phí Carbon trên 304 câu giữ riêng, vượt mọi model rẻ ở cùng mức chi phí (G-Core & G-Cheap), so sánh đối thủ
8. **Video** — Video demo 3–5 phút & bản dự phòng Demo Day ([Google Drive `video_demo`](https://drive.google.com/drive/folders/1VUHNrw-efmua77LFoN4oOYwQXHpixTZq))
9. **Challenges** — Thách thức dữ liệu cùng phân phối, độ trễ/vận hành router qua SSH tunnel, cân bằng chi phí–chất lượng và bài học rút ra
10. **Team & Next Steps** — Phân công F01–F05, lộ trình G2 (hỗ trợ tools/streaming, đánh giá thêm trên tập IT Helpdesk/CSKH thực tế)
