# Dynamic Jev Smart Routing — Public Benchmark Guide (AIP-01)

> **Kết quả lịch sử của router Jev.** Runner và số liệu dưới đây đo Jev trên MMLU-Pro, MATH-500 và HumanEval+ (06–07/12/2026). Router đang chạy từ 10/12/2026 là router IRT v3; kết quả của nó ở [docs/g3/evaluation-metrics.md](g3/evaluation-metrics.md#router-irt-v3-đang-chạy) và [router/docs/v3/ket_qua_v3.md](../router/docs/v3/ket_qua_v3.md).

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

## 3. Chạy thử offline (`--mode mock`, không tốn API key)

```powershell
python -m eval.run_jev_public_benchmark run mmlu-pro --split dev --mode mock --limit 24 --strategies balanced
```

## 4. Chạy thật (`--mode live`) trên MMLU-Pro

Mặc định dùng `fixed-cheap = gemini-3.5-flash-lite` (\$0.30 / \$2.50), `fixed-strong = gpt-5.4` (\$2.50 / \$15.00), và `router-jev (balanced)` có `BudgetLedger` chống vượt trần và tự động `--resume` nếu gián đoạn:

```powershell
# Bước 1: Pilot trên tập dev (120 câu)
python -m eval.run_jev_public_benchmark run mmlu-pro --split dev --mode live `
  --cheap-model gemini-3.5-flash-lite --strong-model gpt-5.4 --strong-reasoning-effort low `
  --strategies balanced --fixed-budget 1.50 --jev-budget 0.25

# Bước 2: Chạy chính thức trên tập public-test (300 câu)
python -m eval.run_jev_public_benchmark run mmlu-pro --split public-test --mode live `
  --cheap-model gemini-3.5-flash-lite --strong-model gpt-5.4 --strong-reasoning-effort low `
  --strategies balanced --fixed-budget 2.00 --jev-budget 0.25
```

> **Lưu ý**: Bước `collect-jev` chạy theo cơ chế **Matrix Replay** trên kết quả `fixed_cheap.jsonl` và `fixed_strong.jsonl` đã thu, cộng trực tiếp `routing_cost_usd` (`$0.042 / 1M input tokens` theo giá TypeSafe Jev) và `routing_latency_ms` của Jev — vừa tiết kiệm ~50% chi phí LLM đích vừa loại bỏ nhiễu sinh ngẫu nhiên khi so sánh.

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
- `fixed_cheap.jsonl`, `fixed_strong.jsonl`, `jev_<strategy>.jsonl`: log chi tiết từng ca (được `.gitignore` bỏ qua khi commit).
- `report.json`: số liệu đầy đủ (Quality, Total/Gen/Jev Cost, Mean/p50/p95 Latency, Jev p50/p95, % Strong, Fallback %, Routing Audit vs Oracle, G-Core, breakdown theo lĩnh vực).
- `REPORT.md`: bảng tổng hợp Markdown sẵn sàng đưa vào báo cáo.

## 7. Kiểm thử đơn vị

```powershell
python -m pytest eval/test_jev_public_benchmark.py -v
```
