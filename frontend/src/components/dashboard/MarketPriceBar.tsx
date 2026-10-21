import { useEffect, useRef } from "react";
import { Activity } from "lucide-react";
import { normalizeInstrumentKey } from "@/lib/instrumentKey";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import { useMarketStore } from "@/stores/marketStore";
import { useActionQueue } from "@/hooks/useActionQueue";

interface Props {
  className?: string;
}

export function MarketPriceBar({ className }: Props) {
  const liveNifty = useMarketStore((s) => s.niftyPrice);
  const liveCePremium = useMarketStore((s) => s.cePremium);
  const livePePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const tickSource = useMarketStore((s) => s.tickSource);
  const setNiftyPrice = useMarketStore((s) => s.setNiftyPrice);
  const setOptionPremiums = useMarketStore((s) => s.setOptionPremiums);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);

  const { market: summaryMarket, accountDay, todayStats, actions } = useActionQueue();

  const liveRef = useRef({
    nifty: liveNifty,
    ce: liveCePremium,
    pe: livePePremium,
    ceKey: ceInstrumentKey,
    peKey: peInstrumentKey,
    tickSource,
  });
  liveRef.current = {
    nifty: liveNifty,
    ce: liveCePremium,
    pe: livePePremium,
    ceKey: ceInstrumentKey,
    peKey: peInstrumentKey,
    tickSource,
  };

  // Bootstrap store from REST summary once / when summary identity changes —
  // do not re-run on every live LTP tick.
  useEffect(() => {
    const market = summaryMarket;
    if (!market) return;

    const live = liveRef.current;

    if (live.nifty <= 0 && market.nifty.ltp > 0) {
      setNiftyPrice(market.nifty.ltp, live.tickSource ?? "rest");
    }

    const restCe = market.ce_option.premium > 0 ? market.ce_option.premium : null;
    const restPe = market.pe_option.premium > 0 ? market.pe_option.premium : null;
    const nextCeKey = market.ce_option.instrument_key;
    const nextPeKey = market.pe_option.instrument_key;
    const ceKeyChanged = Boolean(nextCeKey && nextCeKey !== live.ceKey);
    const peKeyChanged = Boolean(nextPeKey && nextPeKey !== live.peKey);

    const wsLive = live.tickSource === "websocket";
    const nextCe = ceKeyChanged
      ? restCe
      : live.ce != null && live.ce > 0
        ? live.ce
        : restCe;
    const nextPe = peKeyChanged
      ? restPe
      : live.pe != null && live.pe > 0
        ? live.pe
        : restPe;

    if (
      ceKeyChanged ||
      peKeyChanged ||
      !wsLive ||
      live.ce == null ||
      live.pe == null
    ) {
      setOptionPremiums(nextCe, nextPe, {
        ceInstrumentKey: nextCeKey,
        peInstrumentKey: nextPeKey,
        ceStrike: market.ce_option.strike_price,
        peStrike: market.pe_option.strike_price,
        ceSymbol: market.ce_option.option_symbol,
        peSymbol: market.pe_option.option_symbol,
        source: live.tickSource ?? "rest",
      });
    }

    const ltps: Record<string, number> = {};
    const ceNorm = normalizeInstrumentKey(market.ce_option.instrument_key);
    const peNorm = normalizeInstrumentKey(market.pe_option.instrument_key);
    const store = useMarketStore.getState().optionLtps;
    if (restCe != null && (store[ceNorm] == null || store[ceNorm] <= 0)) {
      ltps[ceNorm] = restCe;
    }
    if (restPe != null && (store[peNorm] == null || store[peNorm] <= 0)) {
      ltps[peNorm] = restPe;
    }
    if (Object.keys(ltps).length) {
      mergeOptionLtps(ltps);
    }
  }, [summaryMarket, setNiftyPrice, setOptionPremiums, mergeOptionLtps]);

  const niftyLtp = liveNifty > 0 ? liveNifty : (summaryMarket?.nifty.ltp ?? 0);
  const liveLabel =
    tickSource === "websocket"
      ? "Live"
      : tickSource === "rest"
        ? "REST"
        : null;

  const opening =
    accountDay?.opening_equity != null
      ? formatCurrency(accountDay.opening_equity)
      : "—";

  // Live Upstox: broker realised+unrealised. Paper/trades: fill-price closed PnL
  // (+ open unrealized) — never trust stored target-based execution.pnl.
  const openUnrealized = actions.reduce((sum, item) => {
    if (item.type !== "in_position" && item.type !== "broker_position") return sum;
    return sum + (item.unrealizedPnl ?? 0);
  }, 0);
  const useTradePnl =
    accountDay?.source === "trades" ||
    accountDay?.source === "unavailable" ||
    accountDay == null;
  const closedPnl = todayStats.pnl;
  const pnlValue = useTradePnl
    ? closedPnl != null || openUnrealized !== 0
      ? (closedPnl ?? 0) + openUnrealized
      : null
    : accountDay?.today_pnl;
  const pnlText =
    pnlValue != null
      ? `${pnlValue >= 0 ? "+" : ""}${formatCurrency(pnlValue)}`
      : "—";
  const pnlPositive = pnlValue == null ? null : pnlValue >= 0;

  return (
    <div
      className={cn(
        "flex flex-col justify-center gap-3 p-4 md:p-5 bg-muted/10 min-h-[7rem] md:min-h-0 md:h-full",
        className
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          NIFTY 50
        </span>
        <div className="flex items-center gap-1.5">
          {liveLabel && (
            <span
              className={cn(
                "text-[10px] font-medium px-1.5 py-0.5 rounded",
                tickSource === "websocket"
                  ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                  : "bg-muted text-muted-foreground"
              )}
            >
              {liveLabel}
            </span>
          )}
          <Activity className="h-4 w-4 text-primary/70 shrink-0" />
        </div>
      </div>

      <p className="text-3xl md:text-4xl font-bold tabular-nums tracking-tight leading-none">
        {niftyLtp > 0 ? formatNumber(niftyLtp) : "—"}
      </p>

      {summaryMarket && niftyLtp > 0 && (
        <div className="flex flex-col gap-1 text-xs text-muted-foreground tabular-nums">
          <div className="flex justify-between gap-3">
            <span>High</span>
            <span className="font-medium text-foreground/80">
              {formatNumber(summaryMarket.nifty.high)}
            </span>
          </div>
          <div className="flex justify-between gap-3">
            <span>Low</span>
            <span className="font-medium text-foreground/80">
              {formatNumber(summaryMarket.nifty.low)}
            </span>
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 gap-2 pt-2 border-t border-border/50">
        <div className="min-w-0">
          <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
            Opening balance
          </p>
          <p className="text-sm font-semibold tabular-nums truncate mt-0.5">
            {opening}
          </p>
        </div>
        <div className="min-w-0">
          <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
            Today PnL
          </p>
          <p
            className={cn(
              "text-sm font-semibold tabular-nums truncate mt-0.5",
              pnlPositive == null
                ? "text-foreground"
                : pnlPositive
                  ? "text-green-500"
                  : "text-red-400"
            )}
          >
            {pnlText}
          </p>
        </div>
      </div>
    </div>
  );
}
