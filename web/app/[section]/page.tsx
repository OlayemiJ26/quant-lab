import Link from "next/link";
import { notFound } from "next/navigation";

import { SECTIONS, sectionBySlug } from "@/lib/sections";

export function generateStaticParams() {
  return SECTIONS.filter((s) => s.slug && !BUILT.has(s.slug)).map((s) => ({ section: s.slug }));
}

export const dynamicParams = false;

// Sections with their own pages (app/rates, app/fx, app/credit, app/equities); the rest are placeholders.
const BUILT = new Set(["rates", "fx", "credit", "equities"]);

export default async function Placeholder({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  const s = sectionBySlug(section);
  if (!s || !s.slug) notFound();
  return (
    <>
      <div className="topbar">
        <h1>{s.name}</h1>
        <div className="chip later">Phase {s.phase}</div>
      </div>
      <section className="panel placeholder">
        <h2>Built in Phase {s.phase}</h2>
        <p>{s.summary}</p>
        <p className="muted small">
          This section is part of the plan in the programme guide and has no screens yet. Today the
          platform serves <Link href="/">Markets overview</Link>, <Link href="/rates">Rates</Link>,{" "}
          <Link href="/credit">Credit</Link>, <Link href="/fx">FX</Link>,{" "}
          <Link href="/equities">Equities and vol</Link> and <Link href="/ops">Data and ops</Link>.
        </p>
      </section>
    </>
  );
}
