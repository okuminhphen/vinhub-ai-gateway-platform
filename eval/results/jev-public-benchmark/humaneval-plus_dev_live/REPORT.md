# Dynamic Jev Smart Routing Benchmark Report — `humaneval-plus` (dev)

- **Generated at**: `2026-12-07T07:56:17.905896+00:00`
- **Mode**: `live` | **Cases**: `44`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **G-Core Gate**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` | 95.45% | +0.00 pp | 100% / 0 | $0.039589 | 25.9% | $0.000000 | 1469.0 | 1453 | 2266 | 0/0 | 0.0% | 0.0% | **—** |
| `fixed-strong` | 95.45% | +0.00 pp | 100% / 0 | $0.152632 | 100.0% | $0.000000 | 3466.0 | 2812 | 7890 | 0/0 | 100.0% | 0.0% | **—** |
| `router-jev (balanced)` | 95.45% | +0.00 pp | 100% / 0 | $0.052731 | 34.5% | $0.002223 | 1870.2 | 1656 | 2468 | 203/250 | 2.3% | 0.0% | **PASS** |
| `router-jev (quality_optimized)` | 95.45% | +0.00 pp | 100% / 0 | $0.052746 | 34.6% | $0.002237 | 1867.6 | 1656 | 2453 | 203/233 | 2.3% | 0.0% | **PASS** |
| `random (2.3% strong)` | 95.45% | +0.00 pp | 100% / 0 | $0.042189 | 27.6% | $0.000000 | 1514.9 | — | — | 0/0 | 2.3% | 0.0% | **—** |
| `oracle` | 95.45% | +0.00 pp | 100% / 0 | $0.039589 | 25.9% | $0.000000 | 1469.0 | 1453 | 2266 | 0/0 | 0.0% | 0.0% | **—** |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 43/44 (97.7%) | 0/44 (0.0%) | 1/44 (2.3%) |
| `router-jev (quality_optimized)` | 43/44 (97.7%) | 0/44 (0.0%) | 1/44 (2.3%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (quality_optimized) (%) | Jev (quality_optimized) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `python` | 44 | 95.5% | 95.5% | 95.5% | 2.3% | 95.5% | 2.3% |
