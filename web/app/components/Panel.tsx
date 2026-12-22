import type { ReactNode } from "react";

export function Panel({ title, note, children, flex = "1 1 380px", table = true }: {
  title: string;
  note?: ReactNode;
  children: ReactNode;
  flex?: string;
  table?: boolean;
}) {
  return (
    <section className={table ? "panel panel-table" : "panel"} style={{ flex }}>
      <div className="panel-head">
        <h2>{title}</h2>
        {note && <span className="muted small">{note}</span>}
      </div>
      {children}
    </section>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "warn" | "error"; children: ReactNode }) {
  return <div className={`notice ${kind}`} role={kind === "error" ? "alert" : undefined}>{children}</div>;
}
