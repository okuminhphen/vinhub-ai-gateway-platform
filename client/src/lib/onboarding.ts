// Trạng thái hướng dẫn người mới, lưu theo từng tài khoản trên trình duyệt.
export type OnboardingFlag = "tourSeen" | "checklistHidden" | "tracesVisited";

const key = (userId: string, flag: OnboardingFlag) => `p135.onboarding.${userId}.${flag}`;

export function readFlag(userId: string, flag: OnboardingFlag): boolean {
  try {
    return localStorage.getItem(key(userId, flag)) === "1";
  } catch {
    return false;
  }
}

export function writeFlag(userId: string, flag: OnboardingFlag, value = true) {
  try {
    if (value) localStorage.setItem(key(userId, flag), "1");
    else localStorage.removeItem(key(userId, flag));
  } catch {
    /* localStorage không khả dụng: hướng dẫn sẽ hiện lại ở lần sau */
  }
}
