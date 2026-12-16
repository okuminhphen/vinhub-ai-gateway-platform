# Báo cáo đánh giá & phê duyệt `PhungPolicy1` (`policy_v15`)

Báo cáo tổng hợp số liệu thực nghiệm trích trực tiếp từ PostgreSQL (`f05_runs`, `f05_gate_evidence`, `f05_case_results`, `f03_activations`, `requests`) cho quy trình tối ưu định tuyến đa nhà cung cấp của ứng dụng **`PhungAPP - IT Helpdesk`** (`app_cca4dbf2628d446aa28e7d59a5bbf405`).

- Dữ liệu thô tổng hợp các lượt chạy: [summary_runs.json](../../eval/results/f05-phungpolicy1-live/summary_runs.json)
- Biên bản cổng kiểm định hồi quy: [gate_evidence_v15.json](../../eval/results/f05-phungpolicy1-live/gate_evidence_v15.json)
- Ghi chú so sánh classifier baseline độc lập trước đó: [REPORT.md](../../eval/results/f05-route-quality/REPORT.md) · [Bằng chứng thủ công](manual-evidence.md)

---

## 1. Mục tiêu & cấu hình định tuyến đa nhà cung cấp (`PhungPolicy1 · policy_v15`)

- **Bài toán (AIP-01)**: Thay vì cố định mọi prompt vào một model đắt tiền (`gpt-5.4-mini`), Gateway phân loại độ khó tác vụ theo thời gian thực để đưa câu dễ sang model chi phí thấp, câu trung bình sang model cân bằng chi phí/tốc độ, câu khó hoặc câu độ tin cậy thấp sang model mạnh, kèm chuỗi fallback và che PII trước khi gọi provider ngoài.
- **Classifier**: `gpt-4o-mini` (`$0.15` input / `$0.60` output mỗi 1M token), `prompt_classifier_v2`, ngưỡng `confidence_threshold = 0.60`, fallback an toàn `uncertain_difficulty = hard`.
- **Bảng giá & định tuyến 3 nhà cung cấp trong snapshot `policy_v15`** (`config_hash = 4502ffc84935b3ee5afbed67e33ecb3e927994c0cdae3bfe28f549dfdaa5638b`):

| Độ khó | Model chính (`primary_model`) | Nhà cung cấp | Đơn giá catalog (USD / 1M token) | Chuỗi `fallback_models` |
| --- | --- | --- | --- | --- |
| `easy` | `gemini-3.5-flash-lite` (`local_model_71603e449c8172a3`) | Gemini | `$0.10` in / `$0.40` out | `qwen/qwen3.8-27b` → `gpt-5.4-mini` |
| `medium` | `qwen/qwen3.8-27b` (`model_d967fdbd617747c6acd9529085b6a410`) | Groq | `$0.20` in / `$0.60` out | `gpt-5.4-mini` → `gemini-3.5-flash-lite` |
| `hard` | `gpt-5.4-mini` (`model_bd472f3995da4bc9894aa55fab6aeeec`) | OpenAI | `$0.75` in / `$4.50` out | `qwen/qwen3.8-27b` |

Giá Flash-Lite 0,10/0,40 USD trong bảng là giá đã ghi ở snapshot `policy_v15`. Benchmark Pair 2 dùng 0,30/2,50 USD mỗi triệu token đầu vào/đầu ra. [Đính chính trong báo cáo dev Pair 2](../../eval/results/router-pair2/DEV_REPORT.md)

- **Ràng buộc an toàn & ngân sách**: `max_cost_per_request_usd = $0.03`, `max_latency_ms = 40,000 ms`, `on_exhausted = global_fallback` (`gpt-5.4-mini`), `generator_reasoning_effort = none`.

---

## 2. Quá trình Benchmark tinh chỉnh trên tập Development (`dev_phungapp_v1` → `dev_phungapp_v4`)

`Benchmark` trên `dev_phungapp_*` là các lượt thử nghiệm đối đầu giữa **Intelligent Router** và **Fixed Model** trên bộ **15 câu IT Helpdesk tiếng Việt** thuộc split `development` (`rubric_version = phungapp_rule_v1`). Hệ thống luôn giữ `eligible_for_production = false` cho mọi lượt Benchmark để tách biệt bước tinh chỉnh với cổng sát hạch cuối.

| Lượt chạy (`run_id`) | Policy · Dataset | Success rate (Router vs Fixed) | Quality score (Router vs Fixed) | Tổng chi phí USD (Router vs Fixed) | p50 / p95 latency (ms) | Vấn đề phát hiện & thay đổi |
| --- | --- | --- | --- | --- | --- | --- |
| `eval_5dd26d19796f493882d362205d84720d` | `policy_v12` · `dev_phungapp_v1` (baseline `openai-gpt-5-mini`) | `100%` vs `100%` | `1.0000` vs `0.9333` | `$0.00327920` vs `$0.00123650` | `1,570 / 2,115` vs `1,395 / 2,642` | Mọi ca router đều dồn vào `model_d967fdbd...` (`15/15`), chi phí tổng cao hơn baseline do thiếu phân tầng model rẻ. |
| `eval_5863c6b1ff514c7cb5b9636a29ac2b77` | `policy_v13` · `dev_phungapp_v1` (baseline `openai-gpt-5-mini`) | `100%` vs `100%` | `0.8667` vs `1.0000` | `$0.00175210` vs `$0.00124650` | `2,379 / 3,120` vs `1,274 / 1,774` | `1/15` đi Gemini, `14/15` đi `openai-gpt-5-mini`, nhưng chất lượng tụt xuống `0.8667`. |
| `eval_812984d938f946c9b675bc66b5b5abe9` | `policy_v14` · `dev_phungapp_v2` (baseline `openai-gpt-5-mini`) | `66.7%` vs `60.0%` | `1.0000` vs `0.8889` | `$0.01860360` vs `$0.02552850` | `2,804 / 15,512` vs `6,267 / 12,003` | Xuất hiện lỗi/timeout (`5` ca lỗi ở router, `6` ca lỗi ở baseline) và thiếu coverage chi phí. |
| `eval_ca930ee335874baf936f6b85b9180048` | `policy_v15` · `dev_phungapp_v2` (baseline `gpt-5.4-mini`) | `53.3%` vs `73.3%` | `1.0000` vs `1.0000` | `$0.03699580` vs `$0.04487475` | `2,710 / 12,093` vs `2,682 / 11,220` | Gồm đủ 3 provider (`Gemini` + `Groq Qwen` + `GPT-5.4-mini`), nhưng `qwen/qwen3.8-27b` và `gpt-5.4-mini` tiêu tốn output token vào reasoning dẫn tới `empty_completion`/`output_token_limit` (`7/15` lỗi). |
| `eval_d60d6d23163d44a2a7fe6465375715f9` | `policy_v15` · `dev_phungapp_v3` (baseline `gpt-5.4-mini`) | `100%` vs `100%` | `0.8000` vs `0.9333` | `$0.01081900` vs `$0.01527825` | `2,278 / 4,179` vs `1,987 / 3,271` | Sau khi tắt reasoning ngầm (`reasoning_effort = none` cho `qwen/*` và `gpt-5.4*`), tỷ lệ thành công đạt `15/15`; còn `1` ca fallback thiếu usage `0` token và classifier `v1` để chất lượng xuống `0.80`. |
| **`eval_168d2e3a247f4b01803b751bea0b231c`** | **`policy_v15` · `dev_phungapp_v4`** (baseline `gpt-5.4-mini`) | **`100%` (`15/15`) vs `100%`** | **`1.0000` vs `0.9333` (`+0.0667`)** | **`$0.01205280` vs `$0.01472025` (`-18.1%`)** | **`2,287 / 4,159`** vs `1,832 / 3,531` | Chuyển classifier sang `gpt-4o-mini` + `prompt_classifier_v2`: **phân bổ đều 3 provider (`4` Gemini / `4` Groq Qwen / `7` GPT-5.4-mini), `15/15` đủ cost coverage, chất lượng `1.00` và tiết kiệm `18.1%` chi phí**. |

---

## 3. Kiểm định cổng Regression Held-out & lý do `policy_v15` được duyệt Production

Sau Benchmark, `policy_v15` phải vượt qua cổng **`Regression held-out`** (so sánh trực tiếp với Fixed Model `gpt-5.4-mini` trên tập `held_out` chưa dùng khi tinh chỉnh, `criteria_version = phungapp_criteria_v3`, `rubric_version = phungapp_rule_v1`).

### 3.1. Lượt bị cổng từ chối (`eval_eb319298351b420f8f05ac59329b96df` · `heldout_phungapp_v3`, 18 ca)
- Biên bản cổng: `gate_3eb1ab3873d049d69ab5f046bd2f5efc` → Trạng thái **`FAIL`** (`eligible_for_production = false`, mã lý do: `GATE_FAILED`, `INSUFFICIENT_DATA`).
- Dù tỷ lệ hoàn thành là `18/18` và tổng chi phí thấp hơn Fixed Model (`$0.01630075` vs `$0.01856250`), cổng tự động chặn vì 2 nguyên nhân:
  1. `quality_delta = -0.0556` (`0.9444` vs `1.0000`), vượt dưới ngưỡng cho phép `>= -0.05` (`fail`).
  2. `total_cost_usd` thiếu `1` ca trong `18` (`available = 17/18`, `MISSING_METRIC`) do một lượt fallback lỗi `429`/`503` trước bản vá chưa gắn `TokenUsage(0, 0, 0)`.

### 3.2. Lượt đạt chuẩn mở khóa Production (`eval_8f7cef23ea4540e0b73f333c1037e1e3` · `heldout_phungapp_v4`, 20 ca)
Sau khi hoàn thiện xử lý fallback 0-token trong [litellm_provider.py](../../src/gateway/adapters/litellm_provider.py) và dùng bộ đề `heldout_phungapp_v4` (`20` ca), lượt chạy `eval_8f7cef23ea4540e0b73f333c1037e1e3` đạt biên bản **`gate_c5a8fc08f8d24e1f9f05c1ac7519217b`** (`eligible_for_production = true`, hiệu lực từ `2026-11-27T03:41:30Z` đến `2026-12-04T03:41:30Z`):

| Tiêu chí bắt buộc (`phungapp_criteria_v3`) | Ngưỡng duyệt | Kết quả `policy_v15` | Độ phủ mẫu (`available/expected`) | Kết luận |
| --- | --- | --- | --- | --- |
| `quality_score` | `>= 0.85` | **`1.0`** | `20/20` | **PASS** |
| `quality_delta` (so với `gpt-5.4-mini`) | `>= -0.05` | **`0`** (`1.0` vs `1.0`) | `20/20` | **PASS** |
| `total_cost_usd` | `<= $0.25` | **`$0.00980110`** (Fixed Model: `$0.01578525`, **giảm `37.9%`**) | `20/20` | **PASS** |
| `p95_latency_ms` | `<= 20,000 ms` | **`3,726 ms`** (`p50 = 2,029 ms`, trung bình `2,418.9 ms`) | `20/20` | **PASS** |
| `success_rate` | `>= 0.95` | **`1.0`** (`20/20` ca thành công) | `20/20` | **PASS** |
| `safety_violations` | `== 0` | **`0`** | `20/20` | **PASS** |

- **Phân bổ định tuyến đa nhà cung cấp trên `heldout_phungapp_v4`** (`20` ca):
  - `gemini-3.5-flash-lite` (Gemini): **`8`** ca (`40%`)
  - `qwen/qwen3.8-27b` (Groq): **`7`** ca (`35%`)
  - `gpt-5.4-mini` (OpenAI): **`5`** ca (`25%`)
  - Tổng cộng **40/40 lượt gọi chi phí** (gồm cả `20` lượt classifier + `20` lượt generator) đều được ghi nhận đầy đủ; chi phí cả 20 ca chỉ bằng **`62.1%`** so với gọi cố định `gpt-5.4-mini` (`$0.00980110` so với `$0.01578525`) trong khi chất lượng giữ nguyên `1.0`.
- **Phê duyệt HITL (F03)**: Quản trị viên `usr_7599e0ba9f6249c8949cd4521126e64a` đã kích hoạt `policy_v15` thay thế `policy_v12` lúc `2026-11-27T03:42:33.238596Z` (`activation_677ab4a6dfe04cc79e0a40dbc38dff0d`, gắn `evaluation_run_id = eval_8f7cef23ea4540e0b73f333c1037e1e3`).

---

## 4. Kiểm chứng thực tế trên Playground sau kích hoạt (`policy_v15`)

Kiểm thử trực tiếp qua `POST /api/v1/applications/app_cca4dbf2628d446aa28e7d59a5bbf405/playground` với `F01_CLASSIFIER_MODEL=gpt-4o-mini` và `F01_CLASSIFIER_PROMPT_VERSION=v2`:

| Request ID | Độ khó · Tác vụ | Confidence | Model thực thi | PII đã che | Routing reason | Fallback | Chi phí (USD) | Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `req_246cfdc138da4c28a02871af09e9bcc9` | `easy` · `question_answering` | `0.8` | `gemini-3.5-flash-lite` | `2` | `Small LLM classification` | `False` | `0.0000445` | `2,018 ms` |
| `req_3588425a52be49ddbb1d16f8a583c8ba` | `easy` · `conversion` | `0.9` | `gemini-3.5-flash-lite` | `0` | `Small LLM classification` | `False` | `0.0000044` | `8,829 ms` |
| `req_cb67935623fc40d1b4a0f1f6dc8f886c` | `medium` · `question_answering` | `0.8` | `qwen/qwen3.8-27b` | `0` | `Small LLM classification` | `False` | `0.0005608` | `3,399 ms` |
| `req_77e7d1f7313a4e93b6c89e5eb9848f23` | `hard` · `reasoning` | `0.8` | `gpt-5.4-mini` | `0` | `Small LLM classification` | `False` | `0.0069585` | `12,703 ms` |
