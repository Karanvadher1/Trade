/**
 * Live prices + chart ticks only (/ws/market).
 * Does NOT refetch orders/positions — see useTradingDataSync + useTradingAlertsWS.
 */
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { useWebSocket } from "@/hooks/useWebSocket";
import { refetchStrategyData } from "@/live/refetchTrading";
import {
  useMarketStore,
  notifyChartTick,
  notifyOptionTick,
  lookupOptionLtp,
  type ChartCandleUpdate,
  type ChartRefreshUpdate,
  type OptionTickUpdate,
} from "@/stores/marketStore";

function parseOptionLtps(raw: unknown): Record<string, number> | null {
  if (!raw || typeof raw !== "object") return null;
  const out: Record<string, number> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof value === "number" && Number.isFinite(value)) {
      out[key.replace(/:/g, "|").trim()] = value;
    }
  }
  return Object.keys(out).length > 0 ? out : null;
}

export function useLiveMarketWS() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const setNiftyPrice = useMarketStore((s) => s.setNiftyPrice);
  const setOptionPremiums = useMarketStore((s) => s.setOptionPremiums);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);
  const setChartCandle = useMarketStore((s) => s.setChartCandle);
  const setChartRefresh = useMarketStore((s) => s.setChartRefresh);
  const setTradeSetup = useMarketStore((s) => s.setTradeSetup);
  const setTradeSignal = useMarketStore((s) => s.setTradeSignal);

  useWebSocket("/ws/market", (data) => {
    const msg = data as { event: string; data: Record<string, unknown> };
    const payload = msg.data;

    if (msg.event === "nifty_tick" && typeof payload.nifty === "number") {
      const source =
        payload.source === "websocket" || payload.source === "rest"
          ? payload.source
          : undefined;
      setNiftyPrice(payload.nifty, source);

      const optionLtps = parseOptionLtps(payload.option_ltps);
      if (optionLtps) {
        mergeOptionLtps(optionLtps);
      }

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

      if (optionLtps) {
        mergeOptionLtps(optionLtps);
      }

      let cePremium =
        typeof payload.ce_premium === "number" ? payload.ce_premium : null;
      let pePremium =
        typeof payload.pe_premium === "number" ? payload.pe_premium : null;

      const mergedLtps = useMarketStore.getState().optionLtps;
      if (ceKey && (cePremium === null || cePremium <= 0)) {
        cePremium = lookupOptionLtp(ceKey, mergedLtps);
      }
      if (peKey && (pePremium === null || pePremium <= 0)) {
        pePremium = lookupOptionLtp(peKey, mergedLtps);
      }

      if (
        cePremium !== null ||
        pePremium !== null ||
        ceKey !== null ||
        peKey !== null ||
        ceStrike !== null ||
        peStrike !== null ||
        ceSymbol !== null ||
        peSymbol !== null
      ) {
        if (ceKey && cePremium != null && cePremium > 0) {
          mergeOptionLtps({ [ceKey.replace(/:/g, "|").trim()]: cePremium });
        }
        if (peKey && pePremium != null && pePremium > 0) {
          mergeOptionLtps({ [peKey.replace(/:/g, "|").trim()]: pePremium });
        }

        setOptionPremiums(
          cePremium != null && cePremium > 0 ? cePremium : null,
          pePremium != null && pePremium > 0 ? pePremium : null,
          {
            ceInstrumentKey: ceKey,
            peInstrumentKey: peKey,
            ceStrike,
            peStrike,
            ceSymbol,
            peSymbol,
            source:
              payload.source === "websocket" || payload.source === "rest"
                ? payload.source
                : undefined,
          }
        );
      }
    }

    if (
      msg.event === "option_tick" &&
      (payload.direction === "CE" || payload.direction === "PE") &&
      typeof payload.premium === "number"
    ) {
      const direction = payload.direction as "CE" | "PE";
      const instrumentKey =
        typeof payload.instrument_key === "string"
          ? payload.instrument_key.replace(/:/g, "|").trim()
          : "";
      const premium = payload.premium;
      const source =
        payload.source === "websocket" || payload.source === "rest"
          ? payload.source
          : "websocket";
      const symbol = typeof payload.symbol === "string" ? payload.symbol : null;
      const strike = typeof payload.strike === "number" ? payload.strike : null;

      const tick: OptionTickUpdate = {
        direction,
        instrumentKey,
        premium,
        symbol,
        strike,
        source,
      };
      notifyOptionTick(tick);

      if (instrumentKey) {
        mergeOptionLtps({ [instrumentKey]: premium });
      }

      if (direction === "CE") {
        setOptionPremiums(premium, null, {
          ceInstrumentKey: instrumentKey || null,
          ceStrike: strike,
          ceSymbol: symbol,
          source,
        });
      } else {
        setOptionPremiums(null, premium, {
          peInstrumentKey: instrumentKey || null,
          peStrike: strike,
          peSymbol: symbol,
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
      setTradeSetup(payload as unknown as import("@/types").ChartSetupOverlay);
      refetchStrategyData(queryClient);
    }
    if (msg.event === "trade_signal" && payload.id) {
      setTradeSignal(payload as unknown as import("@/types").ChartSignalOverlay);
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

  useEffect(() => {
    // mounts /ws/market
  }, []);
}
