"use client";

import { useSyncExternalStore } from "react";

const themeKey = "p135.dashboard.theme";
const darkMedia = "(prefers-color-scheme: dark)";
type ThemePreference = "system" | "light" | "dark";
const defaultTheme = (): ThemePreference => "system";

function validPreference(value?: string | null): ThemePreference {
  return value === "light" || value === "dark" ? value : "system";
}

function currentTheme() {
  return validPreference(document.documentElement.dataset.themePreference);
}

function applyTheme(preference: ThemePreference, darkSystem: boolean) {
  const { dataset } = document.documentElement;
  const theme = preference === "system" ? (darkSystem ? "dark" : "light") : preference;
  if (dataset.themePreference !== preference) dataset.themePreference = preference;
  if (dataset.theme !== theme) dataset.theme = theme;
}

function subscribe(listener: () => void) {
  const root = document.documentElement;
  const media = window.matchMedia(darkMedia);
  function restore() {
    let preference = currentTheme();
    try {
      preference = validPreference(window.localStorage.getItem(themeKey));
    } catch {
      // Tùy chọn vẫn dùng được trong phiên khi trình duyệt chặn lưu cục bộ.
    }
    applyTheme(preference, media.matches);
  }
  function sync(event: StorageEvent) {
    if (event.key === themeKey || event.key === null) restore();
  }
  function syncSystem() {
    applyTheme(currentTheme(), media.matches);
  }
  restore();
  const observer = new MutationObserver(listener);
  observer.observe(root, { attributes: true, attributeFilter: ["data-theme-preference"] });
  window.addEventListener("storage", sync);
  media.addEventListener("change", syncSystem);
  return () => {
    observer.disconnect();
    window.removeEventListener("storage", sync);
    media.removeEventListener("change", syncSystem);
  };
}

/** Khôi phục và theo dõi tùy chọn đã lưu; AppShell gọi để mọi trang đều áp dụng đúng theme. */
export function useThemePreference() {
  const preference = useSyncExternalStore(subscribe, currentTheme, defaultTheme);

  function selectTheme(value: string) {
    const next = validPreference(value);
    applyTheme(next, window.matchMedia(darkMedia).matches);
    try {
      window.localStorage.setItem(themeKey, next);
    } catch {
      // Giữ theme vừa chọn trong DOM nếu trình duyệt chặn ghi.
    }
  }

  return [preference, selectTheme] as const;
}
