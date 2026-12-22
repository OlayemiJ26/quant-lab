// GBP/USD from the ECB's EUR/USD and EUR/GBP reference rates (EURUSD / EURGBP).

export interface CrossInput {
  value: number | null;
  change: number | null; // percent
  obs_date: string | null;
}

export interface Cross {
  value: number | null;
  change: number | null;
  obs_date: string | null;
}

/** Only computed when both legs are for the same date. Change compounds the two legs. */
export function crossRate(eurusd: CrossInput, eurgbp: CrossInput): Cross {
  if (eurusd.value === null || eurgbp.value === null || eurgbp.value === 0 ||
      eurusd.obs_date !== eurgbp.obs_date) {
    return { value: null, change: null, obs_date: null };
  }
  const change =
    eurusd.change === null || eurgbp.change === null
      ? null
      : ((1 + eurusd.change / 100) / (1 + eurgbp.change / 100) - 1) * 100;
  return { value: eurusd.value / eurgbp.value, change, obs_date: eurusd.obs_date };
}
