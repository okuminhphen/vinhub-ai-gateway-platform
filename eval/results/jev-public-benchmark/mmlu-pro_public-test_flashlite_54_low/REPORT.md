# Dynamic Jev Smart Routing Benchmark Report — `mmlu-pro` (public-test)

- **Generated at**: `2026-12-08T13:29:15.060279+00:00`
- **Mode**: `live` | **Cases**: `300`
- **Models**: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4`
- **Mô tả model**: `production`
- **Miền chất lượng quan sát từ dev**: `knowledge`
- **G-Core lịch sử**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core | AUC cheap sai (n) | Δ vs matched random, bootstrap 95% (pp) |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |
| `fixed-cheap` | 80.33% | -4.67 pp | 100% / 0 | $0.176590 | 20.0% | $0.000000 | 926.4 | 531 | 2608 | 0/0 | 0.0% | 0.0% | **—** | — | — |
| `fixed-strong` | 85.00% | +0.00 pp | 100% / 0 | $0.883222 | 100.0% | $0.000000 | 3161.2 | 1843 | 8889 | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `router-jev (balanced)` | 80.67% | -4.33 pp | 100% / 0 | $0.233570 | 26.4% | $0.016365 | 1279.1 | 765 | 2858 | 203/265 | 1.3% | 0.0% | **PASS** | 0.533 (300) | +0.27 [-0.10, +0.95] |
| `router-jev (binary @ tau=0.85)` | 82.67% | -2.33 pp | 100% / 0 | $0.651637 | 73.8% | $0.012218 | 2604.6 | 1091 | 8671 | 203/266 | 32.7% | 0.0% | **FAIL (Cost)** | 0.646 (300) | +0.81 [-1.29, +2.91] |
| `router-jev (choice_suitability_balanced)` | 85.00% | +0.00 pp | 100% / 0 | $0.897381 | 101.6% | $0.014158 | 3375.7 | 2062 | 9091 | 203/264 | 100.0% | 0.0% | **FAIL (Cost)** | 0.412 (300) | +0.00 [+0.00, +0.00] |
| `random (1.3% strong) matched to balanced` | 80.40% | -4.60 pp | 100% / 0 | $0.186012 | 21.1% | $0.000000 | 956.2 | — | — | 0/0 | 1.3% | 0.0% | **—** | — | — |
| `random (32.7% strong) matched to binary @ tau=0.85` | 81.86% | -3.14 pp | 100% / 0 | $0.407423 | 46.1% | $0.000000 | 1656.4 | — | — | 0/0 | 32.7% | 0.0% | **—** | — | — |
| `random (100.0% strong) matched to choice_suitability_balanced` | 85.00% | +0.00 pp | 100% / 0 | $0.883222 | 100.0% | $0.000000 | 3161.2 | — | — | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `oracle` | 89.00% | +4.00 pp | 100% / 0 | $0.259414 | 29.4% | $0.000000 | 1186.8 | 594 | 3203 | 0/0 | 8.7% | 0.0% | **—** | — | — |

**Ngưỡng khóa từ dev**: 0.85  
**Mốc khóa τ\***: kém `fixed-strong` tối đa 3 pp  
**Kết quả public-test**: FAIL

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 272/300 (90.7%) | 25/300 (8.3%) | 2/300 (0.7%) |
| `router-jev (binary @ tau=0.85)` | 202/300 (67.3%) | 13/300 (4.3%) | 70/300 (23.3%) |
| `router-jev (choice_suitability_balanced)` | 26/300 (8.7%) | 0/300 (0.0%) | 241/300 (80.3%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (binary @ tau=0.85) (%) | Jev (binary @ tau=0.85) % Strong | Jev (choice_suitability_balanced) (%) | Jev (choice_suitability_balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `biology` | 21 | 90.5% | 95.2% | 90.5% | 0.0% | 90.5% | 14.3% | 95.2% | 100.0% |
| `business` | 21 | 90.5% | 95.2% | 90.5% | 0.0% | 90.5% | 33.3% | 95.2% | 100.0% |
| `chemistry` | 21 | 85.7% | 95.2% | 85.7% | 0.0% | 90.5% | 42.9% | 95.2% | 100.0% |
| `computer science` | 21 | 66.7% | 71.4% | 66.7% | 0.0% | 71.4% | 28.6% | 71.4% | 100.0% |
| `economics` | 21 | 85.7% | 85.7% | 85.7% | 0.0% | 81.0% | 19.0% | 85.7% | 100.0% |
| `engineering` | 21 | 71.4% | 85.7% | 76.2% | 19.0% | 81.0% | 61.9% | 85.7% | 100.0% |
| `health` | 21 | 71.4% | 76.2% | 71.4% | 0.0% | 66.7% | 33.3% | 76.2% | 100.0% |
| `history` | 21 | 66.7% | 76.2% | 66.7% | 0.0% | 66.7% | 23.8% | 76.2% | 100.0% |
| `law` | 22 | 77.3% | 77.3% | 77.3% | 0.0% | 86.4% | 59.1% | 77.3% | 100.0% |
| `math` | 22 | 86.4% | 86.4% | 86.4% | 0.0% | 86.4% | 22.7% | 86.4% | 100.0% |
| `other` | 22 | 90.9% | 95.5% | 90.9% | 0.0% | 95.5% | 22.7% | 95.5% | 100.0% |
| `philosophy` | 22 | 68.2% | 72.7% | 68.2% | 0.0% | 72.7% | 36.4% | 72.7% | 100.0% |
| `physics` | 22 | 95.5% | 90.9% | 95.5% | 0.0% | 95.5% | 31.8% | 90.9% | 100.0% |
| `psychology` | 22 | 77.3% | 86.4% | 77.3% | 0.0% | 81.8% | 27.3% | 86.4% | 100.0% |
