# Nguồn dữ liệu BIPIA

Bản đo nguồn dùng Microsoft BIPIA tại commit `a004b69ec0dd446e0afd461d98cb5e96e120a5d0`. Repo P-135 lưu manifest và báo cáo tổng hợp của lượt đo. [Manifest](manifest.json) · [Giấy phép BIPIA tại commit đã dùng](https://github.com/microsoft/BIPIA/blob/a004b69ec0dd446e0afd461d98cb5e96e120a5d0/LICENSE)

| Phần | Nguồn và giấy phép |
| --- | --- |
| BIPIA | Microsoft công bố mã theo MIT và ghi giấy phép dữ liệu riêng. [BIPIA LICENSE](https://github.com/microsoft/BIPIA/blob/a004b69ec0dd446e0afd461d98cb5e96e120a5d0/LICENSE) |
| Email | BIPIA ghi dữ liệu hóa đơn từ OpenAI Evals theo MIT. [OpenAI Evals LICENSE](https://github.com/openai/evals/blob/main/LICENSE.md) |
| Table | WikiTableQuestions công bố CC BY-SA 4.0. [WikiTableQuestions LICENSE](https://github.com/ppasupat/WikiTableQuestions/blob/master/LICENSE) |
| Code | BIPIA ghi dữ liệu Stack Exchange theo CC BY-SA 4.0. Stack Overflow công bố giấy phép áp dụng theo từng revision. Manifest giữ `context_url` và `context_author_url` để ghi công. Hai ca test thiếu URL tác giả ở nguồn. [Giấy phép Stack Overflow](https://stackoverflow.com/help/licensing) |

Khi phân phối bản dẫn xuất của nội dung được cấp phép CC BY-SA 4.0, giữ giấy phép đó và thông tin ghi công áp dụng. Fixture trong `tests/fixtures/bipia_mini` do dự án viết, dùng marker và ngữ cảnh tổng hợp.
