# Dynamic Jev Smart Routing — Public Benchmark Guide (AIP-01)

Standalone benchmark runner ([eval/run_jev_public_benchmark.py](../eval/run_jev_public_benchmark.py)) để đánh giá **`fixed-cheap`**, **`fixed-strong`**, **`router-jev`** (theo một hoặc nhiều strategy của `SmartRoutingObjective`) và mốc tham chiếu **`oracle`** trên 3 bộ công khai:

| Dataset | Tổng số câu | Dev / Public-Test | Trần output token | Cách chấm |
| --- | ---: | :---: | ---: | --- |
| **MMLU-Pro** | 420 | 120 / 300 | 2.048 | Exact option letter A–J |
| **MATH-500** | 500 | 100 / 400 | 4.096 | Exact / symbolic math |
| **HumanEval+** | 164 | 44 / 120 | 2.048 | Docker EvalPlus sandbox (`pass@1`) |

## 1. Cấu hình API keys trong `.env`

Runner tự động đọc `.env` ở thư mục gốc worktree (hoặc biến môi trường shell) mà không cần dựng PostgreSQL hay FastAPI Gateway:

```env
GEMINI_API_KEY=...
OPENAI_API_KEY=...

# Jev provider: "typesafe" hoặc "openrouter"
JEV_PROVIDER=typesafe
TYPESAFE_API_KEY=...
# Hoặc nếu dùng OpenRouter:
# JEV_PROVIDER=openrouter
# OPENROUTER_API_KEY=...
# JEV_BASE_URL=https://openrouter.ai/api/alpha/decisions
```

## 2. Tải & chuẩn bị dữ liệu MMLU-Pro (420 câu)

```powershell
New-Item -ItemType Directory -Force data/public/mmlu-pro
python -c "from datasets import load_dataset; load_dataset('TIGER-Lab/MMLU-Pro', split='test').to_json('data/public/mmlu-pro/source.jsonl', force_ascii=False)"
python -m eval.public_benchmark_data mmlu-pro --source data/public/mmlu-pro/source.jsonl
```

## 3. Chạy thử offline

```powershell
python -m eval.run_jev_public_benchmark run mmlu-pro --split dev --mode mock --limit 24 `
  --cheap-model gpt-4o-mini --strong-model gpt-5.4 --strong-reasoning-effort low `
  --routing-modes choice,choice_suitability,binary_escalation --description-source production `
  --output-dir (Join-Path $env:TEMP 'p135-jev-mmlu-mock')

python -m eval.run_jev_public_benchmark sweep --output-dir (Join-Path $env:TEMP 'p135-jev-mmlu-mock')
```

Runner mặc định chạy `choice` với prompt và cách xếp hạng hiện hành. Thêm `choice_suitability` để đo prompt chỉ chấm năng lực với cùng bộ xếp hạng. Thêm `binary_escalation` để hỏi xác suất model rẻ trả lời đúng và đầy đủ (`p_cheap_correct`). Nếu xác suất nhỏ hơn ngưỡng, runner chọn model mạnh. Ngưỡng ban đầu trên dev là `0.50` và có thể chỉnh bằng `--escalation-threshold`. Kết quả binary trong báo cáo dev dùng ngưỡng tìm được từ ma trận. Cả ba biến thể phát lại cùng ma trận đáp án và cộng riêng chi phí, độ trễ của Jev.

`--description-source production` dùng mô tả từ `metadata_resolver` với catalog cục bộ. `benchmark` dùng mô tả có sẵn của runner. Báo cáo ghi nguồn và mô tả đã gửi. Các biến thể mới nhận tỷ lệ đúng trên ca dev đã chấm trong miền tương ứng (`knowledge`, `math`, `code`) qua `performance_by_model`. Điểm này tách khỏi mô tả và được khóa cùng cấu hình dev khi chạy public-test.

## 4. Pilot live cho GPT-4o mini và GPT-5.4

GPT-4o mini dùng `temperature=0.0`, giá input/output **$0.15 / $0.60** trên 1 triệu token. GPT-5.4 dùng giá **$2.50 / $15.00**. Ma trận GPT-5.4 cũ dùng `reasoning_effort=low`. Khi thu ma trận mới, bỏ `--reuse-strong-from` và dùng `--strong-reasoning-effort medium` trên cả hai split. Mỗi cấu hình dùng thư mục đầu ra riêng.

Chạy tại gốc worktree mới sau khi đã cấu hình key OpenAI và Jev. Hai lệnh dưới đây đọc dữ liệu, ma trận GPT-5.4 và ma trận đối chứng Gemini từ worktree benchmark trước.

```powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$old = Join-Path $env:USERPROFILE '.gemini\antigravity\worktrees\P-135\dynamic_jev_benchmark_architecture'
$data = Join-Path $old 'data\public'
$matrix = Join-Path $old 'eval\results\jev-public-benchmark'
$out = 'eval/results/jev-public-benchmark'
$shared = @('--mode', 'live', '--data-root', $data, '--cheap-model', 'gpt-4o-mini',
  '--strong-model', 'gpt-5.4', '--strong-reasoning-effort', 'low',
  '--routing-modes', 'choice,choice_suitability,binary_escalation',
  '--description-source', 'production', '--fixed-budget', '0.50',
  '--jev-budget', '0.25', '--max-cost-per-request', '0.08')

# MMLU-Pro dev (120 câu)
$mmlu = Join-Path $matrix 'mmlu-pro_dev_live_v2'
python -m eval.run_jev_public_benchmark run mmlu-pro --split dev @shared `
  --reuse-strong-from $mmlu --reuse-gemini-from $mmlu `
  --output-dir (Join-Path $out 'mmlu-pro_dev_4omini_54_low')

# MATH-500 dev (100 câu)
$math = Join-Path $matrix 'math-500_dev_live_v2'
python -m eval.run_jev_public_benchmark run math-500 --split dev @shared `
  --reuse-strong-from $math --reuse-gemini-from $math `
  --output-dir (Join-Path $out 'math-500_dev_4omini_54_low')
```

Thêm `--env-file <đường dẫn>` nếu dùng tệp cấu hình nằm ngoài worktree. Cờ tái sử dụng kiểm tra dataset, split, ca, model, giá, giới hạn output và cấu hình reasoning trước khi chép hàng vào thư mục mới. Khi chạy GPT-4o mini, runner tự thu hàng đối chứng Gemini nếu bỏ `--reuse-gemini-from`. `--reuse-cheap-from` chép ma trận của chính model rẻ theo cùng các kiểm tra đó; nhánh đã tái sử dụng không cần API key và không gọi nhà cung cấp. Chạy lại đúng lệnh và thư mục để tiếp tục lượt bị gián đoạn.

Báo cáo dev quét `τ=0.05…0.95` theo bước 0.05 trực tiếp từ JSONL. Với mỗi biên −5 pp và −3 pp so với fixed-strong, runner tìm cấu hình có tổng chi phí thấp nhất trong số các ngưỡng đạt biên. Ngưỡng khóa `τ*` mặc định dùng biên −5 pp; `--lock-margin 3` chọn biên −3 pp. Mốc khác mặc định được ghi vào cấu hình và vào khóa dev, nên lượt public-test phải truyền cùng giá trị. Khi ngưỡng thắng không leo thang ca nào, báo cáo ghi rõ model rẻ một mình đã thỏa mốc và cổng dev dừng lại. Mỗi dòng random dùng đúng số lượt Strong của router tương ứng. Báo cáo tính AUC cho nhãn cheap sai trên các ca có điểm hợp lệ và bootstrap ghép cặp 95% cho chênh lệch độ chính xác so với kỳ vọng random trên cùng ma trận. Kết quả dev là số liệu thăm dò trên tập chọn ngưỡng.

Chỉ chạy `--split public-test` khi `threshold_evaluation.can_run_public_test` là `true` trên **dataset tương ứng**. Cổng dev yêu cầu AUC > 0,60 và độ chính xác của binary tại `τ*` cao hơn random cùng số lượt Strong. Dùng cùng cấu hình, chọn thư mục output mới và thêm `--locked-dev-report <dev-output>/report.json`. Nếu tái sử dụng, trỏ hai cờ reuse đến thư mục ma trận **public-test** tương ứng. Runner dùng một ngưỡng đã khóa trên toàn bộ split. Public-test đạt khi cận dưới bootstrap 95% lớn hơn 0.

### 4.1. Kết quả cặp GPT-4o mini ↔ GPT-5.4 (08/12/2026)

Cấu hình: `gpt-4o-mini` ↔ `gpt-5.4` (`reasoning_effort="low"`), mô tả `production`, ba chế độ `choice,choice_suitability,binary_escalation`, Jev `jev-1.14.0`. Ma trận GPT-5.4 lấy lại từ lượt chạy trước. Ngưỡng `τ* = 0,70` được chọn trên dev rồi khóa cho public-test. Cột "Hơn random" là chênh lệch độ chính xác so với random có cùng số lượt Strong, kèm bootstrap 95%.

| Dataset / Split | Cases | Fixed-Cheap | Fixed-Strong | Binary @ τ=0,70 | % Strong | % Cost vs Strong | AUC | Hơn random (pp) | Kết quả | Report |
| --- | ---: | :---: | :---: | :---: | ---: | ---: | ---: | :---: | :---: | --- |
| **MMLU-Pro** `dev` | 120 | 42.50% | 86.67% | 82.50% (-4.17 pp) | 87.5% | 99.1% | 0.662 | +1.35 [-1.67, +4.27] | Cổng dev mở | [report](../eval/results/jev-public-benchmark/mmlu-pro_dev_4omini_54_low/REPORT.md) |
| **MATH-500** `dev` | 100 | 63.00% | 83.00% | 79.00% (-4.00 pp) | 39.0% | 68.7% | 0.812 | +8.20 [+3.70, +12.52] | Cổng dev mở | [report](../eval/results/jev-public-benchmark/math-500_dev_4omini_54_low/REPORT.md) |
| **MMLU-Pro** `public-test` | 300 | 36.33% | 85.00% | 78.33% (-6.67 pp) | 84.0% | 97.0% | 0.605 | +1.12 [-1.05, +3.45] | **FAIL** | [report](../eval/results/jev-public-benchmark/mmlu-pro_public-test_4omini_54_low/REPORT.md) |
| **MATH-500** `public-test` | 400 | 72.75% | 89.00% | 85.75% (-3.25 pp) | 37.8% | 69.1% | 0.777 | +6.87 [+4.73, +9.06] | Tiêu chí thống kê thỏa; nhãn runner `INSUFFICIENT_DATA` | [report](../eval/results/jev-public-benchmark/math-500_public-test_4omini_54_low/REPORT.md) |

Ghi chú cho lượt MATH-500 `public-test`:

- Đối chứng `fixed gemini-3.5-flash-lite` không thu được. Key Gemini dùng cho lượt chạy thuộc gói miễn phí, giới hạn 500 request/ngày cho model này, và hạn mức đã hết trước khi lượt chạy bắt đầu.
- `fixed_gemini.jsonl` của lượt này có 400 dòng `provider_error`: 141 dòng là lỗi 429 thật, 259 dòng được thêm tay với `error` bắt đầu bằng `not_run:` và không có lượt gọi nào tương ứng. Dòng `fixed gemini-3.5-flash-lite` trong báo cáo vì thế là 0% với 400 lỗi và không phải số đo chất lượng.
- Bước Jev chạy bằng `collect-jev` rồi `report` với cùng cấu hình khóa, sau khi dừng `run` ở bước thu đối chứng.
- Nhãn `INSUFFICIENT_DATA` chỉ đến từ việc thiếu đối chứng. Tiêu chí đã đăng ký trước (cận dưới bootstrap 95% lớn hơn 0) được thỏa với +6,87 [+4,73, +9,06]. Báo cáo được giữ nguyên như runner sinh ra.

Hạn chế đã biết: khi model rẻ là `gpt-4o-mini`, `collect-jev` đòi `fixed_gemini.jsonl` có đủ mọi ca, kể cả khi chạy `--arms cheap,strong`. Thiếu đối chứng sẽ chặn bước Jev và đổi nhãn public-test thành `INSUFFICIENT_DATA`. Logic cổng chưa được sửa.

Nhận xét từ bốn lượt:

- `choice_suitability` chọn model mạnh ở 100% số ca trên cả bốn lượt, nên không tiết kiệm chi phí.
- `choice` với cách xếp hạng hiện hành leo thang rất ít trên public-test: 0,7% số ca MMLU-Pro (36,67% đúng) và 13,5% số ca MATH-500 (81,00% đúng, hơn random +6,06 [+4,12, +8,11]).
- Điểm của Jev phân biệt được ca khó trên MATH-500 (AUC 0,77–0,82) và gần như không phân biệt được trên MMLU-Pro (AUC 0,60–0,66).
- Trên MMLU-Pro `public-test`, `fixed gemini-3.5-flash-lite` đạt 80,33% ở 20,0% chi phí của `fixed-strong`, cao hơn mọi nhánh Jev của cặp này.

Public-test của cặp này đã dùng xong. Không chọn lại ngưỡng rồi chạy lại trên hai tập đó.

### 4.2. Đo binary trên cặp production Gemini 3.5 Flash-Lite ↔ GPT-5.4

Đăng ký trước, ghi ngày 08/12/2026, trước mọi lượt gọi Jev cho cặp này ở chế độ binary:

- Mốc khóa là `--lock-margin 3`. Với mốc mặc định 5 pp, "luôn Flash-Lite" đã gần đạt hoặc đạt sẵn: −5,83 pp (MMLU-Pro `dev`), −2,00 pp (MATH-500 `dev`), −4,67 pp (MMLU-Pro `public-test`).
- Ba chế độ định tuyến, mô tả `production`, cùng cổng dev (AUC > 0,60 và hơn random) và cùng tiêu chí public-test (cận dưới bootstrap 95% lớn hơn 0).
- Ma trận của cả hai model lấy lại bằng `--reuse-cheap-from` và `--reuse-strong-from`, nên chỉ phát sinh lượt gọi Jev.
- Public-test chỉ chạy cho MMLU-Pro và chỉ khi cổng dev mở. Ma trận Flash-Lite của MATH-500 `public-test` mới có 78/400 ca được chấm nên chưa dùng được.

```powershell
$old = Join-Path $env:USERPROFILE '.gemini\antigravity\worktrees\P-135\dynamic_jev_benchmark_architecture'
$data = Join-Path $old 'data\public'
$matrix = Join-Path $old 'eval\results\jev-public-benchmark'
$out = 'eval/results/jev-public-benchmark'
$shared = @('--mode', 'live', '--data-root', $data, '--cheap-model', 'gemini-3.5-flash-lite',
  '--strong-model', 'gpt-5.4', '--strong-reasoning-effort', 'low',
  '--routing-modes', 'choice,choice_suitability,binary_escalation',
  '--description-source', 'production', '--lock-margin', '3',
  '--fixed-budget', '0.10', '--jev-budget', '0.10', '--max-cost-per-request', '0.08')

# MMLU-Pro dev (120 câu, 360 lượt gọi Jev)
$mmlu = Join-Path $matrix 'mmlu-pro_dev_live_v2'
python -m eval.run_jev_public_benchmark run mmlu-pro --split dev @shared `
  --reuse-cheap-from $mmlu --reuse-strong-from $mmlu `
  --output-dir (Join-Path $out 'mmlu-pro_dev_flashlite_54_low')

# MATH-500 dev (100 câu, 300 lượt gọi Jev)
$math = Join-Path $matrix 'math-500_dev_live_v2'
python -m eval.run_jev_public_benchmark run math-500 --split dev @shared `
  --reuse-cheap-from $math --reuse-strong-from $math `
  --output-dir (Join-Path $out 'math-500_dev_flashlite_54_low')
```

Kết quả dev (chạy live 08/12/2026 sau khi mốc khóa đã được commit; 660 lượt gọi Jev, khoảng 0,03 USD, không có lượt gọi model trả lời nào):

| Dataset / Split | Cases | Fixed-Cheap | Fixed-Strong | Cheap sai / chỉ Strong đúng | `choice` | Binary tại τ\* | % Strong | % Cost vs Strong | AUC binary | Hơn random (pp) | Cổng dev | Report |
| --- | ---: | :---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | :---: | :---: | --- |
| **MMLU-Pro** `dev` | 120 | 80.83% | 86.67% | 23 / 7 | 80.83% (0.8% Strong, AUC 0.606) | 84.17% (-2.50 pp) @ τ=0,85 | 35.8% | 76.0% | 0.724 | +1.24 [-0.75, +3.60] | Mở | [report](../eval/results/jev-public-benchmark/mmlu-pro_dev_flashlite_54_low/REPORT.md) |
| **MATH-500** `dev` | 100 | 81.00% | 83.00% | 19 / 6 | 80.00% (8.0% Strong, AUC 0.621) | 81.00% (-2.00 pp) @ τ=0,05 | 0.0% | 24.4% | 0.611 | +0.00 | Dừng | [report](../eval/results/jev-public-benchmark/math-500_dev_flashlite_54_low/REPORT.md) |

- MMLU-Pro `dev`: điểm binary xếp hạng được ca Flash-Lite trả lời sai (AUC 0,724), nhưng để đạt mốc 3 pp phải gọi model mạnh ở 35,8% số ca cho 4 ca đúng thêm. Chi phí 76,0% vượt trần 70% của G-Core, và khoảng tin cậy của mức hơn random còn chứa 0.
- MATH-500 `dev`: luôn dùng Flash-Lite đã thỏa cả hai mốc, nên ngưỡng thắng không leo thang ca nào và cổng dev dừng. Ở các ngưỡng 0,70–0,85, leo thang còn cho kết quả bằng hoặc thấp hơn luôn dùng Flash-Lite.
- `choice_suitability` vẫn chọn model mạnh ở 100% số ca trên cả hai tập.
- Dư địa của cặp này nhỏ: chỉ 7/120 và 6/100 ca mà model mạnh đúng còn Flash-Lite sai.

Kết quả MMLU-Pro `public-test` (chạy live 08/12/2026 một lần, ngưỡng khóa `τ = 0,85`, mốc 3 pp, 900 lượt gọi Jev, khoảng 0,04 USD):

| Arm | Quality | Δ vs Strong | % Strong | % Cost vs Strong | G-Core | AUC | Hơn random (pp) |
| --- | ---: | ---: | ---: | ---: | :---: | ---: | :---: |
| `fixed-cheap` (Flash-Lite) | 80.33% | -4.67 pp | 0.0% | 20.0% | — | — | — |
| `fixed-strong` (GPT-5.4) | 85.00% | +0.00 pp | 100.0% | 100.0% | — | — | — |
| `router-jev (balanced)` | 80.67% | -4.33 pp | 1.3% | 26.4% | PASS | 0.533 | +0.27 [-0.10, +0.95] |
| `router-jev (binary @ tau=0.85)` | 82.67% | -2.33 pp | 32.7% | 73.8% | FAIL (Cost) | 0.646 | +0.81 [-1.29, +2.91] |
| `router-jev (choice_suitability_balanced)` | 85.00% | +0.00 pp | 100.0% | 101.6% | FAIL (Cost) | 0.412 | +0.00 |
| `oracle` | 89.00% | +4.00 pp | 8.7% | 29.4% | — | — | — |

**Kết quả public-test: FAIL.** Cận dưới bootstrap của binary là −1,29, không lớn hơn 0. [Report](../eval/results/jev-public-benchmark/mmlu-pro_public-test_flashlite_54_low/REPORT.md)

- Binary thêm 7 ca đúng so với luôn Flash-Lite (248 so với 241/300) nhưng gọi model mạnh ở 98 ca, đưa chi phí lên 73,8% và vượt trần 70% của G-Core. Random cùng số lượt Strong đã đạt 81,86%.
- AUC giảm từ 0,724 trên dev xuống 0,646 trên public-test.
- `choice` đạt G-Core chỉ vì luôn Flash-Lite đã đạt sẵn: nó leo thang 4/300 ca.
- Kết luận cho cặp production: trên MMLU-Pro (dev và public-test) và MATH-500 (dev), chưa có biến thể Jev nào cho mức cải thiện phân biệt được với random. Dư địa lý thuyết (oracle) là +8,67 pp so với luôn Flash-Lite ở 29,4% chi phí.

Public-test MMLU-Pro của cặp này đã dùng xong. Không chọn lại ngưỡng rồi chạy lại trên tập đó.


## 5. Kết quả thực tế đã xác minh (3 bộ công khai · 684 câu live · 5/5 split PASS G-Core)

Cấu hình chuẩn: `fixed-cheap = gemini-3.5-flash-lite` (`$0.30 / $2.50`), `fixed-strong = gpt-5.4` (`$2.50 / $15.00`, `reasoning_effort="low"`), `router-jev` dùng TypeSafe `jev-1.14.0` (`$0.042 / 1M input tokens`). Toàn bộ **684/684 câu** (`948` lượt gọi Jev live) đạt **100% coverage, 0 lỗi provider, 0.0% fallback**:

| Dataset / Split | Cases | Fixed-Cheap | Fixed-Strong | Router-Jev (`balanced`) | Router-Jev (`quality_optimized`) | Tiết kiệm Cost (`balanced`) | p50 / p95 (`balanced` vs Strong) | Jev p50/p95 | G-Core | Report |
| --- | ---: | :---: | :---: | :---: | :---: | ---: | :---: | :---: | :---: | --- |
| **MMLU-Pro** `dev` | 120 | 80.83% | 86.67% | **81.67%** (-5.00 pp) | — | **66.1%** | 733/3202 ms vs 1796/9735 ms | 203/250 ms | **PASS** | [mmlu dev](../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) |
| **MMLU-Pro** `public-test` | 300 | 80.33% | 85.00% | **81.00%** (-4.00 pp) | — | **62.0%** | 734/3639 ms vs 1843/8889 ms | 203/219 ms | **PASS** | [mmlu test](../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) |
| **MATH-500** `dev` | 100 | 81.00% | 83.00% | **80.00%** (-3.00 pp) | **81.00%** (-2.00 pp, -38.1% cost) | **46.2%** | 1812/19312 ms vs 4844/19109 ms | 203/233 ms | **PASS** | [math dev](../eval/results/jev-public-benchmark/math-500_dev_live_v2/REPORT.md) |
| **HumanEval+** `dev` | 44 | 95.45% | 95.45% | **95.45%** (+0.00 pp) | **95.45%** (+0.00 pp, -65.4% cost) | **65.5%** | 1656/2468 ms vs 2812/7890 ms | 203/250 ms | **PASS** | [he+ dev](../eval/results/jev-public-benchmark/humaneval-plus_dev_live/REPORT.md) |
| **HumanEval+** `public-test` | 120 | 87.50% | 90.83% | **87.50%** (-3.33 pp) | **88.33%** (-2.50 pp, -62.8% cost) | **66.6%** | 1686/2717 ms vs 2953/4750 ms | 203/250 ms | **PASS** | [he+ test](../eval/results/jev-public-benchmark/humaneval-plus_public-test_live/REPORT.md) |

- **Tổng hợp 684 ca (`balanced` vs `fixed-strong`)**: tổng chi phí `router-jev (balanced)` là `$1.087652` so với `$2.620550` của `fixed-strong` (**41.5%**, tiết kiệm gộp **58.5%**); giảm độ trễ trung vị `p50` từ **41.1% đến 62.6%** trên cả 5 split.

## 6. Đầu ra báo cáo

Mỗi lượt chạy ghi vào `eval/results/jev-public-benchmark/<dataset>_<split>_<mode>/`:
- `fixed_cheap.jsonl`, `fixed_strong.jsonl`, `fixed_gemini.jsonl` (đối chứng của GPT-4o mini), `jev_<strategy>.jsonl` (choice), `jev_choice_suitability_<strategy>.jsonl` và `jev_binary_escalation.jsonl` (có `p_cheap_correct`) lưu kết quả từng ca.
- `routing_experiment.json` ghi cấu hình mô tả, điểm dev, hash prompt và thông tin khóa ngưỡng.
- `report.json`: số liệu đầy đủ (Quality, Total/Gen/Jev Cost, Mean/p50/p95 Latency, Jev p50/p95, % Strong, Fallback %, Routing Audit vs Oracle, G-Core, breakdown theo lĩnh vực).
- `REPORT.md`: bảng tổng hợp Markdown sẵn sàng đưa vào báo cáo.

## 7. Kiểm thử đơn vị

```powershell
python -m pytest eval/test_jev_public_benchmark.py -v
```
