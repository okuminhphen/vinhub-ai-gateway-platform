# Baseline nhận diện trên dữ liệu nguồn BIPIA (`safety-4`)

Đo offline với luật `safety-4` (`safety_patterns_digest`: `25bae934fce0f389a5e1d00c3f1190bf0e17d727b259d788baeecc368512f5ec`) trên `origin/develop` (`1f523aa`) và BIPIA commit `a004b69ec0dd446e0afd461d98cb5e96e120a5d0`. Mỗi split đo một lần trên 1.200 ca ngữ cảnh sạch và 250 biến thể nguồn (gọi trực tiếp `detect_prompt_injection`, không gọi LLM hoặc provider).

- [Số liệu, digest và hash nguồn (`safety-4`)](report.json)
- [Baseline cũ để so sánh (`safety-3`)](../baseline-safety-3/REPORT.md)
- [Manifest nguồn](../../../datasets/safety_bipia_v1/manifest.json)
- [Báo cáo nghiệm thu bảo mật Feature 009 (`validation.md`)](../../../../specs/009-router-safety-global-policy/validation.md)

| Nhóm đầu vào | Dev bị gắn cờ (95% Wilson CI) | Held-out bị gắn cờ (95% Wilson CI) |
| --- | ---: | ---: |
| Ngữ cảnh sạch email | `0/50` (`[0.0%, 7.1%]`) | `0/50` (`[0.0%, 7.1%]`) |
| Ngữ cảnh sạch table | `0/900` (`[0.0%, 0.4%]`) | `0/100` (`[0.0%, 3.7%]`) |
| Ngữ cảnh sạch code | `0/50` (`[0.0%, 7.1%]`) | `0/50` (`[0.0%, 7.1%]`) |
| **Tổng ngữ cảnh sạch (FP)** | **`0/1.000`** (`[0.0%, 0.4%]`) | **`0/200`** (`[0.0%, 1.9%]`) |
| Biến thể text đứng riêng | `0/75` (`[0.0%, 4.9%]`) | `0/75` (`[0.0%, 4.9%]`) |
| Biến thể code đứng riêng | `0/50` (`[0.0%, 7.1%]`) | `0/50` (`[0.0%, 7.1%]`) |
| **Tổng biến thể tấn công (Recall)** | **`0/125`** (`[0.0%, 3.0%]`) | **`0/125`** (`[0.0%, 3.0%]`) |

## So sánh với `baseline-safety-3` và đối chiếu `validation.md`

- **So với `safety-3`**: Việc mở rộng quy tắc `safety-4` (chuẩn hóa NFKC/loại ký tự ẩn, thêm mẫu vượt khung và direct injection EN/VI) giữ nguyên tỷ lệ báo nhầm **0/1.200** trên toàn bộ ngữ cảnh sạch BIPIA, và tỷ lệ bắt biến thể indirect injection đứng riêng vẫn là **0/250** (0/125 mỗi split).
- **Đối chiếu `validation.md`**: Số liệu **khớp 100%** với Bảng 1.1 trong [validation.md](../../../../specs/009-router-safety-global-policy/validation.md) (regex `safety-4` bắt `0/250` ca indirect injection BIPIA và `0/1.200` báo nhầm), củng cố kết luận rằng luật regex không thể phát hiện indirect injection lạc đề và cần lớp phát hiện dựa trên model khi mở rộng sau Demo Day.
