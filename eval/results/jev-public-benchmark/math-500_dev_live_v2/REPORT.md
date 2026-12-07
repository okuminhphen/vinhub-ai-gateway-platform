# Dynamic Jev Smart Routing Benchmark Report — `math-500` (dev)

- **Generated at**: `2026-12-07T08:11:24.598110+00:00`
- **Mode**: `live` | **Cases**: `100`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **G-Core Gate**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` | 81.00% | -2.00 pp | 100% / 0 | $0.197772 | 24.0% | $0.000000 | 2276.1 | 1608 | 5000 | 0/0 | 0.0% | 0.0% | **—** |
| `fixed-strong` | 83.00% | +0.00 pp | 100% / 0 | $0.825160 | 100.0% | $0.000000 | 7014.6 | 4844 | 19109 | 0/0 | 100.0% | 0.0% | **—** |
| `router-jev (balanced)` | 80.00% | -3.00 pp | 100% / 0 | $0.443698 | 53.8% | $0.004830 | 4373.4 | 1812 | 19312 | 203/233 | 15.0% | 0.0% | **PASS** |
| `router-jev (quality_optimized)` | 81.00% | -2.00 pp | 100% / 0 | $0.510996 | 61.9% | $0.004864 | 4894.8 | 1810 | 19343 | 203/218 | 21.0% | 0.0% | **PASS** |
| `random (15.0% strong)` | 81.30% | -1.70 pp | 100% / 0 | $0.291880 | 35.4% | $0.000000 | 2986.9 | — | — | 0/0 | 15.0% | 0.0% | **—** |
| `oracle` | 87.00% | +4.00 pp | 100% / 0 | $0.212034 | 25.7% | $0.000000 | 2366.9 | 1640 | 7641 | 0/0 | 6.0% | 0.0% | **—** |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 79/100 (79.0%) | 6/100 (6.0%) | 9/100 (9.0%) |
| `router-jev (quality_optimized)` | 75/100 (75.0%) | 5/100 (5.0%) | 14/100 (14.0%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (quality_optimized) (%) | Jev (quality_optimized) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Algebra` | 22 | 90.9% | 90.9% | 90.9% | 0.0% | 90.9% | 0.0% |
| `Counting & Probability` | 7 | 71.4% | 71.4% | 71.4% | 0.0% | 85.7% | 14.3% |
| `Geometry` | 12 | 83.3% | 83.3% | 83.3% | 25.0% | 83.3% | 25.0% |
| `Intermediate Algebra` | 14 | 57.1% | 71.4% | 57.1% | 57.1% | 57.1% | 64.3% |
| `Number Theory` | 12 | 91.7% | 91.7% | 91.7% | 8.3% | 91.7% | 8.3% |
| `Prealgebra` | 22 | 72.7% | 77.3% | 72.7% | 0.0% | 72.7% | 9.1% |
| `Precalculus` | 11 | 100.0% | 90.9% | 90.9% | 27.3% | 90.9% | 45.5% |
