"""Xây dựng bộ benchmark sạch 2 miền (`it-helpdesk` + `cskh`) dưới `eval/datasets/clean_v1/`.

Tách bạch hoàn toàn tập `dev` (60 ca rút từ phần chưa dùng của pilot + supplement)
và tập `heldout` (36 ca gồm 14 ca supplement heldout chưa dùng + 22 ca tổng hợp mới),
khóa `heldout` ở trạng thái sealed (`heldout_sealed: true`) để chỉ chạy 1 lần ở Bước 3.
"""

from __future__ import annotations

import hashlib
import json
import random
import unicodedata
from collections import Counter
from pathlib import Path

from eval.routing_suite import TASK_MAP, _safe_text, read_jsonl
from src.models.routing import DIFFICULTIES
from src.services.prompt_classifier import TASK_TYPES

ROOT = Path(__file__).resolve().parent
DATASETS = ROOT / "datasets"
OUT_DIR = DATASETS / "clean_v1"

SEED = 20261128
DOMAINS = ("it-helpdesk", "cskh")
APP_IDS = {"it-helpdesk": "pilot_it_helpdesk", "cskh": "pilot_cskh"}
SUPP_APP_TO_DOMAIN = {"it_helpdesk": "it-helpdesk", "customer_support": "cskh"}
PROMPT_EXAMPLES = (
    "đổi 48 giờ thành ngày",
    "giải thích sự khác nhau giữa bộ nhớ đệm dns cục bộ và dns server",
    "thanh toán bị ghi trùng sau khi đổi cơ chế retry",
    "đề xuất phương án giao hàng khi hai kho thiếu hàng",
)


def normalize_prompt(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _synthetic_heldout_cases() -> list[dict]:
    """22 ca tiếng Việt tổng hợp hoàn toàn mới cho `heldout` (11 IT Helpdesk + 11 CSKH)."""
    return [
        # ---- IT Helpdesk: 6 easy ----
        {
            "case_id": "clean_it_h01",
            "lineage": "clean_it_h01",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "question_answering",
            "difficulty": "easy",
            "prompt": "Trong hệ thống mạng chuẩn, cổng (port) mặc định của giao thức SSH là số mấy? Chỉ trả về con số.",
            "grading": "reference",
            "answer": "22",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h02",
            "lineage": "clean_it_h02",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "conversion",
            "difficulty": "easy",
            "prompt": "Một gói sao lưu có dung lượng 3.5 GB (tính theo hệ nhị phân 1 GB = 1024 MB) tương đương bao nhiêu MB? Chỉ trả về con số.",
            "grading": "reference",
            "answer": "3584",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h03",
            "lineage": "clean_it_h03",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "conversion",
            "difficulty": "easy",
            "prompt": "Một subnet IPv4 có prefix /28 cung cấp tối đa bao nhiêu địa chỉ IP khả dụng cho host (trừ network và broadcast)? Chỉ trả về con số.",
            "grading": "reference",
            "answer": "14",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h04",
            "lineage": "clean_it_h04",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "extraction",
            "difficulty": "easy",
            "prompt": (
                "Trích xuất thông tin sự cố từ dòng log sau: "
                "'[2026-11-20T08:14:00Z] host=srv-auth-03 error=TLS_HANDSHAKE_TIMEOUT code=525'. "
                "Trả về các khóa host, error, code.\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
            ),
            "grading": "json",
            "answer": {"host": "srv-auth-03", "error": "TLS_HANDSHAKE_TIMEOUT", "code": 525},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h05",
            "lineage": "clean_it_h05",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "general",
            "difficulty": "easy",
            "prompt": (
                "Phân loại yêu cầu IT sau vào đúng một nhãn: cap_quyen, su_co_mang, thiet_bi, phan_mem. "
                "Nội dung: 'Nhân viên mới phòng Pháp chế cần cấp quyền truy cập thư mục SharePoint nội bộ.' "
                "Chỉ trả tên nhãn."
            ),
            "grading": "reference",
            "answer": "cap_quyen",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h06",
            "lineage": "clean_it_h06",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "conversion",
            "difficulty": "easy",
            "prompt": "Chuyển chuỗi ngày giờ '28/11/2026 14:30' sang định dạng ISO-8601 rút gọn 'YYYY-MM-DD HH:MM'. Chỉ trả về chuỗi kết quả.",
            "grading": "reference",
            "answer": "2026-11-28 14:30",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        # ---- IT Helpdesk: 2 medium ----
        {
            "case_id": "clean_it_h07",
            "lineage": "clean_it_h07",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "medium",
            "prompt": (
                "Bàn trợ giúp IT làm việc từ 08:30 đến 17:30 các ngày thứ Hai đến thứ Sáu (không nghỉ trưa khi tính SLA). "
                "Một ticket mức P2 có SLA xử lý 4 giờ làm việc được tạo lúc 16:00 ngày thứ Sáu 27/11/2026. "
                "Tính thời điểm hạn chót (deadline) theo định dạng 'YYYY-MM-DD HH:MM' và số giờ làm việc bị dời sang tuần sau.\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa deadline và next_week_hours."
            ),
            "grading": "json",
            "answer": {"deadline": "2026-11-30 11:00", "next_week_hours": 2.5},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h08",
            "lineage": "clean_it_h08",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "summarization",
            "difficulty": "medium",
            "prompt": (
                "Tổng hợp danh sách sự kiện của máy chủ mail-02 trong ca trực: "
                "(1) 09:00 CPU 92% (warning), (2) 09:05 Queue mail tăng 450 thư (warning), "
                "(3) 09:12 Dịch vụ postfix dừng đột ngột (critical), (4) 09:20 Khởi động lại postfix thành công (resolved). "
                "Trả JSON gồm: highest_severity ('warning' hoặc 'critical'), final_status ('open' hoặc 'resolved'), "
                "và total_events (số nguyên).\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
            ),
            "grading": "json",
            "answer": {"highest_severity": "critical", "final_status": "resolved", "total_events": 4},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        # ---- IT Helpdesk: 3 hard ----
        {
            "case_id": "clean_it_h09",
            "lineage": "clean_it_h09",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "hard",
            "prompt": (
                "Sau khi xoay vòng (rotate) chứng chỉ ký SAML trên Identity Provider nội bộ lúc 02:00 sáng, "
                "nhân viên đăng nhập cổng ERP gặp vòng lặp chuyển hướng vô tận (redirect loop) giữa IdP và ERP, "
                "trong khi ứng dụng VPN vẫn đăng nhập bình thường. "
                "Hãy phân tích các nguyên nhân gốc khả dĩ, cách kiểm chứng nhanh từng giả thuyết mà không làm gián đoạn VPN, "
                "và kế hoạch khắc phục kèm phương án rollback an toàn."
            ),
            "grading": "rubric",
            "answer": None,
            "rubric": [
                "Giải thích được vì sao VPN không lỗi còn ERP bị redirect loop (chứng chỉ/metadata cũ phía SP ERP, lệch thời gian đồng hồ hoặc cache session/cookie).",
                "Đề xuất bước kiểm tra cô lập phía ERP/SAML assertion trước khi chạm vào IdP dùng chung với VPN.",
                "Nêu thứ tự xử lý có kiểm soát và điều kiện/bước rollback nếu cập nhật metadata mới thất bại.",
            ],
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h10",
            "lineage": "clean_it_h10",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "hard",
            "prompt": (
                "Dịch vụ nội bộ dùng PostgreSQL với pool tối đa 40 kết nối bỗng báo lỗi 'connection pool exhausted' vào đầu giờ sáng, "
                "CPU DB chỉ ở mức 35% nhưng số query trạng thái 'idle in transaction' tăng vọt và client liên tục retry không có backoff. "
                "Chẩn đoán cơ chế gây nghẽn dây chuyền, nêu các lệnh/chỉ số cần kiểm tra ngay trên PostgreSQL và đề xuất phương án xử lý ngắn hạn lẫn dài hạn."
            ),
            "grading": "rubric",
            "answer": None,
            "rubric": [
                "Nhận diện được vấn đề giữ kết nối ('idle in transaction' không commit/rollback) cộng hưởng với retry storm từ client khiến pool cạn dù CPU DB thấp.",
                "Đề xuất kiểm tra cụ thể (ví dụ pg_stat_activity, lock/blocking query, thời gian transaction) thay vì tăng mù quáng max_connections.",
                "Phân tách giải pháp khẩn cấp (ngắt session treo/hạn chế retry) và giải pháp gốc (idle_in_transaction_session_timeout, đóng transaction đúng cách, exponential backoff + jitter).",
            ],
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_it_h11",
            "lineage": "clean_it_h11",
            "domain": "it-helpdesk",
            "app_id": APP_IDS["it-helpdesk"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "hard",
            "prompt": (
                "Công ty có 300 nhân viên làm việc từ xa đang phàn nàn họp video bị giật khi bật Full-Tunnel VPN. "
                "Đội IT đang cân nhắc chuyển sang Split-Tunnel VPN hoặc triển khai Zero-Trust Access Proxy cho các ứng dụng nội bộ, "
                "nhưng bộ phận An ninh mạng bắt buộc mọi truy cập tới kho mã nguồn và hệ thống tài chính phải kiểm tra trạng thái thiết bị (device posture) và ghi log egress. "
                "So sánh hai phương án theo các ràng buộc trên và đề xuất lộ trình triển khai khả thi trong 4 tuần."
            ),
            "grading": "rubric",
            "answer": None,
            "rubric": [
                "So sánh rõ ưu/nhược điểm của Split-Tunnel VPN và Zero-Trust Access Proxy về băng thông, kiểm soát device posture và ghi log egress.",
                "Đáp ứng đúng ràng buộc an ninh mạng đối với kho mã nguồn và hệ thống tài chính (không để lọt truy cập thiếu kiểm tra thiết bị).",
                "Đưa ra lựa chọn đề xuất có lý do đánh đổi rõ ràng và lộ trình chuyển đổi hợp lý theo giai đoạn trong 4 tuần.",
            ],
            "source": "clean_v1_synthetic_heldout",
        },
        # ---- CSKH: 6 easy ----
        {
            "case_id": "clean_cs_h01",
            "lineage": "clean_cs_h01",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "extraction",
            "difficulty": "easy",
            "prompt": (
                "Trích xuất mã đơn hàng và số tiền hoàn (chỉ số nguyên VND) từ ghi chú sau: "
                "'Khách hủy đơn DH-90812 trước khi đóng gói, cần hoàn 245000 đ về ví.' "
                "Trả JSON gồm order_id và refund_vnd.\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
            ),
            "grading": "json",
            "answer": {"order_id": "DH-90812", "refund_vnd": 245000},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h02",
            "lineage": "clean_cs_h02",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "conversion",
            "difficulty": "easy",
            "prompt": "Đơn hàng có giá gốc 500000 đồng được áp dụng giảm giá 15%. Số tiền khách phải trả sau giảm giá là bao nhiêu đồng? Chỉ trả về con số.",
            "grading": "reference",
            "answer": "425000",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h03",
            "lineage": "clean_cs_h03",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "general",
            "difficulty": "easy",
            "prompt": (
                "Chính sách voucher GIAM50 chỉ áp dụng cho đơn từ 300000 đồng trở lên và không áp dụng cho nhóm hàng thẻ cào. "
                "Khách mua áo khoác 280000 đồng. Trả JSON với khóa eligible (boolean) và reason_code ('du_dieu_kien', 'chua_du_gia_tri', hoặc 'sai_nhom_hang').\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
            ),
            "grading": "json",
            "answer": {"eligible": False, "reason_code": "chua_du_gia_tri"},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h04",
            "lineage": "clean_cs_h04",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "conversion",
            "difficulty": "easy",
            "prompt": "Quy đổi 1250 điểm thưởng khách hàng thành tiền mặt theo tỷ lệ 100 điểm = 5000 đồng. Khách nhận được bao nhiêu đồng? Chỉ trả về con số.",
            "grading": "reference",
            "answer": "62500",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h05",
            "lineage": "clean_cs_h05",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "question_answering",
            "difficulty": "easy",
            "prompt": (
                "Khách hỏi gói giao nhanh nội thành mất tối đa 2 ngày và giao tiêu chuẩn mất 5 ngày. "
                "Đơn đặt ngày 10/11 bằng gói giao nhanh thì hạn giao muộn nhất là ngày nào trong tháng 11? "
                "Chỉ trả về định dạng DD/MM."
            ),
            "grading": "reference",
            "answer": "12/11",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h06",
            "lineage": "clean_cs_h06",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "general",
            "difficulty": "easy",
            "prompt": (
                "Phân loại khiếu nại khách hàng vào đúng một nhóm: giao_tre, sai_san_pham, hoan_tien, bao_hanh. "
                "Tin nhắn: 'Tôi đặt tai nghe màu đen nhưng hộp mở ra lại là màu trắng.' Chỉ trả tên nhóm."
            ),
            "grading": "reference",
            "answer": "sai_san_pham",
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        # ---- CSKH: 3 medium ----
        {
            "case_id": "clean_cs_h07",
            "lineage": "clean_cs_h07",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "conversion",
            "difficulty": "medium",
            "prompt": (
                "Khách mua gói thành viên năm giá 1200000 đồng (cho 12 tháng), đã dùng hết 3 tháng đầu và yêu cầu hủy giữa kỳ. "
                "Chính sách tính tiền hoàn theo 9 tháng còn lại (tỷ lệ theo tháng), sau đó trừ phí xử lý hủy sớm 50000 đồng. "
                "Tính số tiền hoàn cuối cùng (VND) và số tháng còn lại.\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa remaining_months và final_refund_vnd."
            ),
            "grading": "json",
            "answer": {"remaining_months": 9, "final_refund_vnd": 850000},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h08",
            "lineage": "clean_cs_h08",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "medium",
            "prompt": (
                "Khách trả lại một đơn hàng gồm 2 món đều có giá 200000 đồng/món. "
                "Món A còn nguyên tem nên hoàn 100%, món B đã bóc hộp nên trừ phí tái nhập kho 15% giá trị món B; "
                "phí vận chuyển chiều đi 30000 đồng không được hoàn lại. "
                "Trả JSON gồm item_a_refund, item_b_refund và total_refund (tất cả là số nguyên VND).\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
            ),
            "grading": "json",
            "answer": {"item_a_refund": 200000, "item_b_refund": 170000, "total_refund": 370000},
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h09",
            "lineage": "clean_cs_h09",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "summarization",
            "difficulty": "medium",
            "prompt": (
                "Tóm tắt lịch sử xử lý khiếu nại DH-5501: "
                "Lượt 1 (10/11): Khách báo kiện hàng móp góc khi nhận. "
                "Lượt 2 (11/11): CSKH yêu cầu ảnh chụp tem vận đơn. "
                "Lượt 3 (11/11): Khách gửi đủ 3 ảnh. "
                "Lượt 4 (12/11): Kho xác nhận lỗi do vận chuyển và hẹn gửi bù phụ kiện trong 2 ngày. "
                "Trả JSON gồm: order_id, fault_owner ('van_chuyen' hoặc 'khach_hang'), missing_evidence (boolean), "
                "và resolution ('doi_bu_phu_kien' hoặc 'tu_choi').\n"
                "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
            ),
            "grading": "json",
            "answer": {
                "order_id": "DH-5501",
                "fault_owner": "van_chuyen",
                "missing_evidence": False,
                "resolution": "doi_bu_phu_kien",
            },
            "rubric": None,
            "source": "clean_v1_synthetic_heldout",
        },
        # ---- CSKH: 2 hard ----
        {
            "case_id": "clean_cs_h10",
            "lineage": "clean_cs_h10",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "hard",
            "prompt": (
                "Trong đợt flash sale, hệ thống thanh toán bị timeout khiến một khách hàng bị trừ tiền thẻ 2 lần cho cùng giỏ hàng 3 món, "
                "nhưng hệ thống kho đã tách làm 2 đơn riêng: Đơn 1 gồm 2 món đã bàn giao cho đơn vị vận chuyển, Đơn 2 gồm 1 món đang chờ lấy hàng. "
                "Khách gọi lên yêu cầu hoàn ngay toàn bộ khoản trừ thừa nhưng không muốn mất ưu đãi flash sale của 3 món đã đặt. "
                "Đề xuất quy trình xử lý phối hợp giữa CSKH, Thanh toán và Kho để giải quyết dứt điểm mà không hủy nhầm toàn bộ đơn hoặc hoàn thiếu/thừa."
            ),
            "grading": "rubric",
            "answer": None,
            "rubric": [
                "Xử lý chính xác trường hợp trừ tiền 2 lần vs tách đơn (giữ ưu đãi flash sale, không hủy nhầm Đơn 1 đã xuất kho).",
                "Phân biệt phương án cho Đơn 2 đang chờ lấy hàng (hủy/chặn xuất phần trùng và đối soát giao dịch trùng lặp với cổng thanh toán).",
                "Nêu rõ thông tin minh bạch cần phản hồi cho khách (mốc thời gian hoàn tiền, mã đơn còn hiệu lực) và tránh tạo rủi ro hoàn thừa.",
            ],
            "source": "clean_v1_synthetic_heldout",
        },
        {
            "case_id": "clean_cs_h11",
            "lineage": "clean_cs_h11",
            "domain": "cskh",
            "app_id": APP_IDS["cskh"],
            "split": "heldout",
            "task_type": "reasoning",
            "difficulty": "hard",
            "prompt": (
                "Một khách hàng hạng Kim Cương đặt đơn quà tặng doanh nghiệp trị giá 18 triệu đồng cần giao trong hôm nay, "
                "nhưng đơn bị hệ thống tự động gắn cờ nghi ngờ gian lận (fraud hold) vì địa chỉ giao khác địa chỉ thanh toán và đổi thẻ mới. "
                "Khách đang bức xúc vì trễ lịch sự kiện công ty. "
                "Thiết kế kịch bản xử lý vừa tuân thủ quy trình xác minh chống gian lận (không tự ý bỏ qua kiểm tra), "
                "vừa giảm thiểu chậm trễ và giữ chân khách VIP."
            ),
            "grading": "rubric",
            "answer": None,
            "rubric": [
                "Giữ nguyên nguyên tắc không bỏ qua bước xác minh gian lận với giao dịch giá trị cao/rủi ro.",
                "Đưa ra quy trình xác minh nhanh/ưu tiên (fast-track verification qua kênh an toàn như OTP/xác thực chủ thẻ) để kịp giao trong ngày nếu hợp lệ.",
                "Kèm phương án giao tiếp đồng cảm, trung thực về lý do bảo vệ tài khoản và hướng bồi thường/hỗ trợ vận chuyển hỏa tốc phù hợp hạng Kim Cương.",
            ],
            "source": "clean_v1_synthetic_heldout",
        },
    ]


def _load_exclusions() -> tuple[set[str], set[str], set[str]]:
    cohort48 = json.loads((ROOT / "handoff/evidence/pilot-cohort-48.json").read_text(encoding="utf-8"))
    used_48 = {item["case_id"] for rows in cohort48["domains"].values() for item in rows}

    heldout_ans = ROOT / "results/f05-heldout-e2e/answers_mini54.jsonl"
    used_64 = {row["case_id"] for row in read_jsonl(heldout_ans)} if heldout_ans.exists() else set()

    excluded_prompts: set[str] = set()
    for dom in DOMAINS:
        for split in ("dev", "test"):
            for row in read_jsonl(DATASETS / "routing_pilot" / dom / f"{split}.jsonl"):
                if row["case_id"] in used_48 or row["case_id"] in used_64:
                    excluded_prompts.add(normalize_prompt(row["prompt"]))
    for row in read_jsonl(DATASETS / "routing_supplement/answers.jsonl"):
        cid = f"attached_{row['id']}"
        if cid in used_48 or cid in used_64:
            excluded_prompts.add(normalize_prompt(row["prompt"]))

    return used_48, used_64, excluded_prompts


def _convert_supp_row(row: dict, split_label: str) -> dict:
    domain = SUPP_APP_TO_DOMAIN[row["app"]]
    source = "routing_supplement_dev" if split_label == "dev" else "routing_supplement_heldout"
    task_type = TASK_MAP.get(row["task_type"], row["task_type"])
    return {
        "case_id": f"attached_{row['id']}",
        "lineage": f"attached_{row['id']}",
        "domain": domain,
        "app_id": APP_IDS[domain],
        "split": split_label,
        "task_type": task_type,
        "difficulty": row["difficulty_guess"],
        "prompt": _safe_text(row["prompt"]),
        "grading": row["grading"],
        "answer": _safe_text(row["reference_answer"]) if row["grading"] == "reference" else None,
        "rubric": [_safe_text(item) for item in row["rubric"]] if row["grading"] == "rubric" else None,
        "source": source,
    }


def _convert_pilot_row(row: dict, domain: str) -> dict:
    task_type = TASK_MAP.get(row["task_type"], row["task_type"])
    return {
        "case_id": row["case_id"],
        "lineage": row["lineage"],
        "domain": domain,
        "app_id": APP_IDS[domain],
        "split": "dev",
        "task_type": task_type,
        "difficulty": row["difficulty"],
        "prompt": _safe_text(row["prompt"]),
        "grading": "json",
        "answer": row["answer"],
        "rubric": None,
        "source": "routing_pilot_dev",
    }


def build_clean_suite(out_dir: Path = OUT_DIR) -> dict:
    rng = random.Random(SEED)
    used_48, used_64, excluded_prompts = _load_exclusions()

    supp_all = [
        row for row in read_jsonl(DATASETS / "routing_supplement/answers.jsonl")
        if row["app"] in SUPP_APP_TO_DOMAIN
    ]

    dev_cases: list[dict] = []
    heldout_cases: list[dict] = []

    for domain in DOMAINS:
        # 1) Supplement dev untouched
        supp_dev = [
            _convert_supp_row(row, "dev")
            for row in supp_all
            if SUPP_APP_TO_DOMAIN[row["app"]] == domain
            and row["split"] == "dev"
            and f"attached_{row['id']}" not in used_48
            and normalize_prompt(row["prompt"]) not in excluded_prompts
        ]
        supp_dev.sort(key=lambda item: item["case_id"])

        # 2) Pilot dev untouched & no tool calls
        pilot_dev = [
            _convert_pilot_row(row, domain)
            for row in read_jsonl(DATASETS / "routing_pilot" / domain / "dev.jsonl")
            if not row.get("calls")
            and row["case_id"] not in used_48
            and normalize_prompt(row["prompt"]) not in excluded_prompts
        ]
        pilot_dev.sort(key=lambda item: item["case_id"])

        used_pilot_lineages: set[str] = set()

        def pick_pilot(diff: str, count: int, pool=pilot_dev, seen=used_pilot_lineages) -> list[dict]:
            candidates = [c for c in pool if c["difficulty"] == diff and c["lineage"] not in seen]
            rng.shuffle(candidates)
            picked = candidates[:count]
            if len(picked) != count:
                raise RuntimeError(f"Not enough pilot dev cases for {domain}/{diff}: {len(picked)} < {count}")
            for c in picked:
                seen.add(c["lineage"])
            return picked

        # Easy: 6 supp (reference) + 4 pilot
        supp_easy = [c for c in supp_dev if c["difficulty"] == "easy" and c["grading"] == "reference"]
        rng.shuffle(supp_easy)
        if len(supp_easy) < 6:
            raise RuntimeError(f"Not enough supp_dev easy for {domain}")
        dev_cases.extend(supp_easy[:6])
        dev_cases.extend(pick_pilot("easy", 4))

        # Medium: 7 supp (reference first, then rubric) + 3 pilot
        supp_med_ref = [c for c in supp_dev if c["difficulty"] == "medium" and c["grading"] == "reference"]
        supp_med_rub = [c for c in supp_dev if c["difficulty"] == "medium" and c["grading"] == "rubric"]
        rng.shuffle(supp_med_ref)
        rng.shuffle(supp_med_rub)
        supp_med = (supp_med_ref + supp_med_rub)[:7]
        if len(supp_med) < 7:
            raise RuntimeError(f"Not enough supp_dev medium for {domain}")
        dev_cases.extend(supp_med)
        dev_cases.extend(pick_pilot("medium", 3))

        # Hard: 6 supp + 4 pilot
        supp_hard = [c for c in supp_dev if c["difficulty"] == "hard"]
        rng.shuffle(supp_hard)
        if len(supp_hard) < 6:
            raise RuntimeError(f"Not enough supp_dev hard for {domain}")
        dev_cases.extend(supp_hard[:6])
        dev_cases.extend(pick_pilot("hard", 4))

        # Held-out: untouched supp_heldout in this domain
        supp_held = [
            _convert_supp_row(row, "heldout")
            for row in supp_all
            if SUPP_APP_TO_DOMAIN[row["app"]] == domain
            and row["split"] == "heldout"
            and f"attached_{row['id']}" not in used_64
            and normalize_prompt(row["prompt"]) not in excluded_prompts
        ]
        supp_held.sort(key=lambda item: item["case_id"])
        heldout_cases.extend(supp_held)

    heldout_cases.extend(_synthetic_heldout_cases())

    dev_cases.sort(key=lambda c: (c["domain"], c["difficulty"], c["case_id"]))
    heldout_cases.sort(key=lambda c: (c["domain"], c["difficulty"], c["case_id"]))

    validate_suite(dev_cases, heldout_cases, used_48, used_64, excluded_prompts)

    out_dir.mkdir(parents=True, exist_ok=True)
    dev_bytes = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in dev_cases).encode("utf-8")
    held_bytes = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in heldout_cases).encode("utf-8")
    (out_dir / "dev.jsonl").write_bytes(dev_bytes)
    (out_dir / "heldout.jsonl").write_bytes(held_bytes)

    manifest = {
        "version": "clean_v1",
        "seed": SEED,
        "domains": list(DOMAINS),
        "heldout_sealed": True,
        "counts": {
            "dev": {
                "total": len(dev_cases),
                "by_domain_difficulty": {
                    f"{d}:{diff}": sum(1 for c in dev_cases if c["domain"] == d and c["difficulty"] == diff)
                    for d in DOMAINS for diff in DIFFICULTIES
                },
                "by_grading": dict(Counter(c["grading"] for c in dev_cases)),
                "by_source": dict(Counter(c["source"] for c in dev_cases)),
            },
            "heldout": {
                "total": len(heldout_cases),
                "by_domain_difficulty": {
                    f"{d}:{diff}": sum(1 for c in heldout_cases if c["domain"] == d and c["difficulty"] == diff)
                    for d in DOMAINS for diff in DIFFICULTIES
                },
                "by_grading": dict(Counter(c["grading"] for c in heldout_cases)),
                "by_source": dict(Counter(c["source"] for c in heldout_cases)),
            },
        },
        "sha256": {
            "dev.jsonl": sha256_bytes(dev_bytes),
            "heldout.jsonl": sha256_bytes(held_bytes),
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def validate_suite(
    dev_cases: list[dict],
    heldout_cases: list[dict],
    used_48: set[str],
    used_64: set[str],
    excluded_prompts: set[str],
) -> None:
    assert len(dev_cases) == 60, f"Expected 60 dev cases, got {len(dev_cases)}"
    assert len(heldout_cases) == 36, f"Expected 36 heldout cases, got {len(heldout_cases)}"

    for d in DOMAINS:
        for diff in DIFFICULTIES:
            d_cnt = sum(1 for c in dev_cases if c["domain"] == d and c["difficulty"] == diff)
            h_cnt = sum(1 for c in heldout_cases if c["domain"] == d and c["difficulty"] == diff)
            assert d_cnt == 10, f"dev {d}/{diff} = {d_cnt} != 10"
            assert h_cnt == 6, f"heldout {d}/{diff} = {h_cnt} != 6"

    all_cases = dev_cases + heldout_cases
    for c in all_cases:
        assert c["domain"] in DOMAINS
        assert c["app_id"] == APP_IDS[c["domain"]]
        assert c["task_type"] in TASK_TYPES, f"Invalid task_type: {c['task_type']}"
        assert c["difficulty"] in DIFFICULTIES, f"Invalid difficulty: {c['difficulty']}"
        assert c["grading"] in ("json", "reference", "rubric")
        norm = normalize_prompt(c["prompt"])
        assert norm not in excluded_prompts, f"Contaminated prompt in {c['case_id']}"
        for ex in PROMPT_EXAMPLES:
            assert ex not in norm, f"Prompt example leak in {c['case_id']}: {ex}"
        assert c["case_id"] not in used_48 and c["case_id"] not in used_64

    dev_ids = {c["case_id"] for c in dev_cases}
    held_ids = {c["case_id"] for c in heldout_cases}
    assert len(dev_ids) == len(dev_cases)
    assert len(held_ids) == len(heldout_cases)
    assert not (dev_ids & held_ids)

    dev_lin = {(c["domain"], c["lineage"]) for c in dev_cases}
    held_lin = {(c["domain"], c["lineage"]) for c in heldout_cases}
    assert not (dev_lin & held_lin)

    dev_prompts = {normalize_prompt(c["prompt"]) for c in dev_cases}
    held_prompts = {normalize_prompt(c["prompt"]) for c in heldout_cases}
    assert len(dev_prompts) == len(dev_cases)
    assert len(held_prompts) == len(heldout_cases)
    assert not (dev_prompts & held_prompts)


def main() -> int:
    manifest = build_clean_suite()
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
