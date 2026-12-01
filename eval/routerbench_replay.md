# RouterBench 0-shot · Đối chiếu phương pháp

Phép đo dùng điểm và phí lịch sử của `gpt-3.5-turbo-1106` và `gpt-4-1106-preview`. Lượt replay không phát sinh phí API. Đây là cặp model lịch sử của RouterBench. Kết quả dùng đối chiếu phương pháp.

Sau khi duyệt tải, chạy từ thư mục gốc.

```powershell
python -m eval.routerbench_replay download --approved
```

Tệp gốc nằm tại `data/routerbench/routerbench_0shot.pkl`, bị Git bỏ qua. Nguồn chỉ cung cấp pickle pandas. Repo chỉ tải byte và tính hash. Để đọc định dạng nguồn, dùng môi trường phân tích tin cậy tách khỏi repo và xuất CSV gồm `sample_id`, `prompt`, hai cột điểm mang tên model và hai cột `<model>|total_cost`. Nếu prompt là danh sách chuỗi, tuần tự hóa thành JSON trước khi xuất CSV. Không đưa cột phản hồi hay đáp án vào bản xuất.

```powershell
python -m eval.routerbench_replay lock --csv data/routerbench/routerbench_0shot.csv --count 600
python -m eval.routerbench_replay replay --csv data/routerbench/routerbench_0shot.csv
```

Manifest khóa revision, hash nguồn và CSV, 300 ca dev và 300 ca test với cặp trên. Mỗi ca cần điểm nhị phân và chi phí ở cả hai model. Loại ID của 24 ca smoke đã xem. Khử trùng theo prompt đã chuẩn hóa và chia bằng thứ tự SHA-256 với seed 20261201. Phiên bản đối chiếu này dùng logistic để cả fit và test chạy offline. Ghi kết quả ở `data/routerbench/report.json`, gồm Fixed-cheap, Fixed-strong, Rules-only, oracle và Router v2. Khi không có cấu hình đạt G-Core trên dev, dòng Router v2 chỉ có giá trị thăm dò và vẫn giữ ngưỡng chọn từ dev.

[Nguồn RouterBench 0-shot](https://huggingface.co/datasets/withmartian/routerbench/blob/784021482c3f320c6619ed4b3bb3b41a21424fcb/routerbench_0shot.pkl)
