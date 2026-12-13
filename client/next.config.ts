import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";
// HSTS và upgrade-insecure-requests chỉ bật khi build production chạy sau HTTPS (ENABLE_HSTS=true).
const httpsOnly = process.env.NODE_ENV === "production" && process.env.ENABLE_HSTS === "true";

/** Origin của backend mà dashboard gọi; trùng origin thì 'self' đã đủ. */
function apiOrigin(): string | null {
  try {
    return new URL(process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").origin;
  } catch {
    return null;
  }
}

// Không dùng nonce để giữ các trang static: script và style inline của Next cần 'unsafe-inline'.
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' blob: data:",
  "font-src 'self' data:",
  `connect-src 'self'${apiOrigin() ? ` ${apiOrigin()}` : ""}${isDev ? " ws: wss:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(httpsOnly ? ["upgrade-insecure-requests"] : []),
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
  ...(httpsOnly ? [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }] : []),
];

const nextConfig: NextConfig = {
  devIndicators: false,
  poweredByHeader: false,
  async redirects() {
    return process.env.NEXT_PUBLIC_HIDE_POLICY_TOOLS === "true"
      ? [{ source: "/trace-simulation", destination: "/requests", permanent: false }]
      : [];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
