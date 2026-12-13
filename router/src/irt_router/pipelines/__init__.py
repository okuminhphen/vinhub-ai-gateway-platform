"""Quy trình thêm model mới (không train lại bộ đoán):

    plan ──► run ──► grade ──► fit ──► gate ──► register ──► enable
    (chọn    (gọi    (chấm     (ước    (kiểm    (ghi sổ,     (bật cho
    câu mốc, model,  bằng      lượng   hồi quy  enabled=     router
    ước phí) tốn     graders)  θ, SD)  trên     false)       dùng)
             tiền)                     test)
"""
