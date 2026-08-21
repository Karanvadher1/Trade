import type { ReactNode } from "react";
import { useLiveMarketWS } from "@/live/useLiveMarketWS";
import { useTradingAlertsWS } from "@/live/useTradingAlertsWS";
import { useTradingDataSync } from "@/live/useTradingDataSync";

/**
 * Mount once in app shell — live prices/chart and trading data stay isolated.
 * Feature UI changes should not modify files under live/.
 */
export function LiveProviders({ children }: { children: ReactNode }) {
  useLiveMarketWS();
  useTradingAlertsWS();
  useTradingDataSync();
  return children;
}
