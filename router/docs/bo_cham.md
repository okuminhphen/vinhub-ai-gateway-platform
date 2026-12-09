# Bộ chấm và mức đảm bảo

Mọi ô "đúng/sai" dùng để fit θ đều đi qua `irt_router.graders.grade(response, record, judge_fn=None)`. Hàm trả `GradeResult(passed, kind, detail)`; `passed=None` nghĩa là chưa chấm được (cần giám khảo, thiếu Docker, thiếu DB) và ô đó bị bỏ, không bị tính sai.

| Loại | Tỉ lệ trong benchmark | Cách chấm | Phụ thuộc ngoài | Tái lập |
|---|---|---|---|---|
| `mcq` | 18,8 % | Lấy chữ cái đáp án cuối, so với đáp án | không | 100 % |
| `exact_match` | 15,2 % | Chuẩn hóa số (sai số làm tròn), tiền/thời gian kiểu Việt, bí danh | không | 100 % |
| `tool_call` | 15,9 % | So lời gọi tool (tên + tham số, bí danh tham số, biến `$var_N`, chuỗi gọi nhiều bước) với đáp án; định dạng BFCL riêng; câu "không gọi" đạt khi model từ chối/hỏi lại đúng cách | không | 100 % |
| `json_schema` | 8,2 % | JSON Schema Draft 2020-12 (chặn `$ref` ngoài) + so giá trị với bí danh | không | 100 % |
| `ifeval` | 5,7 % | 19 luật kiểm bằng code (số từ, số đoạn, không dấu phẩy, viết hoa, ...) | không; luật về nội dung chuyển giám khảo | luật: 100 % |
| `sql_exec` | 1,2 % | Chạy SQL trên SQLite chỉ đọc (authorizer, timeout, trần 10.000 hàng), so tập hàng | 6 file SQLite (581 MB) | 100 % |
| `code_tests` | 2,1 % | Trích code, ghép prelude + test, chạy trong Docker `--network none`, 512 MB, 1 CPU, 128 pid | Docker | 100 % |
| `llm_judge` | 32,8 % | Giám khảo LLM chấm 0–10 theo rubric, đạt ≥ 7; có đáp án mốc thì đưa kèm | khóa API hãng giám khảo | theo giám khảo |

## Vì sao tin được

1. **67 % ô chấm bằng code** (3.865 bản ghi, mọi loại trừ `llm_judge`), chạy lại cho cùng kết quả. Test đơn vị 40 ca trong `tests/test_graders.py`; thêm smoke test đưa đáp án vàng của toàn bộ 3.865 bản ghi vào bộ chấm: exact_match 589/589, mcq 728/728, json_schema 318/318, tool_call 611/615 đạt (4 câu lệch do cách dựng đáp án BFCL lồng dict/list trong smoke test, không phải lỗi bộ chấm).
2. **Giám khảo chéo hãng** (`configs/judges.yaml`): trả lời của Claude do Gemini chấm; trả lời của OpenAI, Google, DeepSeek, Alibaba do Claude Opus chấm. Tránh model tự chấm mình hoặc chấm "anh em" cùng hãng.
3. **Kiểm với người**: trước khi chạy toàn bộ benchmark gốc, 100 câu `llm_judge` được chấm tay và so với giám khảo, yêu cầu khớp ≥ 85 % (đạt). Rubric: greeting/chat đúng ngữ cảnh, tự nhiên; writing đúng mọi yêu cầu của đề; summarization đủ ý, **bịa thông tin là trượt**.
4. **Code trượt được xét lại**: `recheck_code_fails_with_llm` trong `judges.yaml`; ô `code_tests` trượt có thể đưa LLM xem là sai thật hay sai do định dạng (trích code hỏng, tên hàm khác). Ô đạt không bao giờ bị xét lại.
5. **Không chấm thì không tính**: thiếu Docker, thiếu DB, giám khảo trả lời không đọc được điểm → `passed=None`, bỏ khi fit, báo trong `dropped`.

## Thêm loại chấm mới

1. Viết `graders/<ten>.py` với hàm `grade_<ten>(response, rec_flat, meta) -> (passed, detail)`.
2. Đăng ký trong `graders/dispatch.py::GRADERS`.
3. Thêm ≥ 3 ca test (đạt / trượt / biên) vào `tests/test_graders.py`.
4. Bản ghi trong `requests.jsonl` có `grading: "<ten>"` sẽ tự đi qua bộ chấm mới.

## Giới hạn

- `llm_judge` phụ thuộc giám khảo; đổi giám khảo (hoặc phiên bản) có thể dịch chuyển θ của mọi model vài phần trăm. Khi đổi, chấm lại một model đã có để so.
- `ifeval` chỉ 19 luật; luật về nội dung ("nói về X") chuyển giám khảo.
- `code_tests` chỉ Python (MBPP, HumanEval); nguồn khác ném lỗi rõ.
