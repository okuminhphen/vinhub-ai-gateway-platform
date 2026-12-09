import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import { QueryProvider } from "@/components/QueryProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "SmartRoute AI Gateway | P-135",
  description: "Dashboard quản lý và theo dõi định tuyến của P-135.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="vi" className={GeistSans.variable}>
      <body>
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
