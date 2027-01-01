"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { OPS, SECTIONS } from "@/lib/sections";
import { useAsOf } from "./asOf";

export function Nav() {
  const path = usePathname();
  const { query } = useAsOf();
  const item = (slug: string, name: string, phase: number | string) => {
    const href = `/${slug}`;
    const active = path === href;
    return (
      <Link key={slug} href={`${href}${query}`} className={active ? "nav-item active" : "nav-item"}
            aria-current={active ? "page" : undefined}>
        {name}
        {phase !== 1 && <span className="phase"> · Phase {phase}</span>}
      </Link>
    );
  };
  return (
    <nav aria-label="Sections" className="nav">
      <div className="brand">Quant Lab</div>
      {SECTIONS.map((s) => item(s.slug, s.name, s.phase))}
      <div className="nav-rule" />
      {item(OPS.slug, OPS.name, OPS.phase)}
    </nav>
  );
}
