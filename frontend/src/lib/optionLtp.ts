import type { MarketOverview, TradeExecution } from "@/types";
import { lookupOptionLtp } from "@/stores/marketStore";

function normKey(key: string): string {
  return key.replace(/:/g, "|").trim();
}

export interface LiveOptionLtps {
  cePremium: number | null;
  pePremium: number | null;
  ceInstrumentKey?: string | null;
  peInstrumentKey?: string | null;
  optionLtps?: Record<string, number>;
}

export function resolveExecutionLtp(
  execution: Pick<TradeExecution, "direction" | "instrument_key" | "current_ltp">,
  live: LiveOptionLtps,
  market?: MarketOverview | null
): number | null {
  const execKey = normKey(execution.instrument_key);

  if (live.optionLtps) {
    const fromMap = lookupOptionLtp(execKey, live.optionLtps);
    if (fromMap != null) return fromMap;
  }

  const ceKey = live.ceInstrumentKey ?? market?.ce_option.instrument_key;
  const peKey = live.peInstrumentKey ?? market?.pe_option.instrument_key;

  if (ceKey && normKey(ceKey) === execKey && live.cePremium != null) {
    return live.cePremium;
  }
  if (peKey && normKey(peKey) === execKey && live.pePremium != null) {
    return live.pePremium;
  }
  if (execution.direction === "CE" && live.cePremium != null) {
    return live.cePremium;
  }
  if (execution.direction === "PE" && live.pePremium != null) {
    return live.pePremium;
  }
  return execution.current_ltp ?? null;
}
