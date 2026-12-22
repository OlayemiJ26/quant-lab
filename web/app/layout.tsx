import type { ReactNode } from "react";
import { Suspense } from "react";

import { Nav } from "./components/Nav";
import "./globals.css";

export const metadata = {
  title: "Quant Lab",
  description: "Multi-asset market data, pricing and risk workstation",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="stylesheet"
              href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" />
      </head>
      <body>
        <div className="shell">
          <Suspense fallback={<nav className="nav" />}>
            <Nav />
          </Suspense>
          <main className="main">
            <Suspense fallback={null}>{children}</Suspense>
          </main>
        </div>
      </body>
    </html>
  );
}
