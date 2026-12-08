# Dynamic Jev Smart Routing Benchmark Report — `math-500` (dev)

- **Generated at**: `2026-12-08T13:19:16.643199+00:00`
- **Mode**: `live` | **Cases**: `100`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **Mô tả model**: `production`
- **Miền chất lượng quan sát từ dev**: `math`
- **G-Core lịch sử**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core | AUC cheap sai (n) | Δ vs matched random, bootstrap 95% (pp) |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |
| `fixed-cheap` | 81.00% | -2.00 pp | 100% / 0 | $0.197772 | 24.0% | $0.000000 | 2276.1 | 1608 | 5000 | 0/0 | 0.0% | 0.0% | **—** | — | — |
| `fixed-strong` | 83.00% | +0.00 pp | 100% / 0 | $0.825160 | 100.0% | $0.000000 | 7014.6 | 4844 | 19109 | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `router-jev (balanced)` | 80.00% | -3.00 pp | 100% / 0 | $0.337618 | 40.9% | $0.004813 | 3560.0 | 1812 | 15733 | 203/296 | 8.0% | 0.0% | **PASS** | 0.621 (100) | -1.16 [-3.33, +0.10] |
| `router-jev (binary @ tau=0.05)` | 81.00% | -2.00 pp | 100% / 0 | $0.201228 | 24.4% | $0.003456 | 2481.3 | 1811 | 5187 | 203/250 | 0.0% | 0.0% | **PASS** | 0.611 (100) | +0.00 [+0.00, +0.00] |
| `router-jev (choice_suitability_balanced)` | 83.00% | +0.00 pp | 100% / 0 | $0.829204 | 100.5% | $0.004044 | 7222.8 | 5078 | 19311 | 203/266 | 100.0% | 0.0% | **FAIL (Cost)** | 0.580 (100) | +0.00 [+0.00, +0.00] |
| `random (8.0% strong) matched to balanced` | 81.16% | -1.84 pp | 100% / 0 | $0.247963 | 30.1% | $0.000000 | 2655.2 | — | — | 0/0 | 8.0% | 0.0% | **—** | — | — |
| `random (0.0% strong) matched to binary @ tau=0.05` | 81.00% | -2.00 pp | 100% / 0 | $0.197772 | 24.0% | $0.000000 | 2276.1 | — | — | 0/0 | 0.0% | 0.0% | **—** | — | — |
| `random (100.0% strong) matched to choice_suitability_balanced` | 83.00% | +0.00 pp | 100% / 0 | $0.825160 | 100.0% | $0.000000 | 7014.6 | — | — | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `oracle` | 87.00% | +4.00 pp | 100% / 0 | $0.212034 | 25.7% | $0.000000 | 2366.9 | 1640 | 7641 | 0/0 | 6.0% | 0.0% | **—** | — | — |

## Quét ngưỡng offline trên dev

**Kết quả cổng dev**: dừng ở dev.  
**Mốc khóa τ\***: kém `fixed-strong` tối đa 3 pp.

Luôn dùng model rẻ đã thỏa mốc chất lượng này; không cần leo thang.

| Biên chất lượng | τ* | Chi phí thấp nhất ($) | Δ vs Strong (pp) |
| ---: | ---: | ---: | ---: |
| -5.0 pp | 0.05 | 0.20122789 | -2.00 |
| -3.0 pp | 0.05 | 0.20122789 | -2.00 |

| τ | Số ca Strong | Tổng chi phí ($) | Δ vs Strong (pp) |
| ---: | ---: | ---: | ---: |
| 0.05 | 0 | 0.20122789 | -2.0 |
| 0.10 | 0 | 0.20122789 | -2.0 |
| 0.15 | 0 | 0.20122789 | -2.0 |
| 0.20 | 0 | 0.20122789 | -2.0 |
| 0.25 | 0 | 0.20122789 | -2.0 |
| 0.30 | 0 | 0.20122789 | -2.0 |
| 0.35 | 0 | 0.20122789 | -2.0 |
| 0.40 | 0 | 0.20122789 | -2.0 |
| 0.45 | 1 | 0.22881009 | -2.0 |
| 0.50 | 1 | 0.22881009 | -2.0 |
| 0.55 | 1 | 0.22881009 | -2.0 |
| 0.60 | 3 | 0.25536449 | -2.0 |
| 0.65 | 4 | 0.25532179 | -2.0 |
| 0.70 | 6 | 0.27999789 | -3.0 |
| 0.75 | 11 | 0.35229859 | -3.0 |
| 0.80 | 12 | 0.35731909 | -3.0 |
| 0.85 | 19 | 0.41018069 | -2.0 |
| 0.90 | 34 | 0.57398139 | 0.0 |
| 0.95 | 53 | 0.68844549 | -1.0 |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 86/100 (86.0%) | 6/100 (6.0%) | 5/100 (5.0%) |
| `router-jev (binary @ tau=0.05)` | 94/100 (94.0%) | 6/100 (6.0%) | 0/100 (0.0%) |
| `router-jev (choice_suitability_balanced)` | 6/100 (6.0%) | 0/100 (0.0%) | 81/100 (81.0%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (binary @ tau=0.05) (%) | Jev (binary @ tau=0.05) % Strong | Jev (choice_suitability_balanced) (%) | Jev (choice_suitability_balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Algebra` | 22 | 90.9% | 90.9% | 90.9% | 0.0% | 90.9% | 0.0% | 90.9% | 100.0% |
| `Counting & Probability` | 7 | 71.4% | 71.4% | 71.4% | 0.0% | 71.4% | 0.0% | 71.4% | 100.0% |
| `Geometry` | 12 | 83.3% | 83.3% | 83.3% | 0.0% | 83.3% | 0.0% | 83.3% | 100.0% |
| `Intermediate Algebra` | 14 | 57.1% | 71.4% | 57.1% | 42.9% | 57.1% | 0.0% | 71.4% | 100.0% |
| `Number Theory` | 12 | 91.7% | 91.7% | 91.7% | 0.0% | 91.7% | 0.0% | 91.7% | 100.0% |
| `Prealgebra` | 22 | 72.7% | 77.3% | 72.7% | 0.0% | 72.7% | 0.0% | 77.3% | 100.0% |
| `Precalculus` | 11 | 100.0% | 90.9% | 90.9% | 18.2% | 100.0% | 0.0% | 90.9% | 100.0% |
