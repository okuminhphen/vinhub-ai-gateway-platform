import { APP_NAME } from "@/lib/brand";

// Nội dung trang giới thiệu: viết cho người đọc không chuyên kỹ thuật, không dùng thuật ngữ nội bộ.
const vi = {
  nav: ["Giải pháp", "Lợi ích", "Hỏi đáp"], signIn: "Đăng nhập", theme: "Đổi giao diện sáng hoặc tối",
  pill: "Nền tảng AI cho doanh nghiệp",
  title: "Một cổng kết nối", accent: "cho mọi mô hình AI.",
  lead: `${APP_NAME} giúp doanh nghiệp dùng nhiều mô hình AI qua một điểm truy cập duy nhất, an toàn hơn, tiết kiệm hơn và dễ quản lý hơn.`,
  start: "Bắt đầu ngay", more: "Tìm hiểu thêm",
  valuesTitle: `Vì sao chọn ${APP_NAME}`,
  valuesLead: "Mọi thứ doanh nghiệp cần để đưa AI vào vận hành, gói gọn trong một nền tảng.",
  values: [
    ["hub", "Kết nối tập trung", "Một cổng duy nhất cho nhiều mô hình AI. Đổi nhà cung cấp mà không phải sửa ứng dụng."],
    ["speed", "Tối ưu chi phí và tốc độ", "Tự động chọn mô hình phù hợp cho từng yêu cầu, cân bằng giữa chất lượng, chi phí và thời gian phản hồi."],
    ["shield", "Bảo mật và an toàn", "Bảo vệ dữ liệu nhạy cảm và kiểm soát quyền truy cập cho từng ứng dụng trong doanh nghiệp."],
    ["chart", "Minh bạch và dễ theo dõi", "Nắm rõ hiệu quả và chi phí sử dụng AI qua một bảng điều khiển trực quan."],
    ["pulse", "Vận hành ổn định", "Khi một nhà cung cấp gặp sự cố, hệ thống tự chuyển sang mô hình khác để dịch vụ không bị gián đoạn."],
    ["check", "Thay đổi có kiểm chứng", "Đánh giá hiệu quả trước khi áp dụng thay đổi, để mỗi điều chỉnh đều có số liệu chứng minh."],
  ] as [string, string, string][],
  audienceTitle: "Lợi ích cho từng nhóm trong doanh nghiệp",
  audience: [
    ["Ban lãnh đạo", "Nắm rõ chi phí AI", "Theo dõi mức sử dụng và chi phí theo từng ứng dụng, ra quyết định dựa trên số liệu thật."],
    ["Đội phát triển", "Tích hợp nhanh", "Kết nối một lần là dùng được nhiều mô hình, không phải viết lại khi đổi nhà cung cấp."],
    ["Quản trị hệ thống", "Kiểm soát chặt chẽ", "Phân quyền theo ứng dụng và duyệt mọi thay đổi quan trọng trước khi áp dụng."],
  ] as [string, string, string][],
  faqTitle: "Câu hỏi thường gặp",
  faqLead: "Chưa thấy câu trả lời bạn cần? Đăng nhập để trải nghiệm trực tiếp.",
  faq: [
    [`${APP_NAME} phù hợp với doanh nghiệp nào?`, "Mọi tổ chức đang hoặc sắp dùng nhiều mô hình AI cho các ứng dụng nội bộ và muốn quản lý tập trung."],
    ["Ứng dụng hiện có có phải viết lại không?", `Không. Ứng dụng chỉ cần trỏ tới ${APP_NAME} thay vì gọi trực tiếp từng nhà cung cấp.`],
    ["Dữ liệu của doanh nghiệp có an toàn không?", `${APP_NAME} bảo vệ thông tin nhạy cảm trước khi gửi đi và chỉ cho phép những ứng dụng được cấp quyền.`],
    ["Làm sao biết AI đang tốn bao nhiêu?", "Bảng điều khiển hiển thị chi phí, tốc độ và mức sử dụng theo từng ứng dụng và từng mô hình."],
  ] as [string, string][],
  endTitle: "Sẵn sàng bắt đầu?", endText: "Đăng nhập để kết nối ứng dụng đầu tiên của bạn.",
};

const en: typeof vi = {
  nav: ["Solution", "Benefits", "FAQ"], signIn: "Sign in", theme: "Switch light or dark theme",
  pill: "AI platform for business",
  title: "One gateway", accent: "for every AI model.",
  lead: `${APP_NAME} lets your business use many AI models through a single access point: safer, more cost-efficient and easier to manage.`,
  start: "Get started", more: "Learn more",
  valuesTitle: `Why ${APP_NAME}`,
  valuesLead: "Everything a business needs to put AI into operation, in one platform.",
  values: [
    ["hub", "Centralised access", "One gateway for many AI models. Switch providers without changing your applications."],
    ["speed", "Optimised cost and speed", "Automatically picks the right model for each request, balancing quality, cost and response time."],
    ["shield", "Security and safety", "Protects sensitive data and controls access for every application in your organisation."],
    ["chart", "Clear visibility", "Understand AI performance and spending through an intuitive dashboard."],
    ["pulse", "Reliable operation", "When a provider has an outage, traffic moves to another model so your service keeps running."],
    ["check", "Evidence-based changes", "Measure the impact before applying a change, so every adjustment is backed by numbers."],
  ],
  audienceTitle: "Benefits for every team",
  audience: [
    ["Leadership", "Clear AI spending", "Track usage and cost per application, and decide based on real numbers."],
    ["Developers", "Fast integration", "Connect once to use many models, with no rewrite when switching providers."],
    ["IT administrators", "Tight control", "Permissions per application, and every important change reviewed before it goes live."],
  ],
  faqTitle: "Frequently asked questions",
  faqLead: "Can't find what you need? Sign in and try it yourself.",
  faq: [
    [`Which organisations is ${APP_NAME} for?`, "Any organisation using, or planning to use, several AI models in internal applications and wanting to manage them centrally."],
    ["Do existing applications need rewriting?", `No. Applications simply point to ${APP_NAME} instead of calling each provider directly.`],
    ["Is our data safe?", `${APP_NAME} protects sensitive information before it is sent and only allows permitted applications.`],
    ["How do we know what AI is costing us?", "The dashboard shows cost, speed and usage per application and per model."],
  ],
  endTitle: "Ready to get started?", endText: "Sign in to connect your first application.",
};

export const landingContent = { vi, en };
