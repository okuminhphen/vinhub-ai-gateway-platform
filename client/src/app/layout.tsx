import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import "./globals.css";

export const metadata: Metadata = {
  title: "Trợ lý AI | P-135",
  description: "Giao diện chat với trợ lý AI của P-135.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="vi" className={GeistSans.variable}>
      <body>{children}</body>
    </html>
  );
}
