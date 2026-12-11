import { APP_NAME } from "@/lib/brand";

// Phần cảnh 3D trong trang giới thiệu: hai bước lướt, chữ ngắn, không mô tả chi tiết quy trình.
const vi = {
  label: APP_NAME,
  steps: [
    ["Một điểm kết nối", "Mọi ứng dụng trong doanh nghiệp cùng đi qua một cổng duy nhất."],
    ["Đúng mô hình cho từng việc", `${APP_NAME} đưa mỗi yêu cầu tới mô hình AI phù hợp, nhanh và ổn định.`],
  ] as [string, string][],
  scene: {
    apps: ["Ứng dụng A", "Ứng dụng B", "Ứng dụng C"],
    hub: APP_NAME,
    models: ["Mô hình AI", "Mô hình AI", "Mô hình AI", "Mô hình AI"],
  },
};

const en: typeof vi = {
  label: APP_NAME,
  steps: [
    ["One point of connection", "Every application in your business goes through a single gateway."],
    ["The right model for each task", `${APP_NAME} sends each request to a suitable AI model, fast and reliably.`],
  ],
  scene: {
    apps: ["App A", "App B", "App C"],
    hub: APP_NAME,
    models: ["AI model", "AI model", "AI model", "AI model"],
  },
};

export const flowContent = { vi, en };
export type SceneLabels = typeof vi.scene;
