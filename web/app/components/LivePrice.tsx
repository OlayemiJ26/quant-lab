"use client";

import { useEffect, useRef, useState } from "react";

import { price } from "@/lib/format";

/** A price that flashes blue when it ticks up and orange when it ticks down. */
export function LivePrice({ value, stale }: { value: number | null; stale: boolean }) {
  const prev = useRef<number | null>(null);
  const [flash, setFlash] = useState<{ dir: "up" | "down"; n: number } | null>(null);

  useEffect(() => {
    if (value !== null && prev.current !== null && value !== prev.current) {
      setFlash((f) => ({ dir: value > (prev.current as number) ? "up" : "down", n: (f?.n ?? 0) + 1 }));
    }
    prev.current = value;
  }, [value]);

  return (
    <span
      key={flash?.n ?? 0}
      className={`live ${flash ? `flash-${flash.dir}` : ""} ${stale ? "stale" : ""}`}
      title={stale ? "No quote for over 10 seconds" : "Mid of the best bid and offer"}
    >
      {price(value)}
    </span>
  );
}
