import { useEffect, useRef } from "react";
import { Activity, TrendingDown, TrendingUp } from "lucide-react";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import {
  lookupOptionLtp,
  setOptionTickListener,
  useMarketStore,
} from "@/stores/marketStore";
import { useActionQueue } from "@/hooks/useActionQueue";
import type { PlaceOrderConfig } from "./placeOrderTypes";

type OrderDirection = "CE" | "PE";

interface Props {
  lotSize: number;
  timeframe: string;
  canPlaceOrders: boolean;
  onPlaceOrder: (config: PlaceOrderConfig) => void;
}

export function MarketPriceBar({
  lotSize,
  timeframe,
  canPlaceOrders,
  onPlaceOrder,
}: Props) {
  const liveNifty = useMarketStore((s) => s.niftyPrice);
  const liveCePremium = useMarketStore((s) => s.cePremium);
  const livePePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const ceSymbol = useMarketStore((s) => s.ceSymbol);
  const peSymbol = useMarketStore((s) => s.peSymbol);
  const ceStrike = useMarketStore((s) => s.ceStrike);
  const peStrike = useMarketStore((s) => s.peStrike);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  const tickSource = useMarketStore((s) => s.tickSource);
  const setNiftyPrice = useMarketStore((s) => s.setNiftyPrice);
  const setOptionPremiums = useMarketStore((s) => s.setOptionPremiums);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);
  useMarketStore((s) => s.ltpTickSeq);

  const cePriceRef = useRef<HTMLParagraphElement>(null);
  const pePriceRef = useRef<HTMLParagraphElement>(null);

  const { market: summaryMarket } = useActionQueue();

  useEffect(() => {
    const market = summaryMarket;
    if (!market) return;
    if (liveNifty <= 0 && market.nifty.ltp > 0) {
      setNiftyPrice(market.nifty.ltp, tickSource ?? "rest");
    }

    const restCe = market.ce_option.premium > 0 ? market.ce_option.premium : null;
    const restPe = market.pe_option.premium > 0 ? market.pe_option.premium : null;
    const nextCeKey = market.ce_option.instrument_key;
    const nextPeKey = market.pe_option.instrument_key;
    const ceKeyChanged = Boolean(nextCeKey && nextCeKey !== ceInstrumentKey);
    const peKeyChanged = Boolean(nextPeKey && nextPeKey !== peInstrumentKey);

    // When ITM instrument rolls, never keep the previous strike's premium.
    const nextCe = ceKeyChanged
      ? restCe
      : liveCePremium != null && liveCePremium > 0
        ? liveCePremium
        : restCe;
    const nextPe = peKeyChanged
      ? restPe
      : livePePremium != null && livePePremium > 0
        ? livePePremium
        : restPe;

    setOptionPremiums(nextCe, nextPe, {
      ceInstrumentKey: nextCeKey,
      peInstrumentKey: nextPeKey,
      ceStrike: market.ce_option.strike_price,
      peStrike: market.pe_option.strike_price,
      ceSymbol: market.ce_option.option_symbol,
      peSymbol: market.pe_option.option_symbol,
      source: tickSource ?? "rest",
    });

    const ltps: Record<string, number> = {};
    if (restCe != null) {
      ltps[market.ce_option.instrument_key.replace(/:/g, "|")] = restCe;
    }
    if (restPe != null) {
      ltps[market.pe_option.instrument_key.replace(/:/g, "|")] = restPe;
    }
    if (Object.keys(ltps).length) {
      mergeOptionLtps(ltps);
    }
  }, [
    summaryMarket,
    liveNifty,
    tickSource,
    liveCePremium,
    livePePremium,
    ceInstrumentKey,
    peInstrumentKey,
    setNiftyPrice,
    setOptionPremiums,
    mergeOptionLtps,
  ]);

  const pickLtp = (...values: (number | null | undefined)[]) => {
    for (const value of values) {
      if (value != null && value > 0) return value;
    }
    return null;
  };

  const niftyLtp = liveNifty > 0 ? liveNifty : (summaryMarket?.nifty.ltp ?? 0);
  const ceKey = ceInstrumentKey ?? summaryMarket?.ce_option.instrument_key ?? "";
  const peKey = peInstrumentKey ?? summaryMarket?.pe_option.instrument_key ?? "";
  const ceLtp = pickLtp(
    lookupOptionLtp(ceKey, optionLtps),
    liveCePremium,
    summaryMarket?.ce_option.premium
  );
  const peLtp = pickLtp(
    lookupOptionLtp(peKey, optionLtps),
    livePePremium,
    summaryMarket?.pe_option.premium
  );
  const ceName = ceSymbol ?? summaryMarket?.ce_option.option_symbol ?? "CE";
  const peName = peSymbol ?? summaryMarket?.pe_option.option_symbol ?? "PE";
  const ceStrikeVal = ceStrike ?? summaryMarket?.ce_option.strike_price;
  const peStrikeVal = peStrike ?? summaryMarket?.pe_option.strike_price;
  const liveLabel =
    tickSource === "websocket"
      ? "Live"
      : tickSource === "rest"
        ? "REST"
        : null;
  const optionLiveLabel = tickSource === "websocket" ? "Live" : null;

  useEffect(() => {
    setOptionTickListener((tick) => {
      if (tick.premium <= 0) return;
      const text = formatCurrency(tick.premium);
      if (tick.direction === "CE" && cePriceRef.current) {
        cePriceRef.current.textContent = text;
      }
      if (tick.direction === "PE" && pePriceRef.current) {
        pePriceRef.current.textContent = text;
      }
    });
    return () => setOptionTickListener(null);
  }, []);

  const openBreakoutOrder = (direction: OrderDirection) => {
    if (niftyLtp <= 0) return;
    const isCe = direction === "CE";
    onPlaceOrder({
      symbol: isCe ? ceName : peName,
      direction,
      strike: isCe ? ceStrikeVal : peStrikeVal,
      ltp: isCe ? ceLtp : peLtp,
      defaultSide: "buy",
      allowedSides: ["buy"],
      defaultQuantity: lotSize,
      lotSize,
      source: {
        kind: "breakout",
        direction,
        niftyLtp,
        timeframe,
        instrumentKey: isCe ? ceKey : peKey,
        optionSymbol: isCe ? ceName : peName,
      },
    });
  };

  const optionTileClass = (variant: "ce" | "pe") =>
    cn(
      "rounded-md p-4 text-left w-full transition-colors min-h-[7.5rem]",
      "hover:bg-muted/40 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary/50",
      canPlaceOrders && niftyLtp > 0 ? "cursor-pointer" : "cursor-default",
      variant === "ce" ? "bg-green-500/5" : "bg-red-400/5"
    );

  return (
    <div className="rounded-lg border border-border/60 bg-card shadow-none p-3">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div className="rounded-md bg-muted/25 p-4 min-h-[7.5rem]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-medium text-muted-foreground">NIFTY 50</span>
            <div className="flex items-center gap-1.5">
              {liveLabel && (
                <span className="text-xs text-muted-foreground">{liveLabel}</span>
              )}
              <Activity className="h-5 w-5 text-primary/80" />
            </div>
          </div>
          <p className="text-3xl font-bold tabular-nums tracking-tight mt-1.5">
            {niftyLtp > 0 ? formatNumber(niftyLtp) : "—"}
          </p>
          {summaryMarket && (
            <p className="text-sm text-muted-foreground mt-1">
              H {formatNumber(summaryMarket.nifty.high)} · L {formatNumber(summaryMarket.nifty.low)}
            </p>
          )}
        </div>

        <button
          type="button"
          className={optionTileClass("ce")}
          onClick={() => openBreakoutOrder("CE")}
        >
          <div className="flex items-center gap-2">
            <TrendingUp className="h-5 w-5 text-green-500 shrink-0" />
            <span className="text-sm font-semibold text-green-500">ITM CE</span>
            <div className="ml-auto flex items-center gap-1.5">
              {optionLiveLabel && ceLtp != null && (
                <span className="text-xs text-muted-foreground">{optionLiveLabel}</span>
              )}
              {ceStrikeVal != null && (
                <span className="text-sm text-muted-foreground tabular-nums">
                  {formatNumber(ceStrikeVal)}
                </span>
              )}
            </div>
          </div>
          <p className="font-mono text-sm truncate mt-1.5 text-muted-foreground" title={ceName}>
            {ceName}
          </p>
          <p
            ref={cePriceRef}
            className="text-3xl font-bold tabular-nums text-green-500 mt-1"
          >
            {ceLtp != null ? formatCurrency(ceLtp) : "—"}
          </p>
        </button>

        <button
          type="button"
          className={optionTileClass("pe")}
          onClick={() => openBreakoutOrder("PE")}
        >
          <div className="flex items-center gap-2">
            <TrendingDown className="h-5 w-5 text-red-400 shrink-0" />
            <span className="text-sm font-semibold text-red-400">ITM PE</span>
            <div className="ml-auto flex items-center gap-1.5">
              {optionLiveLabel && peLtp != null && (
                <span className="text-xs text-muted-foreground">{optionLiveLabel}</span>
              )}
              {peStrikeVal != null && (
                <span className="text-sm text-muted-foreground tabular-nums">
                  {formatNumber(peStrikeVal)}
                </span>
              )}
            </div>
          </div>
          <p className="font-mono text-sm truncate mt-1.5 text-muted-foreground" title={peName}>
            {peName}
          </p>
          <p
            ref={pePriceRef}
            className="text-3xl font-bold tabular-nums text-red-400 mt-1"
          >
            {peLtp != null ? formatCurrency(peLtp) : "—"}
          </p>
        </button>
      </div>
    </div>
  );
}
