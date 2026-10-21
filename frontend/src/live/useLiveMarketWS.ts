/**
 * Live prices + chart ticks only (/ws/market).
 * Does NOT refetch orders/positions — see useTradingDataSync + useTradingAlertsWS.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { useWebSocket } from "@/hooks/useWebSocket";
import { normalizeInstrumentKey } from "@/lib/instrumentKey";
import { refetchStrategyData } from "@/live/refetchTrading";
import {
  useMarketStore,
  notifyChartTick,
  lookupOptionLtp,
  type ChartCandleUpdate,
  type ChartRefreshUpdate,
} from "@/stores/marketStore";

function parseOptionLtps(raw: unknown): Record<string, number> | null {
  if (!raw || typeof raw !== "object") return null;
  const out: Record<string, number> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof value === "number" && Number.isFinite(value)) {
      out[normalizeInstrumentKey(key)] = value;
    }
  }
  return Object.keys(out).length > 0 ? out : null;
}

export function useLiveMarketWS() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const applyNiftyTick = useMarketStore((s) => s.applyNiftyTick);
  const setChartCandle = useMarketStore((s) => s.setChartCandle);
  const setChartRefresh = useMarketStore((s) => s.setChartRefresh);
  const notifyTradeSetup = useMarketStore((s) => s.notifyTradeSetup);

  useWebSocket("/ws/market", (data) => {
    const msg = data as { event: string; data: Record<string, unknown> };
    const payload = msg.data;

    if (msg.event === "nifty_tick" && typeof payload.nifty === "number") {
      const source =
        payload.source === "websocket" || payload.source === "rest"
          ? payload.source
          : undefined;

      const optionLtps = parseOptionLtps(payload.option_ltps) ?? {};

      const ceKey =
        typeof payload.ce_instrument_key === "string" &&
        payload.ce_instrument_key.trim()
          ? payload.ce_instrument_key
          : null;
      const peKey =
        typeof payload.pe_instrument_key === "string" &&
        payload.pe_instrument_key.trim()
          ? payload.pe_instrument_key
          : null;
      const ceStrike =
        typeof payload.ce_strike === "number" ? payload.ce_strike : null;
      const peStrike =
        typeof payload.pe_strike === "number" ? payload.pe_strike : null;
      const ceSymbol =
        typeof payload.ce_symbol === "string" ? payload.ce_symbol : null;
      const peSymbol =
        typeof payload.pe_symbol === "string" ? payload.pe_symbol : null;

      let cePremium =
        typeof payload.ce_premium === "number" ? payload.ce_premium : null;
      let pePremium =
        typeof payload.pe_premium === "number" ? payload.pe_premium : null;

      const { optionLtps: storeLtps } = useMarketStore.getState();
      const mergedForLookup = { ...storeLtps, ...optionLtps };
      if (ceKey && (cePremium === null || cePremium <= 0)) {
        cePremium = lookupOptionLtp(ceKey, mergedForLookup);
      }
      if (peKey && (pePremium === null || pePremium <= 0)) {
        pePremium = lookupOptionLtp(peKey, mergedForLookup);
      }

      if (ceKey && cePremium != null && cePremium > 0) {
        optionLtps[normalizeInstrumentKey(ceKey)] = cePremium;
      }
      if (peKey && pePremium != null && pePremium > 0) {
        optionLtps[normalizeInstrumentKey(peKey)] = pePremium;
      }

      applyNiftyTick({
        nifty: payload.nifty,
        optionLtps: Object.keys(optionLtps).length > 0 ? optionLtps : undefined,
        cePremium:
          cePremium != null && cePremium > 0 ? cePremium : undefined,
        pePremium:
          pePremium != null && pePremium > 0 ? pePremium : undefined,
        ceInstrumentKey: ceKey ?? undefined,
        peInstrumentKey: peKey ?? undefined,
        ceStrike: ceStrike ?? undefined,
        peStrike: peStrike ?? undefined,
        ceSymbol: ceSymbol ?? undefined,
        peSymbol: peSymbol ?? undefined,
        source,
      });
    }

    if (
      msg.event === "option_tick" &&
      (payload.direction === "CE" || payload.direction === "PE") &&
      typeof payload.premium === "number"
    ) {
      const direction = payload.direction as "CE" | "PE";
      const instrumentKey =
        typeof payload.instrument_key === "string"
          ? normalizeInstrumentKey(payload.instrument_key)
          : "";
      const premium = payload.premium;
      const source =
        payload.source === "websocket" || payload.source === "rest"
          ? payload.source
          : "websocket";
      const symbol = typeof payload.symbol === "string" ? payload.symbol : null;
      const strike = typeof payload.strike === "number" ? payload.strike : null;

      if (instrumentKey) {
        const { ceInstrumentKey, peInstrumentKey } = useMarketStore.getState();
        const isPrimaryCe =
          direction === "CE" &&
          ceInstrumentKey &&
          instrumentKey === normalizeInstrumentKey(ceInstrumentKey);
        const isPrimaryPe =
          direction === "PE" &&
          peInstrumentKey &&
          instrumentKey === normalizeInstrumentKey(peInstrumentKey);

        applyNiftyTick({
          optionLtps: { [instrumentKey]: premium },
          ...(isPrimaryCe
            ? {
                cePremium: premium,
                ceInstrumentKey: instrumentKey,
                ceStrike: strike,
                ceSymbol: symbol,
              }
            : {}),
          ...(isPrimaryPe
            ? {
                pePremium: premium,
                peInstrumentKey: instrumentKey,
                peStrike: strike,
                peSymbol: symbol,
              }
            : {}),
          source,
        });
      }
    }

    if (msg.event === "chart_candle" && payload.timeframe && payload.candle) {
      setChartCandle(payload as unknown as ChartCandleUpdate);
    }
    if (msg.event === "chart_tick" && payload.timeframe && payload.candle) {
      notifyChartTick(payload as unknown as ChartCandleUpdate);
    }
    if (msg.event === "chart_refresh" && payload.timeframe && payload.historical) {
      setChartRefresh(payload as unknown as ChartRefreshUpdate);
    }

    if (msg.event === "trade_setup" && payload.id) {
      notifyTradeSetup();
      refetchStrategyData(queryClient);
    }
    if (msg.event === "trade_signal" && payload.id) {
      refetchStrategyData(queryClient);
    }

    if (msg.event === "auth_lost") {
      void (async () => {
        try {
          const res = await fetch("/api/v1/auth/status");
          const status = (await res.json()) as {
            authenticated?: boolean;
            expired?: boolean;
          };
          queryClient.setQueryData(["auth-status"], {
            ...status,
            authenticated: Boolean(status.authenticated),
            expired: status.expired ?? !status.authenticated,
          });
          if (!status.authenticated) {
            navigate("/login", { replace: true });
          }
        } catch {
          queryClient.setQueryData(["auth-status"], {
            authenticated: false,
            expired: true,
          });
          navigate("/login", { replace: true });
        }
      })();
    }
  });
}
