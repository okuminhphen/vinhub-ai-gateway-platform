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

## 5. Kết quả thực tế đã xác minh (MMLU-Pro 420 câu)

Cấu hình: `fixed-cheap = gemini-3.5-flash-lite`, `fixed-strong = gpt-5.4` (`reasoning_effort="low"`), `router-jev (balanced · 0.7/0.2/0.1)` dùng `jev-1.14.0`:

| Split | Cases | Fixed-Cheap | Fixed-Strong | Router-Jev (`balanced`) | Tiết kiệm Cost vs Strong | p50 / p95 (Jev vs Strong) | Jev p50/p95 | Fallback | G-Core | Report |
| --- | ---: | :---: | :---: | :---: | ---: | :---: | :---: | ---: | :---: | --- |
| `dev` | 120 | 80.83% | 86.67% | **81.67%** (-5.00 pp) | **66.1%** | 733/3202 ms vs 1796/9735 ms | 203/250 ms | 0.0% | **PASS** | [dev REPORT.md](../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) |
| `public-test` | 300 | 80.33% | 85.00% | **81.00%** (-4.00 pp) | **62.0%** | 734/3639 ms vs 1843/8889 ms | 203/219 ms | 0.0% | **PASS** | [public-test REPORT.md](../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) |

## 6. Đầu ra báo cáo

Mỗi lượt chạy ghi vào `eval/results/jev-public-benchmark/<dataset>_<split>_<mode>/`:
- `fixed_cheap.jsonl`, `fixed_strong.jsonl`, `jev_<strategy>.jsonl`: log chi tiết từng ca (được `.gitignore` bỏ qua khi commit).
- `report.json`: số liệu đầy đủ (Quality, Total/Gen/Jev Cost, Mean/p50/p95 Latency, Jev p50/p95, % Strong, Fallback %, Routing Audit vs Oracle, G-Core, breakdown theo lĩnh vực).
- `REPORT.md`: bảng tổng hợp Markdown sẵn sàng đưa vào báo cáo.

## 7. Kiểm thử đơn vị

```powershell
python -m pytest eval/test_jev_public_benchmark.py -v
```
