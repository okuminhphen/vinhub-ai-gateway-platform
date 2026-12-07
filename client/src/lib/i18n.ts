"use client";

// Ngôn ngữ của khung dashboard, hướng dẫn và trang Cài đặt. Nội dung các màn F01–F05 chưa được dịch.
import { useSyncExternalStore } from "react";

export type Language = "vi" | "en";

const storageKey = "p135.dashboard.language";
const changed = "p135:language";
let fallback: Language = "vi";

function current(): Language {
  if (typeof window === "undefined") return fallback;
  try {
    return localStorage.getItem(storageKey) === "en" ? "en" : "vi";
  } catch {
    return fallback;
  }
}

function subscribe(listener: () => void) {
  window.addEventListener("storage", listener);
  window.addEventListener(changed, listener);
  return () => {
    window.removeEventListener("storage", listener);
    window.removeEventListener(changed, listener);
  };
}

export function setLanguage(language: Language) {
  fallback = language;
  try {
    localStorage.setItem(storageKey, language);
  } catch {
    /* Trình duyệt chặn lưu cục bộ: chỉ giữ trong phiên này. */
  }
  window.dispatchEvent(new Event(changed));
}

const vi = {
  groupGateway: "AI Gateway",
  groupObserve: "Quan sát",
  settings: "Cài đặt",
  showGuide: "Xem hướng dẫn",
  account: "Tài khoản",
  signOut: "Đăng xuất",
  signingOut: "Đang đăng xuất…",
  appReport: "Báo cáo của app",
  appearance: "Giao diện",
  appearanceHint: "Chọn sáng, tối hoặc theo thiết bị của bạn.",
  themeSystem: "Theo hệ thống",
  themeLight: "Sáng",
  themeDark: "Tối",
  language: "Ngôn ngữ",
  languageHint: "Áp dụng cho các trang trong dashboard. Một số nhãn trạng thái và thông báo từ máy chủ vẫn là tiếng Việt.",
  email: "Email",
  role: "Vai trò",
  guideTitle: "Hướng dẫn bắt đầu",
  guideHint: "Xem lại tour 4 bước giới thiệu các mục chính.",
  step: "Bước",
  openSection: "Mở mục này",
  skip: "Bỏ qua",
  back: "Quay lại",
  next: "Tiếp",
  finish: "Xong",
  tour1Title: "Tạo ứng dụng và key",
  tour1Body: "Mỗi ứng dụng có Gateway key riêng. Bắt đầu ở mục Applications & Keys trong menu.",
  tour2Title: "Gửi request đầu tiên",
  tour2Body: "Mở Playground, gõ một câu hỏi và xem router chọn model nào, vì sao.",
  tour3Title: "Xem lại request",
  tour3Body: "Request Traces cho biết model, chi phí, latency và fallback của từng lượt.",
  tour4Title: "Theo dõi tổng quan",
  tour4Body: "Overview tóm tắt tình trạng gateway trong khoảng thời gian bạn chọn.",
  startTitle: "Bắt đầu trong 4 bước",
  startDone: "Bạn đã hoàn tất các bước bắt đầu",
  completed: "Đã xong",
  hide: "Ẩn",
  showSteps: "Hiện các bước bắt đầu",
  progress: "Tiến độ bắt đầu",
  createApp: "Tạo ứng dụng",
  createAppBody: "Đặt tên cho hệ thống sẽ gọi gateway.",
  createAppAction: "Mở Applications",
  getKey: "Lấy Gateway key",
  getKeyBody: "Key chỉ hiện một lần, hãy lưu lại.",
  getKeyAction: "Tạo key",
  tryPlayground: "Thử trong Playground",
  tryPlaygroundBody: "Xem model được chọn và lý do định tuyến.",
  tryPlaygroundAction: "Mở Playground",
  firstTrace: "Xem trace đầu tiên",
  firstTraceBody: "Kiểm tra chi phí, latency và fallback.",
  firstTraceAction: "Mở Request Traces",
};

export type Messages = typeof vi;

const en: Messages = {
  groupGateway: "AI Gateway",
  groupObserve: "Observability",
  settings: "Settings",
  showGuide: "Show guide",
  account: "Account",
  signOut: "Sign out",
  signingOut: "Signing out…",
  appReport: "Application report",
  appearance: "Appearance",
  appearanceHint: "Choose light, dark or follow your device.",
  themeSystem: "System",
  themeLight: "Light",
  themeDark: "Dark",
  language: "Language",
  languageHint: "Applies to the dashboard pages. Some status labels and server messages are still in Vietnamese.",
  email: "Email",
  role: "Role",
  guideTitle: "Getting started guide",
  guideHint: "Replay the 4-step tour of the main sections.",
  step: "Step",
  openSection: "Open this section",
  skip: "Skip",
  back: "Back",
  next: "Next",
  finish: "Done",
  tour1Title: "Create an application and key",
  tour1Body: "Each application has its own Gateway key. Start with Applications & Keys in the menu.",
  tour2Title: "Send your first request",
  tour2Body: "Open Playground, ask a question and see which model the router picks, and why.",
  tour3Title: "Review requests",
  tour3Body: "Request Traces shows the model, cost, latency and fallback of every call.",
  tour4Title: "Watch the overview",
  tour4Body: "Overview summarises the gateway over the time range you choose.",
  startTitle: "Get started in 4 steps",
  startDone: "You have completed the getting started steps",
  completed: "Done",
  hide: "Hide",
  showSteps: "Show getting started steps",
  progress: "Getting started progress",
  createApp: "Create an application",
  createAppBody: "Name the system that will call the gateway.",
  createAppAction: "Open Applications",
  getKey: "Get a Gateway key",
  getKeyBody: "The key is shown only once, so save it.",
  getKeyAction: "Create key",
  tryPlayground: "Try the Playground",
  tryPlaygroundBody: "See the chosen model and the routing reason.",
  tryPlaygroundAction: "Open Playground",
  firstTrace: "View your first trace",
  firstTraceBody: "Check cost, latency and fallback.",
  firstTraceAction: "Open Request Traces",
};

export function useLanguage() {
  const language = useSyncExternalStore(subscribe, current, (): Language => "vi");
  return { language, t: language === "en" ? en : vi };
}

/** Chọn chuỗi theo ngôn ngữ hiện tại. AppShell dựng lại nội dung trang khi đổi ngôn ngữ. */
export function tr(vietnamese: string, english: string) {
  return current() === "en" ? english : vietnamese;
}

/** Mã locale theo ngôn ngữ hiện tại, dùng cho số, tiền và ngày để EN không hiện dấu phẩy thập phân kiểu Việt. */
export function localeTag() {
  return current() === "en" ? "en-US" : "vi-VN";
}

/** Bộ định dạng số theo ngôn ngữ hiện tại. Chọn locale mỗi lần gọi nên đổi ngôn ngữ có hiệu lực ngay. */
export function numberFormat(options?: Intl.NumberFormatOptions) {
  const cache = new Map<string, Intl.NumberFormat>();
  return {
    format(value: number | bigint) {
      const locale = localeTag();
      let formatter = cache.get(locale);
      if (!formatter) cache.set(locale, formatter = new Intl.NumberFormat(locale, options));
      return formatter.format(value);
    },
  };
}

/** Bộ định dạng ngày giờ theo ngôn ngữ hiện tại, cùng cách chọn locale như `numberFormat`. */
export function dateFormat(options?: Intl.DateTimeFormatOptions) {
  const cache = new Map<string, Intl.DateTimeFormat>();
  return {
    format(value: Date | number) {
      const locale = localeTag();
      let formatter = cache.get(locale);
      if (!formatter) cache.set(locale, formatter = new Intl.DateTimeFormat(locale, options));
      return formatter.format(value);
    },
  };
}
