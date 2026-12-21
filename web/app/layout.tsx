import type { ReactNode } from "react";

export const metadata = {
  title: "Quant Lab",
  description: "Multi-asset trading and risk workstation",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body style={{ margin: 0, background: "#0E1116", color: "#E6EAF0", fontFamily: "Inter, system-ui, sans-serif" }}>
        {children}
      </body>
    </html>
  );
}
