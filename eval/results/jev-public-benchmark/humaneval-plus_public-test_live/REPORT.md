# Dynamic Jev Smart Routing Benchmark Report — `humaneval-plus` (public-test)

- **Generated at**: `2026-12-07T09:59:14.856528+00:00`
- **Mode**: `live` | **Cases**: `120`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **G-Core Gate**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` | 87.50% | -3.33 pp | 100% / 0 | $0.114591 | 28.4% | $0.000000 | 1500.1 | 1469 | 2515 | 0/0 | 0.0% | 0.0% | **—** |
| `fixed-strong` | 90.83% | +0.00 pp | 100% / 0 | $0.403618 | 100.0% | $0.000000 | 3209.0 | 2953 | 4750 | 0/0 | 100.0% | 0.0% | **—** |
| `router-jev (balanced)` | 87.50% | -3.33 pp | 100% / 0 | $0.134948 | 33.4% | $0.006226 | 1836.4 | 1686 | 2717 | 203/250 | 0.8% | 0.0% | **PASS** |
| `router-jev (quality_optimized)` | 88.33% | -2.50 pp | 100% / 0 | $0.149951 | 37.2% | $0.006261 | 1913.3 | 1672 | 2780 | 203/233 | 2.5% | 0.0% | **PASS** |
| `random (0.8% strong)` | 87.53% | -3.30 pp | 100% / 0 | $0.116903 | 29.0% | $0.000000 | 1513.8 | — | — | 0/0 | 0.8% | 0.0% | **—** |
| `oracle` | 92.50% | +1.67 pp | 100% / 0 | $0.127640 | 31.6% | $0.000000 | 1557.0 | 1469 | 2593 | 0/0 | 5.0% | 0.0% | **—** |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 113/120 (94.2%) | 6/120 (5.0%) | 1/120 (0.8%) |
| `router-jev (quality_optimized)` | 113/120 (94.2%) | 5/120 (4.2%) | 1/120 (0.8%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (quality_optimized) (%) | Jev (quality_optimized) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `python` | 120 | 87.5% | 90.8% | 87.5% | 0.8% | 88.3% | 2.5% |
