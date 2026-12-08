# Dynamic Jev Smart Routing Benchmark Report — `mmlu-pro` (public-test)

- **Generated at**: `2026-12-08T02:14:48.534800+00:00`
- **Mode**: `live` | **Cases**: `300`
- **Models**: `fixed-cheap = gpt-4o-mini`, `fixed-strong = gpt-5.4`
- **Mô tả model**: `production`
- **Miền chất lượng quan sát từ dev**: `knowledge`
- **G-Core lịch sử**: Quality ≥ `fixed-strong` -5.0 pp, Total Cost ≤ 70% of `fixed-strong`, Coverage ≥ 98%

## Tổng hợp (Quality · Cost · Latency · p50/p95)

| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core | AUC cheap sai (n) | Δ vs matched random, bootstrap 95% (pp) |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |
| `fixed-cheap` | 36.33% | -48.67 pp | 100% / 0 | $0.009676 | 1.1% | $0.000000 | 949.9 | 781 | 1155 | 0/0 | 0.0% | 0.0% | **—** | — | — |
| `fixed-strong` | 85.00% | +0.00 pp | 100% / 0 | $0.883222 | 100.0% | $0.000000 | 3161.2 | 1843 | 8889 | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `fixed gemini-3.5-flash-lite` | 80.33% | -4.67 pp | 100% / 0 | $0.176590 | 20.0% | $0.000000 | 926.4 | 531 | 2608 | 0/0 | — | — | **—** | — | — |
| `router-jev (balanced)` | 36.67% | -48.33 pp | 100% / 0 | $0.063709 | 7.2% | $0.016159 | 1346.2 | 1047 | 1577 | 265/328 | 0.7% | 0.0% | **FAIL (Quality)** | 0.611 (300) | +0.01 [-0.47, +0.50] |
| `router-jev (binary @ tau=0.70)` | 78.33% | -6.67 pp | 100% / 0 | $0.856975 | 97.0% | $0.011928 | 3408.4 | 2109 | 9296 | 266/344 | 84.0% | 0.0% | **FAIL (Quality+Cost)** | 0.605 (300) | +1.12 [-1.05, +3.45] |
| `router-jev (choice_suitability_balanced)` | 85.00% | +0.00 pp | 100% / 0 | $0.897003 | 101.6% | $0.013780 | 3427.3 | 2109 | 9139 | 265/296 | 100.0% | 0.0% | **FAIL (Cost)** | 0.531 (300) | +0.00 [+0.00, +0.00] |
| `random (0.7% strong) matched to balanced` | 36.66% | -48.34 pp | 100% / 0 | $0.015500 | 1.8% | $0.000000 | 964.6 | — | — | 0/0 | 0.7% | 0.0% | **—** | — | — |
| `random (84.0% strong) matched to binary @ tau=0.70` | 77.21% | -7.79 pp | 100% / 0 | $0.743455 | 84.2% | $0.000000 | 2807.4 | — | — | 0/0 | 84.0% | 0.0% | **—** | — | — |
| `random (100.0% strong) matched to choice_suitability_balanced` | 85.00% | +0.00 pp | 100% / 0 | $0.883222 | 100.0% | $0.000000 | 3161.2 | — | — | 0/0 | 100.0% | 0.0% | **—** | — | — |
| `oracle` | 88.33% | +3.33 pp | 100% / 0 | $0.429233 | 48.6% | $0.000000 | 1973.8 | 1063 | 5578 | 0/0 | 52.0% | 0.0% | **—** | — | — |

**Ngưỡng khóa từ dev**: 0.70  
**Kết quả public-test**: FAIL

## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)

| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |
| --- | ---: | ---: | ---: |
| `router-jev (balanced)` | 144/300 (48.0%) | 155/300 (51.7%) | 0/300 (0.0%) |
| `router-jev (binary @ tau=0.70)` | 162/300 (54.0%) | 21/300 (7.0%) | 86/300 (28.7%) |
| `router-jev (choice_suitability_balanced)` | 156/300 (52.0%) | 0/300 (0.0%) | 109/300 (36.3%) |

## Chi tiết theo lĩnh vực (Category Breakdown)

| Category | Cases | Fixed-Cheap (%) | Fixed-Strong (%) | Jev (balanced) (%) | Jev (balanced) % Strong | Jev (binary @ tau=0.70) (%) | Jev (binary @ tau=0.70) % Strong | Jev (choice_suitability_balanced) (%) | Jev (choice_suitability_balanced) % Strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `biology` | 21 | 47.6% | 95.2% | 47.6% | 0.0% | 81.0% | 81.0% | 95.2% | 100.0% |
| `business` | 21 | 14.3% | 95.2% | 14.3% | 0.0% | 76.2% | 76.2% | 95.2% | 100.0% |
| `chemistry` | 21 | 14.3% | 95.2% | 14.3% | 0.0% | 95.2% | 100.0% | 95.2% | 100.0% |
| `computer science` | 21 | 42.9% | 71.4% | 42.9% | 0.0% | 71.4% | 85.7% | 71.4% | 100.0% |
| `economics` | 21 | 47.6% | 85.7% | 47.6% | 0.0% | 85.7% | 81.0% | 85.7% | 100.0% |
| `engineering` | 21 | 14.3% | 85.7% | 19.1% | 9.5% | 81.0% | 95.2% | 85.7% | 100.0% |
| `health` | 21 | 14.3% | 76.2% | 14.3% | 0.0% | 66.7% | 90.5% | 76.2% | 100.0% |
| `history` | 21 | 42.9% | 76.2% | 42.9% | 0.0% | 76.2% | 90.5% | 76.2% | 100.0% |
| `law` | 22 | 36.4% | 77.3% | 36.4% | 0.0% | 77.3% | 100.0% | 77.3% | 100.0% |
| `math` | 22 | 18.2% | 86.4% | 18.2% | 0.0% | 68.2% | 81.8% | 86.4% | 100.0% |
| `other` | 22 | 68.2% | 95.5% | 68.2% | 0.0% | 86.4% | 63.6% | 95.5% | 100.0% |
| `philosophy` | 22 | 54.5% | 72.7% | 54.5% | 0.0% | 68.2% | 81.8% | 72.7% | 100.0% |
| `physics` | 22 | 31.8% | 90.9% | 31.8% | 0.0% | 77.3% | 72.7% | 90.9% | 100.0% |
| `psychology` | 22 | 59.1% | 86.4% | 59.1% | 0.0% | 86.4% | 77.3% | 86.4% | 100.0% |
