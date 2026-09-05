import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ProductShell } from "@/components/shell";
import { getProductShellStatus } from "@/lib/db";

import "./globals.css";
import "./fonts.css";

export const metadata: Metadata = {
  title: { default: "ElevenVector", template: "%s · ElevenVector" },
  description: "Internal football prediction and market decision intelligence.",
  robots: { index: false, follow: false },
};

export default async function RootLayout({ children, match }: { children: ReactNode; match?: ReactNode }) {
  const system = await getProductShellStatus();
  return (
    <html lang="en">
      <body>
        <ProductShell system={system}>{children}</ProductShell>
        {match}
      </body>
    </html>
  );
}
