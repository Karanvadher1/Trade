import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { refetchTradingData } from "@/live/refetchTrading";
import {
  TRADING_POLL_ACTIVE_MS,
  TRADING_POLL_MS,
} from "@/lib/tradingPoll";

/**
 * Orders / positions / executions polling — isolated from live price WS.
 * One broker sync per tick; dashboard-summary carries executions + positions.
 */
export function useTradingDataSync() {
  const queryClient = useQueryClient();

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    const schedule = (delayMs: number) => {
      if (cancelled) return;
      timer = window.setTimeout(() => void run(), delayMs);
    };

    const run = async () => {
      let nextDelay = TRADING_POLL_MS;
      try {
        const result = await api.syncOrders();
        if (result.rate_limited && (result.retry_after_seconds ?? 0) > 0) {
          nextDelay = Math.max(
            TRADING_POLL_MS,
            (result.retry_after_seconds ?? 15) * 1000
          );
        } else if (result.synced > 0) {
          nextDelay = TRADING_POLL_ACTIVE_MS;
        }
      } catch {
        nextDelay = TRADING_POLL_MS;
      }
      if (!cancelled) {
        refetchTradingData(queryClient);
        schedule(nextDelay);
      }
    };

    void run();
    return () => {
      cancelled = true;
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [queryClient]);
}
