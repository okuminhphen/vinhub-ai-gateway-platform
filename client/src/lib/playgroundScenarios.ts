import { tr } from "./i18n";
import type { RequestSettings } from "./playgroundRequest";

/** Một request doanh nghiệp đầy đủ. Nội dung và số liệu đều tự viết, không lấy từ bộ dữ liệu đánh giá. */
export type Scenario = {
  id: string; label: string; system: string; prompt: string; attachment?: string; tools?: string; schema?: string;
  /** Kết quả mẫu cho từng tool, điền sẵn vào ô nhập kết quả. */
  results?: Record<string, string>;
};

export function composePrompt(prompt: string, attachment?: string): string {
  return attachment?.trim() ? `<tai_lieu>\n${attachment.trim()}\n</tai_lieu>\n\n${prompt.trim()}` : prompt.trim();
}

export const SCENARIOS: Scenario[] = [
  {
    id: "y-kien",
    get label() { return tr("Phân loại ý kiến khách", "Classify feedback"); },
    system: "Bạn là mô-đun phân tích ý kiến của hệ thống chăm sóc khách hàng. Mỗi lần gọi gồm một phản hồi của khách. Phân loại cảm xúc theo bộ nhãn: 0 = tiêu cực, 1 = trung tính, 2 = tích cực. Chỉ trả về mã nhãn.",
    prompt: "Giao hàng trễ ba ngày mà gọi tổng đài không ai nghe máy.",
  },
  {
    id: "dich",
    get label() { return tr("Dịch thông báo", "Translate a notice"); },
    system: "Bạn là mô-đun dịch thuật của phòng truyền thông nội bộ. Dịch văn bản của người dùng từ tiếng Việt sang tiếng Anh. Chỉ trả về bản dịch, không giải thích thêm.",
    prompt: "Hệ thống chấm công sẽ tạm dừng từ 22 giờ tối thứ Sáu đến 6 giờ sáng thứ Bảy để nâng cấp.",
  },
  {
    id: "hoa-don",
    get label() { return tr("Trích hóa đơn ra JSON", "Invoice to JSON"); },
    system: "Bạn là mô-đun trích xuất dữ liệu của phòng kế toán. Trả về đúng một đối tượng JSON theo schema. Chỉ dùng thông tin có trong tài liệu, không bịa thêm.",
    attachment: "HÓA ĐƠN số HD-0457, ngày 12/12/2026\nBên bán: Công ty Văn phòng phẩm Minh Tâm\nGiấy A4: 20 ram x 65.000 đ\nMực in: 2 hộp x 450.000 đ\nTổng cộng: 2.200.000 đ",
    prompt: "Trích thông tin hóa đơn.",
    schema: JSON.stringify({
      type: "object",
      properties: { so_hoa_don: { type: "string" }, ben_ban: { type: "string" }, tong_tien: { type: "integer" } },
      required: ["so_hoa_don", "ben_ban", "tong_tien"],
      additionalProperties: false,
    }, null, 2),
  },
  {
    id: "quy-dinh",
    get label() { return tr("Hỏi theo quy định nội bộ", "Ask an internal policy"); },
    system: "Bạn là trợ lý tra cứu quy định nội bộ. Trả lời ngắn gọn bằng tiếng Việt, chỉ dựa trên tài liệu trong thẻ <tai_lieu>. Không có thông tin thì nói không có.",
    attachment: "Nhân viên chính thức có 12 ngày phép mỗi năm. Cứ đủ 5 năm làm việc được cộng thêm 1 ngày. Phép chưa dùng được chuyển sang năm sau tối đa 5 ngày và phải dùng trước 31/3. Nghỉ từ 3 ngày liên tiếp phải báo trước 7 ngày.",
    prompt: "Câu hỏi: Tôi làm được 11 năm, năm ngoái còn dư 8 ngày phép. Năm nay tôi có tối đa bao nhiêu ngày phép?",
  },
  {
    id: "tai-chinh",
    get label() { return tr("Tính số liệu tài chính", "Financial figures"); },
    system: "Bạn là trợ lý phân tích tài chính. Dùng đúng số liệu trong bảng, nêu phép tính ngắn gọn rồi kết luận. Làm tròn một chữ số thập phân.",
    prompt: "<bang>\nChỉ tiêu (tỷ đồng) | Quý 2 | Quý 3\nDoanh thu thuần | 48,0 | 54,6\nGiá vốn | 31,2 | 36,4\nChi phí bán hàng | 6,1 | 7,3\nChi phí quản lý | 4,2 | 4,4\n</bang>\n\nBiên lợi nhuận gộp và biên lợi nhuận hoạt động quý 3 thay đổi bao nhiêu điểm phần trăm so với quý 2? Khoản nào ảnh hưởng nhiều nhất?",
  },
  {
    id: "don-hang",
    get label() { return tr("Tra đơn hàng bằng tool", "Order lookup with a tool"); },
    system: "Bạn là trợ lý đơn hàng. Cần thông tin đơn thì gọi tool, không tự đoán.",
    prompt: "Đơn DH123 của tôi đâu rồi?",
    tools: JSON.stringify([{
      type: "function",
      function: {
        name: "tra_cuu_don_hang",
        description: "Tra cứu trạng thái giao của một đơn hàng",
        parameters: {
          type: "object",
          properties: { ma_don: { type: "string", description: "Mã đơn, ví dụ DH123" } },
          required: ["ma_don"],
        },
      },
    }], null, 2),
    results: { tra_cuu_don_hang: '{"ma_don": "DH123", "trang_thai": "đang giao", "du_kien_giao": "16/12/2026"}' },
  },
];

/** Chọn kịch bản là thay toàn bộ cài đặt, không để sót tool hay schema của kịch bản trước. */
export function scenarioSettings(scenario: Scenario): RequestSettings {
  return {
    system: scenario.system, remember: true, tools: scenario.tools ?? "",
    output: scenario.schema ? "json_schema" : "text", schema: scenario.schema ?? "",
  };
}
