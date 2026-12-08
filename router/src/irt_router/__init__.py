"""irt-router: chọn model LLM cho từng request bằng IRT (v2: GRM 3 bậc trên điểm, đạt = bậc 2).

Ý tưởng (một dòng): bộ đoán ước lượng độ khó b, độ phân biệt a và nhóm hành vi của request;
P(model m làm đúng) = σ(a·(θ[m, nhóm] − b)); router chọn model rẻ nhất có P ≥ τ.

Các gói con:
  features    : phân tích request, đặc trưng số (v2: 45, v1_retrain: 52)
  embedding   : encoder câu (multilingual-e5-small), chế độ B1 cắt 512 token
  predictor   : nạp gói mô hình đã train, suy luận P cho mọi model trong sổ
  core        : toán IRT (fit toàn bộ, fit model mới), hiệu chỉnh, quy tắc chọn
  registry    : sổ model (θ, chi phí, api_model, enabled), nguồn duy nhất về model
  policy      : chế độ τ, lọc cứng, ràng buộc trễ/tiền, chuỗi dự phòng
  graders     : 8 bộ chấm (code, không tốn tiền) + khung giám khảo LLM
  pipelines   : thêm model mới (plan → run → grade → fit → gate → register)
  evaluation  : bảng router so với model đơn, Pareto
  service     : FastAPI
"""

__version__ = "2.0.0"
