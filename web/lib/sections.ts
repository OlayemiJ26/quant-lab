// The left menu, in the programme guide's order, with the phase that builds each section.

export interface Section {
  slug: string;
  name: string;
  phase: number | string;
  summary: string;
}

export const SECTIONS: Section[] = [
  { slug: "", name: "Markets overview", phase: 1,
    summary: "Moves, rates, FX and data-quality alerts in one glance." },
  { slug: "rates", name: "Rates", phase: 2,
    summary: "SOFR, SONIA, Treasury and gilt curves; swap and bond pricing; relative value." },
  { slug: "credit", name: "Credit", phase: 3,
    summary: "Corporate spread curve, hazard curves and CDS pricing." },
  { slug: "fx", name: "FX", phase: 2,
    summary: "Forwards, options, smiles and carry." },
  { slug: "equities", name: "Equities and vol", phase: 3,
    summary: "Factor returns, fundamentals, volatility surfaces and option pricing." },
  { slug: "commodities", name: "Commodities", phase: "3b",
    summary: "Futures curves, roll yield, seasonality and positioning." },
  { slug: "research", name: "Research lab", phase: 4,
    summary: "Signal tests, screens and relative-value ideas sent to the book." },
  { slug: "portfolio", name: "Portfolio", phase: 4,
    summary: "One multi-asset book: rebalancing and P&L explained." },
  { slug: "risk", name: "Risk", phase: 5,
    summary: "Exposure, VaR and expected shortfall, stress scenarios and counterparty risk." },
];

export const OPS: Section = { slug: "ops", name: "Data and ops", phase: 1,
  summary: "Feed health, consumer lag, kdb memory and storage." };

export function sectionBySlug(slug: string): Section | undefined {
  return SECTIONS.find((s) => s.slug === slug);
}
