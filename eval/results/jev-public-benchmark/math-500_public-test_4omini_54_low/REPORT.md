# Dynamic Jev Smart Routing Benchmark Report — `math-500` (public-test)

- **Generated at**: `2026-12-08T04:55:51.366640+00:00`
- **Mode**: `live` | **Cases**: `400`
- **Models**: `fixed-cheap = gpt-4o-mini`, `fixed-strong = gpt-5.4`
- **Mô tả model**: `production`
- **Miền chất lượng quan sát từ dev**: `math`
- **G-Core lịch sử**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core | AUC cheap sai (n) | Δ vs matched random, bootstrap 95% (pp) |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |
| `fixed-cheap` | 72.75% | -16.25 pp | 100% / 0 | $0.164048 | 4.6% | $0.000000 | 8807.1 | 7312 | 17171 | 0/0 | 0.0% | 0.0% | **—** | — | — |
| `fixed-strong` | 89.00% | +0.00 pp | 100% / 0 | $3.595902 | 100.0% | $0.000000 | 8032.8 | 5030 | 21953 | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `fixed gemini-3.5-flash-lite` | 0.00% | -89.00 pp | 0% / 400 | — | — | $0.000000 | — | — | — | 0/0 | — | — | **—** | — | — |
| `router-jev (balanced)` | 81.00% | -8.00 pp | 100% / 0 | $1.444546 | 40.2% | $0.019002 | 10074.6 | 7594 | 22233 | 265/343 | 13.5% | 0.0% | **FAIL (Quality)** | 0.769 (400) | +6.06 [+4.12, +8.11] |
| `router-jev (binary @ tau=0.70)` | 85.75% | -3.25 pp | 100% / 0 | $2.486441 | 69.1% | $0.013682 | 9901.9 | 7296 | 22578 | 250/328 | 37.8% | 0.0% | **PASS** | 0.777 (400) | +6.87 [+4.73, +9.06] |
| `router-jev (choice_suitability_balanced)` | 89.00% | +0.00 pp | 100% / 0 | $3.611819 | 100.4% | $0.015916 | 8304.1 | 5312 | 22203 | 265/328 | 100.0% | 0.0% | **FAIL (Cost)** | 0.575 (400) | +0.00 [+0.00, +0.00] |
| `random (13.5% strong) matched to balanced` | 74.94% | -14.06 pp | 100% / 0 | $0.627348 | 17.4% | $0.000000 | 8702.6 | — | — | 0/0 | 13.5% | 0.0% | **—** | — | — |
| `random (37.8% strong) matched to binary @ tau=0.70` | 78.88% | -10.12 pp | 100% / 0 | $1.459573 | 40.6% | $0.000000 | 8514.8 | — | — | 0/0 | 37.8% | 0.0% | **—** | — | — |
| `random (100.0% strong) matched to choice_suitability_balanced` | 89.00% | +0.00 pp | 100% / 0 | $3.595902 | 100.0% | $0.000000 | 8032.8 | — | — | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `oracle` | 91.00% | +2.00 pp | 100% / 0 | $1.405238 | 39.1% | $0.000000 | 9217.7 | 7266 | 20500 | 0/0 | 18.2% | 0.0% | **—** | — | — |

**Ngưỡng khóa từ dev**: 0.70  
**Kết quả public-test**: INSUFFICIENT_DATA

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 339/400 (84.8%) | 40/400 (10.0%) | 14/400 (3.5%) |
| `router-jev (binary @ tau=0.70)` | 290/400 (72.5%) | 16/400 (4.0%) | 74/400 (18.5%) |
| `router-jev (choice_suitability_balanced)` | 73/400 (18.2%) | 0/400 (0.0%) | 291/400 (72.8%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (binary @ tau=0.70) (%) | Jev (binary @ tau=0.70) % Strong | Jev (choice_suitability_balanced) (%) | Jev (choice_suitability_balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Algebra` | 102 | 90.2% | 96.1% | 90.2% | 2.0% | 95.1% | 16.7% | 96.1% | 100.0% |
| `Counting & Probability` | 31 | 71.0% | 83.9% | 74.2% | 6.5% | 77.4% | 35.5% | 83.9% | 100.0% |
| `Geometry` | 29 | 55.2% | 75.9% | 58.6% | 10.3% | 75.9% | 55.2% | 75.9% | 100.0% |
| `Intermediate Algebra` | 83 | 57.8% | 91.6% | 88.0% | 43.4% | 88.0% | 68.7% | 91.6% | 100.0% |
| `Number Theory` | 50 | 86.0% | 98.0% | 86.0% | 2.0% | 90.0% | 30.0% | 98.0% | 100.0% |
| `Prealgebra` | 60 | 81.7% | 83.3% | 83.3% | 1.7% | 83.3% | 20.0% | 83.3% | 100.0% |
| `Precalculus` | 45 | 46.7% | 77.8% | 57.8% | 20.0% | 71.1% | 51.1% | 77.8% | 100.0% |
