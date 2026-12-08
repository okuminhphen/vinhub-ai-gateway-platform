# Dynamic Jev Smart Routing Benchmark Report — `math-500` (dev)

- **Generated at**: `2026-12-08T01:49:37.721002+00:00`
- **Mode**: `live` | **Cases**: `100`
- **Models**: `fixed-cheap = gpt-4o-mini`, `fixed-strong = gpt-5.4`
- **Mô tả model**: `production`
- **Miền chất lượng quan sát từ dev**: `math`
- **G-Core lịch sử**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core | AUC cheap sai (n) | Δ vs matched random, bootstrap 95% (pp) |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |
| `fixed-cheap` | 63.00% | -20.00 pp | 100% / 0 | $0.040431 | 4.9% | $0.000000 | 8216.1 | 7187 | 15983 | 0/0 | 0.0% | 0.0% | **—** | — | — |
| `fixed-strong` | 83.00% | +0.00 pp | 100% / 0 | $0.825160 | 100.0% | $0.000000 | 7014.6 | 4844 | 19109 | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `fixed gemini-3.5-flash-lite` | 81.00% | -2.00 pp | 100% / 0 | $0.197772 | 24.0% | $0.000000 | 2276.1 | 1608 | 5000 | 0/0 | — | — | **—** | — | — |
| `router-jev (balanced)` | 68.00% | -15.00 pp | 100% / 0 | $0.258060 | 31.3% | $0.004744 | 8911.9 | 7389 | 17672 | 203/265 | 10.0% | 0.0% | **FAIL (Quality)** | 0.824 (100) | +3.00 [-0.08, +6.40] |
| `router-jev (binary @ tau=0.70)` | 79.00% | -4.00 pp | 100% / 0 | $0.566577 | 68.7% | $0.003414 | 8781.4 | 7343 | 19312 | 203/280 | 39.0% | 0.0% | **PASS** | 0.812 (100) | +8.20 [+3.70, +12.52] |
| `router-jev (choice_suitability_balanced)` | 83.00% | +0.00 pp | 100% / 0 | $0.829132 | 100.5% | $0.003972 | 7236.1 | 5108 | 19311 | 203/280 | 100.0% | 0.0% | **FAIL (Cost)** | 0.621 (100) | +0.00 [+0.00, +0.00] |
| `random (10.0% strong) matched to balanced` | 65.00% | -18.00 pp | 100% / 0 | $0.118904 | 14.4% | $0.000000 | 8096.0 | — | — | 0/0 | 10.0% | 0.0% | **—** | — | — |
| `random (39.0% strong) matched to binary @ tau=0.70` | 70.80% | -12.20 pp | 100% / 0 | $0.346475 | 42.0% | $0.000000 | 7747.5 | — | — | 0/0 | 39.0% | 0.0% | **—** | — | — |
| `random (100.0% strong) matched to choice_suitability_balanced` | 83.00% | +0.00 pp | 100% / 0 | $0.825160 | 100.0% | $0.000000 | 7014.6 | — | — | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `oracle` | 86.00% | +3.00 pp | 100% / 0 | $0.314532 | 38.1% | $0.000000 | 8153.9 | 7187 | 15391 | 0/0 | 23.0% | 0.0% | **—** | — | — |

## Quét ngưỡng offline trên dev

**Kết quả cổng dev**: có thể chạy public-test.

| Biên chất lượng | τ* | Chi phí thấp nhất ($) | Δ vs Strong (pp) |
| ---: | ---: | ---: | ---: |
| -5.0 pp | 0.70 | 0.56657749 | -4.00 |
| -3.0 pp | 0.75 | 0.63659739 | +1.00 |

| τ | Số ca Strong | Tổng chi phí ($) | Δ vs Strong (pp) |
| ---: | ---: | ---: | ---: |
| 0.05 | 0 | 0.04384479 | -20.0 |
| 0.10 | 0 | 0.04384479 | -20.0 |
| 0.15 | 0 | 0.04384479 | -20.0 |
| 0.20 | 1 | 0.07542829 | -20.0 |
| 0.25 | 2 | 0.09854984 | -20.0 |
| 0.30 | 2 | 0.09854984 | -20.0 |
| 0.35 | 5 | 0.14455514 | -19.0 |
| 0.40 | 7 | 0.20036254 | -18.0 |
| 0.45 | 7 | 0.20036254 | -18.0 |
| 0.50 | 9 | 0.22478959 | -16.0 |
| 0.55 | 10 | 0.22559354 | -16.0 |
| 0.60 | 18 | 0.34575099 | -10.0 |
| 0.65 | 29 | 0.48341934 | -7.0 |
| 0.70 | 39 | 0.56657749 | -4.0 |
| 0.75 | 51 | 0.63659739 | 1.0 |
| 0.80 | 59 | 0.67514349 | 1.0 |
| 0.85 | 77 | 0.76161109 | 0.0 |
| 0.90 | 94 | 0.81335429 | 0.0 |
| 0.95 | 100 | 0.82857379 | 0.0 |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 77/100 (77.0%) | 18/100 (18.0%) | 0/100 (0.0%) |
| `router-jev (binary @ tau=0.70)` | 70/100 (70.0%) | 7/100 (7.0%) | 14/100 (14.0%) |
| `router-jev (choice_suitability_balanced)` | 23/100 (23.0%) | 0/100 (0.0%) | 63/100 (63.0%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (binary @ tau=0.70) (%) | Jev (binary @ tau=0.70) % Strong | Jev (choice_suitability_balanced) (%) | Jev (choice_suitability_balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Algebra` | 22 | 77.3% | 90.9% | 77.3% | 0.0% | 86.4% | 22.7% | 90.9% | 100.0% |
| `Counting & Probability` | 7 | 71.4% | 71.4% | 71.4% | 0.0% | 85.7% | 42.9% | 71.4% | 100.0% |
| `Geometry` | 12 | 41.7% | 83.3% | 41.7% | 8.3% | 66.7% | 50.0% | 83.3% | 100.0% |
| `Intermediate Algebra` | 14 | 28.6% | 71.4% | 57.1% | 50.0% | 64.3% | 71.4% | 71.4% | 100.0% |
| `Number Theory` | 12 | 83.3% | 91.7% | 83.3% | 0.0% | 83.3% | 50.0% | 91.7% | 100.0% |
| `Prealgebra` | 22 | 77.3% | 77.3% | 77.3% | 0.0% | 86.4% | 18.2% | 77.3% | 100.0% |
| `Precalculus` | 11 | 45.5% | 90.9% | 54.5% | 18.2% | 72.7% | 45.5% | 90.9% | 100.0% |
