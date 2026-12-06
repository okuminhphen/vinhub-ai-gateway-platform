# Dynamic Jev Smart Routing Benchmark Report — `mmlu-pro` (dev)

- **Generated at**: `2026-12-06T08:28:48.211523+00:00`
- **Mode**: `live` | **Cases**: `120`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **G-Core Gate**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` | 80.83% | -5.84 pp | 100% / 0 | $0.068822 | 19.3% | $0.000000 | 938.2 | 500 | 2530 | 0/0 | 0.0% | 0.0% | **—** |
| `fixed-strong` | 86.67% | +0.00 pp | 100% / 0 | $0.355918 | 100.0% | $0.000000 | 3161.3 | 1796 | 9735 | 0/0 | 100.0% | 0.0% | **—** |
| `router-jev (balanced)` | 81.67% | -5.00 pp | 100% / 0 | $0.120487 | 33.9% | $0.006576 | 1494.5 | 733 | 3202 | 203/250 | 4.2% | 0.0% | **PASS** |
| `random (4.2% strong)` | 81.08% | -5.59 pp | 100% / 0 | $0.080880 | 22.7% | $0.000000 | 1031.6 | — | — | 0/0 | 4.2% | 0.0% | **—** |
| `oracle` | 86.67% | +0.00 pp | 100% / 0 | $0.104910 | 29.5% | $0.000000 | 1199.1 | 547 | 3016 | 0/0 | 5.8% | 0.0% | **—** |

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 110/120 (91.7%) | 6/120 (5.0%) | 4/120 (3.3%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: |
| `biology` | 9 | 88.9% | 88.9% | 88.9% | 0.0% |
| `business` | 9 | 66.7% | 77.8% | 66.7% | 0.0% |
| `chemistry` | 9 | 100.0% | 100.0% | 100.0% | 0.0% |
| `computer science` | 9 | 88.9% | 88.9% | 88.9% | 0.0% |
| `economics` | 9 | 77.8% | 88.9% | 77.8% | 0.0% |
| `engineering` | 9 | 77.8% | 88.9% | 77.8% | 33.3% |
| `health` | 9 | 66.7% | 66.7% | 66.7% | 0.0% |
| `history` | 9 | 77.8% | 88.9% | 77.8% | 0.0% |
| `law` | 8 | 62.5% | 75.0% | 62.5% | 0.0% |
| `math` | 8 | 87.5% | 87.5% | 87.5% | 12.5% |
| `other` | 8 | 87.5% | 87.5% | 87.5% | 0.0% |
| `philosophy` | 8 | 100.0% | 100.0% | 100.0% | 0.0% |
| `physics` | 8 | 62.5% | 87.5% | 75.0% | 12.5% |
| `psychology` | 8 | 87.5% | 87.5% | 87.5% | 0.0% |
