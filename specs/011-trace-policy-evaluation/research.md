# Căn cứ thiết kế

## Dùng lại F04 và giữ mẫu số theo đơn vị quan sát

**Quyết định.** Tính từ trace theo app. Mỗi cửa sổ dùng UTC, dạng [bắt đầu, kết thúc). Baseline liền trước cùng độ dài. Với lỗi classifier/model/provider, mẫu số là số lượt thực đã kết thúc ở cùng bước và binding quan sát. Với tín hiệu chỉ có cấp request, mẫu số là số request đã kết thúc có dữ liệu tương ứng. Đếm request ảnh hưởng theo ID duy nhất trong mỗi nhóm. Fallback cứu được xác nhận bằng request thành công và có lần gọi fallback thành công sau lượt lỗi.

**Lý do.** Trace lưu attempt và lượt phụ. So chỉ lỗi cuối request sẽ bỏ mất 429 đã được fallback cứu. Lỗi thiếu binding chỉ được nhóm ở mức đủ bằng chứng. Mã lỗi mô phỏng, client hủy và cache hit đứng ngoài mẫu số provider. Guardrail đứng ở nhóm an toàn. [Mô hình trace hiện hành](../../src/models/observability.py)

**Đã cân nhắc.** Gắn một nhãn nguyên nhân cho mọi request làm mất chuỗi sự kiện. Dùng phân tích tự động theo ngưỡng là cách dễ kiểm chứng. Báo cáo ghi mã lỗi quan sát.

## Ngưỡng phát hiện cho pilot

**Quyết định.** Mỗi phía cần tối thiểu 20 đơn vị quan sát trong cùng nhóm có thể so. Cửa sổ hiện tại cần ít nhất 3 lỗi, tăng ít nhất 5 điểm phần trăm và đạt ít nhất 2 lần tỷ lệ nền. Nếu baseline có đủ lượt và 0 lỗi, chỉ áp điều kiện số lỗi và chênh lệch. Nếu một cửa sổ bị cắt, thiếu dữ liệu lịch sử cần thiết hoặc không xác nhận được mẫu số, không gắn nhãn tăng lỗi.

**Lý do.** Đây là ngưỡng vận hành có thể giải thích để chọn việc cần điều tra. Hiển thị tử số và mẫu số để người vận hành xem lại, đặc biệt với nhóm ít traffic. Tra cứu báo cáo tự tính mỗi lần mở hoặc tải lại.

**Đã cân nhắc.** Job hoặc mô hình phát hiện bất thường sẽ thêm trạng thái, yêu cầu lịch sử và hướng vận hành. Pilot kiểm tính hữu ích của nhóm và ngưỡng trên fixture trước.

**Vị trí hiển thị.** Panel Khoanh vùng lỗi nằm trên Overview và dùng app đã chọn ở bộ lọc. Người dùng có thể đổi cửa sổ từ 1 giờ sang 24 giờ và mở trace mẫu ngay từ nhóm lỗi.

## Mô phỏng bảo thủ trên metadata

**Quyết định.** So hai policy version cố định theo các ca có trace và snapshot nguồn khớp. Chỉ hỗ trợ đổi giá trên các lượt đã quan sát và dừng ở một tiền tố đã quan sát theo luật fallback. Chỉ xét thay đổi cho phép, gồm bảng giá giả định và việc loại bỏ lượt fallback theo luật. Trace không có bằng chứng phù hợp cho thay đổi model, thứ tự hay điều kiện khác được loại, ghi lý do. Công thức, độ phủ và thứ tự lấy p95 ghi trong [contract](contracts/trace-analysis.md).

**Lý do.** Usage và thời gian của một model chỉ mô tả lượt thực thi đó. Dùng median model khác để gán cho prompt chưa chạy dễ khiến số ước tính có vẻ chắc chắn khi thực tế chưa đo. Policy Advisor hiện dùng bằng chứng timeout rồi đề xuất fallback trong phạm vi riêng. [Policy Advisor](../../src/services/policy_recommendations.py)

## So ba chỉ số trên cùng bộ ca production

**Quyết định.** Dùng hai báo cáo F05 loại benchmark với strategy `intelligent_router` và manifest ca đã duyệt, mỗi báo cáo một snapshot policy. Giữ cùng tập app, dataset/content hash, rubric, scorer, profile, settings, số lần lặp, giá và nguồn đo theo quy tắc Pareto hiện có. Kiểm cặp case ID và repetition trước khi tính chênh lệch chất lượng hoặc link ca. Dùng nguồn dữ liệu đã được duyệt ngoài trace store, xác nhận linkage trong phạm vi app.

**Lý do.** [Pareto hiện có](../../src/services/evaluation_reports.py) đã kiểm nhiều điều kiện tương thích, hỗ trợ báo cáo benchmark và loại điểm thiếu metric hoặc độ phủ. Báo cáo A/B hiện chưa có quality. [Báo cáo A/B](../../src/services/routing_experiments.py)

**Đã cân nhắc.** Ghép chất lượng held-out vào từng request production sẽ suy diễn quá dữ liệu. Bổ sung lưu prompt thô mặc định mở rộng phạm vi dữ liệu và quy trình kiểm soát. Chỉ tiếp nhận bộ ca production đã được phép dùng lại qua lane F05.

**Trạng thái pilot.** US1 dùng fixture tổng hợp cho nghiệm thu. Quyền dùng lại tập ca production cho US3 chưa được xác nhận, nên ca kiểm tra US3 tiếp tục dùng fixture cho đến khi có manifest được chủ dữ liệu duyệt.
