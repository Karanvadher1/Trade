import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useAppSettings } from "@/hooks/useAppSettings";
import { formatNumber } from "@/lib/utils";
import { lookupOptionLtp, useMarketStore } from "@/stores/marketStore";
import { SymbolLtp } from "@/components/ui/SymbolLtp";

interface Props {
  lots: number;
  onLotsChange: (lots: number) => void;
}

export function MarketStrip({ lots, onLotsChange }: Props) {
  const liveNifty = useMarketStore((s) => s.niftyPrice);
  const liveCePremium = useMarketStore((s) => s.cePremium);
  const livePePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const ceSymbol = useMarketStore((s) => s.ceSymbol);
  const peSymbol = useMarketStore((s) => s.peSymbol);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  const tickSource = useMarketStore((s) => s.tickSource);
  const setNiftyPrice = useMarketStore((s) => s.setNiftyPrice);
  const setOptionPremiums = useMarketStore((s) => s.setOptionPremiums);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);
  useMarketStore((s) => s.ltpTickSeq);

  const { data: market } = useQuery({
    queryKey: ["market"],
    queryFn: api.getMarketOverview,
    refetchInterval: tickSource === "websocket" ? 120000 : 30000,
    retry: 1,
  });

  const { data: settings } = useAppSettings();

  const lotSize =
    settings?.nifty_lot_size ??
    market?.ce_option.lot_size ??
    market?.pe_option.lot_size ??
    65;

  useEffect(() => {
    if (!market) return;
    if (liveNifty <= 0) {
      setNiftyPrice(market.nifty.ltp, tickSource ?? "rest");
    }

    const restCe = market.ce_option.premium > 0 ? market.ce_option.premium : null;
    const restPe = market.pe_option.premium > 0 ? market.pe_option.premium : null;
    const liveCe =
      liveCePremium != null && liveCePremium > 0 ? liveCePremium : null;
    const livePe =
      livePePremium != null && livePePremium > 0 ? livePePremium : null;

    setOptionPremiums(liveCe ?? restCe, livePe ?? restPe, {
      ceInstrumentKey: market.ce_option.instrument_key,
      peInstrumentKey: market.pe_option.instrument_key,
      ceStrike: market.ce_option.strike_price,
      peStrike: market.pe_option.strike_price,
      ceSymbol: market.ce_option.option_symbol,
      peSymbol: market.pe_option.option_symbol,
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
    market,
    liveNifty,
    tickSource,
    liveCePremium,
    livePePremium,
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

  const niftyLtp = liveNifty > 0 ? liveNifty : (market?.nifty.ltp ?? 0);
  const ceKey = ceInstrumentKey ?? market?.ce_option.instrument_key ?? "";
  const peKey = peInstrumentKey ?? market?.pe_option.instrument_key ?? "";
  const ceLtp = pickLtp(
    lookupOptionLtp(ceKey, optionLtps),
    liveCePremium,
    market?.ce_option.premium
  );
  const peLtp = pickLtp(
    lookupOptionLtp(peKey, optionLtps),
    livePePremium,
    market?.pe_option.premium
  );

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-card px-4 py-2.5 text-sm">
      <div className="flex items-center gap-2 min-w-0">
        <span className="text-muted-foreground text-xs uppercase tracking-wide">
          NIFTY
        </span>
        <span className="font-semibold tabular-nums">
          {niftyLtp > 0 ? formatNumber(niftyLtp) : "—"}
        </span>
      </div>

      <div className="h-4 w-px bg-border hidden sm:block" />

      <div className="flex items-center gap-3 min-w-0">
        <span className="text-green-500 font-medium min-w-0">
          <SymbolLtp
            symbol={ceSymbol ?? market?.ce_option.option_symbol ?? "CE"}
            ltp={ceLtp}
            symbolClassName="text-green-500"
            ltpClassName="text-green-500"
          />
        </span>
        <span className="text-red-400 font-medium min-w-0">
          <SymbolLtp
            symbol={peSymbol ?? market?.pe_option.option_symbol ?? "PE"}
            ltp={peLtp}
            symbolClassName="text-red-400"
            ltpClassName="text-red-400"
          />
        </span>
      </div>

      <div className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
        <label className="flex items-center gap-1.5">
          Lots
          <input
            type="number"
            min={1}
            max={100}
            value={lots}
            onChange={(e) => onLotsChange(Math.max(1, Number(e.target.value) || 1))}
            className="w-14 h-7 rounded-md border border-border bg-background px-2 text-foreground text-sm"
          />
        </label>
        <span>= {lots * lotSize} units</span>
      </div>
    </div>
  );
}
