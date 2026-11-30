import type { Metadata } from "next";

import "./globals.css";
import { ViewerSession } from "@/components/layout/ViewerSession";
import { ThemeProvider } from "@/components/theme/ThemeProvider";

// Nonce CSP requires request-time HTML; do not cache a nonce across users.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "CloudForge AI",
  description:
    "Cloud-native platform engineering and AI-Ops console",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body>
        <ThemeProvider>
          <ViewerSession>{children}</ViewerSession>
        </ThemeProvider>
      </body>
    </html>
  );
}
