import { formatCurrency } from "@/lib/utils";

export const SEGMENT_NSE_FO = "NSE_FO";

export function normalizeInstrumentKey(key: string): string {
  return key.replace(/:/g, "|").trim();
}

export function instrumentToken(key: string): string {
  return normalizeInstrumentKey(key).split("|").pop() ?? "";
}

export function formatInstrumentKey(segment: string, token: string | number): string {
  return `${segment}|${token}`;
}

/** UI-only keys like NSE_FO|NIFTY26JUN23300CE — never valid for Upstox API. */
export function isSyntheticInstrumentKey(key: string | null | undefined): boolean {
  if (!key) return true;
  const token = instrumentToken(key);
  return token.startsWith("NIFTY") && !/^\d+$/.test(token);
}

export function filterApiInstrumentKeys(keys: string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const key of keys) {
    const norm = normalizeInstrumentKey(key);
    if (!norm || isSyntheticInstrumentKey(norm) || seen.has(norm)) continue;
    seen.add(norm);
    out.push(norm);
  }
  return out;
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

export function optionSymbolForDirection(
  direction: string,
  market?: {
    ce_option?: { option_symbol?: string };
    pe_option?: { option_symbol?: string };
  } | null,
  live?: { ceSymbol?: string | null; peSymbol?: string | null }
): string {
  if (direction === "CE") {
    return live?.ceSymbol ?? market?.ce_option?.option_symbol ?? "CE";
  }
  if (direction === "PE") {
    return live?.peSymbol ?? market?.pe_option?.option_symbol ?? "PE";
  }
  return direction;
}
