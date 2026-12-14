# Đánh giá IRT trên bộ tiếng Việt độc lập 01

[Xem lượt chạy lại cùng bộ đề với V3, V4, V5 và V6](../v6/README.md).

Ngày 14/12/2026, không train thêm hoặc chỉnh router trong lượt đo. Chạy trực tiếp `POST /route` của V3, V4 và V5 trên localhost. Cả 972 lượt đều có quyết định hợp lệ. Không chạy provider, nên không kết luận được tỷ lệ câu trả lời đúng hay chi phí hóa đơn.

**V5 đổi 3/120 lựa chọn của V4, cả ba thuộc nhóm dễ.** Với câu hỏi về bộ nhớ đệm và khoản phải thu, V5 chọn Luna thay cho Hydrogen. Với câu hỏi về đơn vị công suất, V5 chọn Haiku thay cho Sol. Không có thay đổi lựa chọn ở 96 câu chính từ trung bình trở lên.

## So sánh đã chốt trước khi chạy

Xem [quy ước chấm](protocol.md) và [đề tiếng Việt](holdout.jsonl). Có 12 lĩnh vực, mỗi lĩnh vực 10 câu. Đã so khớp chuỗi sau chuẩn hóa Unicode, chữ thường và loại ký tự ngoài chữ, số với dữ liệu lưu trữ v2 và các ví dụ V5. Không có trùng khớp trong 120 câu gốc và 60 câu viết lại. Kiểm tra này không loại trừ trùng ý tưởng. Đây là nhãn do người soạn đặt, không có chấm mù của chuyên gia.

| Chỉ số | V3 | V4 | V5 |
|---|---:|---:|---:|
| Tương quan hạng giữa điểm b và mức khó dự kiến | 0,024 | 0,628 | 0,628 |
| Đổi model khi đổi dấu kết câu | 32/120 | 27/120 | 26/120 |
| Đổi model khi viết lại yêu cầu | 27/60 | 26/60 | 27/60 |
| Chi phí ước tính 120 câu gốc, USD | 0,12286 | 0,08951 | 0,08923 |
| Chọn model thuộc 6 hạng giá cao hơn | 32/120 | 34/120 | 33/120 |

Mức giảm chi phí dự đoán của V5 so với V4 là 0,32%. Đổi model không tự động là lỗi. Hạng giá là thứ tự giá trung bình trong registry, khác giá dự đoán từng câu.

| Mức đã gán, mỗi hàng 24 câu | V3 chọn nhóm giá cao | V4 | V5 | V5 đoán đúng mức |
|---|---:|---:|---:|---:|
| Dễ | 5 | 4 | 3 | 13 |
| Trung bình | 9 | 6 | 6 | 7 |
| Khó | 8 | 9 | 9 | 2 |
| Rất khó | 7 | 7 | 7 | 0 |
| Siêu khó | 3 | 8 | 8 | 0 |

## V5 nhận dạng độ khó

Mỗi hàng là mức dự kiến, mỗi cột là mức V5 dự đoán. V3 và V4 không xuất nhãn 5 mức.

| Dự kiến / V5 | Dễ | Trung bình | Khó | Rất khó | Siêu khó |
|---|---:|---:|---:|---:|---:|
| Dễ | 13 | 7 | 3 | 1 | 0 |
| Trung bình | 16 | 7 | 1 | 0 | 0 |
| Khó | 16 | 5 | 2 | 1 | 0 |
| Rất khó | 10 | 6 | 8 | 0 | 0 |
| Siêu khó | 4 | 3 | 14 | 3 | 0 |

V5 khớp đúng mức ở 22/120 câu, lệch tối đa một mức ở 63/120. Nhãn 5 mức có tương quan hạng 0,374 với nhãn đặt trước. Điểm b của IRT và nhãn độ khó V5 là hai đầu ra khác nhau. V5 học một phần từ tỷ lệ trượt của nhóm model giá thấp. Nhãn thử nghiệm phản ánh yêu cầu suy luận theo đề. Hai đại lượng có thể khác nhau.

## Kiểm tra bổ sung về độ dài

Độ dài theo ký tự có tương quan hạng 0,915 với mức gán trong tập chính. Vì thế sau khi xem kết quả, đã soạn riêng [12 cặp đối chiếu](length.jsonl) gồm câu dễ dài và câu khó ngắn cùng lĩnh vực. Không cộng 72 quyết định bổ sung vào bảng chính.

Điểm b của V3 xếp câu khó ngắn cao hơn ở 1/12 cặp. V4 và V5 đều đạt 0/12. Nhãn độ khó V5 xếp đúng thứ tự 5 cặp, hòa 4 cặp và đảo thứ tự 3 cặp. Các cặp còn khác nhau về tác vụ, chưa xác lập tác động nhân quả của độ dài.

Ví dụ V5 xếp cả yêu cầu suy ra phương trình Black–Scholes và câu chép lại số tiền trên phiếu vào mức dễ, cùng chọn Luna. Ngược lại, yêu cầu chứng minh FLP được xếp khó và chọn Sol dù b thấp hơn câu đọc nhãn thư mục.

## Chạy lại

Cần Python 3.12, httpx và các [gói cục bộ của ba phiên bản](../v5/README.md). Chạy ở gốc P-135 trong PowerShell. Ghi kết quả vào thư mục mới để bảo toàn lượt trước.

```powershell
$env:IRT_TRIAL_RUN = "irt-trial-20261214-174255"
$env:IRT_V5_RUN = "irt-v5-20261214-174255"
$compose = @("-f","router/training/v4/compose.trial.yml","-f","router/training/v5/compose.yml")
docker compose @compose up -d --wait
$ports = foreach ($v in "v3","v4","v5") { ((docker compose @compose port $v 8090) -split ":")[-1] }
$dest = "router/data/work/independent-" + (Get-Date -Format "yyyyMMdd-HHmmss")
python router/training/independent/run.py $dest @ports
python router/training/independent/run.py "$dest/length" @ports --length
python router/training/independent/summarize.py $dest
docker compose @compose down
```

Trong thư mục kết quả, `details.csv` chứa 300 prompt và lựa chọn từng phiên bản, `length.csv` chứa 24 câu đối chiếu và `summary.json` chứa thống kê theo mức và lĩnh vực. Các file JSONL riêng giữ lý do, điểm số và mã phiên bản của mỗi quyết định.
