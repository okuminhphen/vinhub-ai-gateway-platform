# Dynamic Jev Smart Routing Benchmark Report — `mmlu-pro` (public-test)

- **Generated at**: `2026-12-06T09:30:30.250664+00:00`
- **Mode**: `live` | **Cases**: `300`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **G-Core Gate**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` | 80.33% | -4.67 pp | 100% / 0 | $0.176590 | 20.0% | $0.000000 | 926.4 | 531 | 2608 | 0/0 | 0.0% | 0.0% | **—** |
| `fixed-strong` | 85.00% | +0.00 pp | 100% / 0 | $0.883222 | 100.0% | $0.000000 | 3161.2 | 1843 | 8889 | 0/0 | 100.0% | 0.0% | **—** |
| `router-jev (balanced)` | 81.00% | -4.00 pp | 100% / 0 | $0.335788 | 38.0% | $0.016403 | 1582.1 | 734 | 3639 | 203/219 | 3.7% | 0.0% | **PASS** |
| `random (3.7% strong)` | 80.50% | -4.50 pp | 100% / 0 | $0.202735 | 23.0% | $0.000000 | 1009.1 | — | — | 0/0 | 3.7% | 0.0% | **—** |
| `oracle` | 89.00% | +4.00 pp | 100% / 0 | $0.259414 | 29.4% | $0.000000 | 1186.8 | 594 | 3203 | 0/0 | 8.7% | 0.0% | **—** |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 269/300 (89.7%) | 23/300 (7.7%) | 7/300 (2.3%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: |
| `biology` | 21 | 90.5% | 95.2% | 90.5% | 0.0% |
| `business` | 21 | 90.5% | 95.2% | 90.5% | 0.0% |
| `chemistry` | 21 | 85.7% | 95.2% | 90.5% | 9.5% |
| `computer science` | 21 | 66.7% | 71.4% | 66.7% | 0.0% |
| `economics` | 21 | 85.7% | 85.7% | 85.7% | 0.0% |
| `engineering` | 21 | 71.4% | 85.7% | 81.0% | 33.3% |
| `health` | 21 | 71.4% | 76.2% | 71.4% | 0.0% |
| `history` | 21 | 66.7% | 76.2% | 66.7% | 0.0% |
| `law` | 22 | 77.3% | 77.3% | 77.3% | 0.0% |
| `math` | 22 | 86.4% | 86.4% | 86.4% | 4.5% |
| `other` | 22 | 90.9% | 95.5% | 90.9% | 0.0% |
| `philosophy` | 22 | 68.2% | 72.7% | 68.2% | 0.0% |
| `physics` | 22 | 95.5% | 90.9% | 90.9% | 4.5% |
| `psychology` | 22 | 77.3% | 86.4% | 77.3% | 0.0% |
