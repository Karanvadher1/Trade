import { formatCurrency } from "@/lib/utils";

export function normalizeInstrumentKey(key: string): string {
  return key.replace(/:/g, "|").trim();
}

export interface SymbolLtpParts {
  symbol: string;
  ltp: string;
  combined: string;
}

/** Display label: symbol beside LTP (e.g. "NIFTY 23300 CE … ₹213.35"). */
export function formatSymbolLtp(
  symbol: string | null | undefined,
  ltp: number | null | undefined
): SymbolLtpParts {
  const sym = symbol?.trim() || "—";
  const ltpText =
    ltp != null && Number.isFinite(ltp) && ltp > 0 ? formatCurrency(ltp) : "—";
  return {
    symbol: sym,
    ltp: ltpText,
    combined: `${sym} ${ltpText}`,
  };
}
