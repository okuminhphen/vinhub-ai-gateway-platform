# Cấu hình

| File | Nội dung |
|---|---|
| `configs/service.yaml` | host, port, backend, thư mục log, `log_text`, cửa sổ độ trễ trượt. Biến `IRT_ROUTER_*` ghi đè. |
| `configs/policies.yaml` | 5 chế độ τ với mô tả, ngưỡng HITL; ánh xạ `domain` / `use_case` → chế độ; `chars_per_token` để ước tính token; mặc định `can_bang`. |
| `configs/judges.yaml` | Điểm đạt (7/10), giám khảo theo hãng của model được chấm, `recheck_code_fails_with_llm`. |
| `configs/providers.yaml` | `base_url` tương thích OpenAI và tên biến môi trường chứa khóa của 5 hãng; gateway chung; `timeout_s`, `max_tokens`, `temperature` mặc định khi chạy model mới. |
| `.env` | Khóa API (chỉ cần khi thêm model), `IRT_ROUTER_ADMIN_TOKEN`. Không commit. |

## Chế độ và cách client chọn

Thứ tự ưu tiên khi quyết định chế độ cho một request:

1. header `x-router-mode: <tên chế độ>` hoặc `metadata.mode`;
2. header `x-router-tau: 0.9` hoặc `metadata.tau` (τ tùy ý, không cần tên chế độ);
3. `metadata.domain` (y_te, phap_ly → dam_bao_cao; tai_chinh → dam_bao);
4. `metadata.use_case` (chat → tiet_kiem; coding, text_to_sql, agent_tool → dam_bao);
5. mặc định `can_bang`.

Ràng buộc cứng (model không đạt bị loại trước khi chọn): `x-router-allowed-providers: openai,google`, `x-router-max-cost-usd`, `x-router-max-latency-ms`. Độ trễ so với ước tính của sổ, hoặc với trung vị cửa sổ trượt (50 số đo gần nhất mỗi model) ngay khi có số đo thật qua `POST /latency`.

## Sổ model (`artifacts/registry/models.json`)

```json
{
  "name": "gpt-5.6-luna", "api_model": "gpt-5.6-luna", "vendor": "openai",
  "theta": {"chung": 2.9, "Biến đổi": 3.4, "Hành động": 3.6, "Kiến thức": 1.5, "Suy luận": 3.1, "Sáng tạo": 2.0, "Đọc": 3.2},
  "theta_sd": {"theta_chung_se": 0.07, "Biến đổi": 0.17, "...": "..."},
  "cost_per_request_usd": 0.00046, "price_in_per_1m": 0.25, "price_out_per_1m": 2.0,
  "latency": {"ttfat_s": 0.6, "tok_s": 120, "source": "estimated"},
  "enabled": true, "source": "trained", "added_at": "2026-12-08T15:22:00+07:00"
}
```

Sửa tay được (ví dụ cập nhật giá), nhưng nên qua `irt-router add-model enable|disable` hoặc `POST /admin/registry` để được kiểm schema và ghi atomic. `registry_version` tính từ nội dung, không cần sửa.

## Môi trường Windows

`paths.setup_cache_env()` chuyển `HF_HOME`, `TORCH_HOME`, `TEMP`, `TMP`, `MPLCONFIGDIR` về `.cache/` trong dự án nếu chúng đang trỏ ổ C, và đặt `OMP_NUM_THREADS=MKL_NUM_THREADS=1`. Muốn dùng cache HF chung đã có, đặt `HF_HOME` trước khi chạy.
