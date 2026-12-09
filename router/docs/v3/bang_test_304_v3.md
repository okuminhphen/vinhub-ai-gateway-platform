## Test: router so với dùng một model

Test 304 câu, cả 12 model đều trả lời thật (3648 ô). P tính lại bằng bộ đoán artifacts\predictor\v3 trên bản rewritten; bộ đoán chưa thấy câu test. Log-loss của bộ đoán trên các ô test: 0.2045. Tiền = chi phí thật của các ô đã chọn. Trễ = ước tính từ số công bố (Artificial Analysis), không phải đo trực tiếp.

| Cách | Đúng | % đúng | Tiền (USD) | % tiền so với Carbon | Trễ ước tính TB (s) | Model dùng nhiều nhất |
|---|---|---|---|---|---|---|
| Haiku | 274 | 90.1% | 0.0308 | 1.7% | 9.82 |  |
| Qwen | 230 | 75.7% | 0.0446 | 2.4% | 4.89 |  |
| Flash-Lite | 258 | 84.9% | 0.1420 | 7.7% | 10.71 |  |
| Luna | 282 | 92.8% | 0.1397 | 7.6% | 5.50 |  |
| DeepSeek | 287 | 94.4% | 0.6128 | 33.4% | 34.91 |  |
| Hydrogen | 297 | 97.7% | 0.5300 | 28.9% | 11.70 |  |
| Sol | 296 | 97.4% | 0.6372 | 34.7% | 4.94 |  |
| Sonnet | 291 | 95.7% | 0.7324 | 39.9% | 5.44 |  |
| Neon | 300 | 98.7% | 1.5128 | 82.4% | 26.31 |  |
| Opus | 300 | 98.7% | 1.5839 | 86.3% | 16.74 |  |
| Carbon | 299 | 98.4% | 1.8353 | 100.0% | 36.46 |  |
| Astra | 298 | 98.0% | 2.1382 | 116.5% | 6.33 |  |
| **Router τ=0.50** | 275 | 90.5% | 0.0321 | 1.7% | 9.81 | Haiku 99%, Luna 0%, Flash-Lite 0% |
| **Router τ=0.60** | 275 | 90.5% | 0.0318 | 1.7% | 9.83 | Haiku 99%, Hydrogen 0%, Luna 0% |
| **Router τ=0.70** | 277 | 91.1% | 0.0430 | 2.3% | 9.85 | Haiku 95%, Flash-Lite 4%, Luna 1% |
| **Router τ=0.80** | 281 | 92.4% | 0.1122 | 6.1% | 10.26 | Haiku 74%, Flash-Lite 15%, Luna 9% |
| **Router τ=0.85** | 284 | 93.4% | 0.2555 | 13.9% | 12.26 | Haiku 62%, Luna 16%, Flash-Lite 12% |
| **Router τ=0.90** | 287 | 94.4% | 0.4046 | 22.0% | 14.06 | Haiku 46%, Luna 19%, Hydrogen 13% |
| **Router τ=0.95** | 295 | 97.0% | 0.5822 | 31.7% | 14.41 | Hydrogen 33%, Haiku 20%, Sol 16% |
| **Router τ=0.98** | 299 | 98.4% | 0.9388 | 51.2% | 18.72 | Hydrogen 30%, Neon 29%, Sol 22% |
| **Router τ=0.99** | 300 | 98.7% | 1.1800 | 64.3% | 23.46 | Neon 37%, Carbon 29%, Sol 18% |
| Oracle | 304 | 100.0% | 0.0656 | 3.6% | 10.26 |  |
