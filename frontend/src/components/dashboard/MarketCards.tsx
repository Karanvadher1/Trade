import { useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, TrendingDown, TrendingUp } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api } from "@/api/client";
import { formatCurrency, formatNumber } from "@/lib/utils";
import { lookupOptionLtp, useMarketStore } from "@/stores/marketStore";
import { resolveExecutionLtp } from "@/lib/optionLtp";
import type { MarketOverview, TradeExecution } from "@/types";

function normKey(key: string): string {
  return key.replace(/:/g, "|").trim();
}

function isActiveTrade(e: TradeExecution): boolean {
  if (e.status === "open") return true;
  return e.status === "completed" && e.order_type === "buy";
}

function statusTitle(status: string): string {
  if (status === "open") return "Open";
  if (status === "completed") return "Completed";
  if (status === "cancelled") return "Cancelled";
  return status;
}

function orderSummary(e: TradeExecution): string {
  const side = e.order_type === "sell" ? "Sell" : "Buy";
  const price = e.price_type === "market" ? "Market" : "Limit";
  return `${side} · ${price}`;
}

function pickUserOrder(executions: TradeExecution[]): TradeExecution | null {
  if (executions.length === 0) return null;
  const active = executions.find(isActiveTrade);
  return active ?? executions[0];
}

export function MarketCards() {
  const liveNifty = useMarketStore((s) => s.niftyPrice);
  const liveCePremium = useMarketStore((s) => s.cePremium);
  const livePePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  const ltpTickSeq = useMarketStore((s) => s.ltpTickSeq);
  const tickSource = useMarketStore((s) => s.tickSource);
  const setNiftyPrice = useMarketStore((s) => s.setNiftyPrice);
  const setOptionPremiums = useMarketStore((s) => s.setOptionPremiums);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);

  const { data: market, isLoading, isError, refetch, isFetching } = useQuery({
    queryKey: ["market"],
    queryFn: api.getMarketOverview,
    refetchInterval: tickSource === "websocket" ? 60000 : 15000,
    retry: 1,
  });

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
    const ce = liveCe ?? restCe;
    const pe = livePe ?? restPe;
    if (ce != null) {
      ltps[normKey(market.ce_option.instrument_key)] = ce;
    }
    if (pe != null) {
      ltps[normKey(market.pe_option.instrument_key)] = pe;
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

  const { data: executions = [] } = useQuery({
    queryKey: ["executions"],
    queryFn: () => api.getExecutions(true),
    staleTime: 0,
    gcTime: 0,
    refetchInterval: 2000,
  });

  const userOrder = useMemo(() => pickUserOrder(executions), [executions]);

  const userOrderLtp = useMemo(() => {
    if (!userOrder) return null;
    return resolveExecutionLtp(
      userOrder,
      {
        cePremium: liveCePremium,
        pePremium: livePePremium,
        ceInstrumentKey: ceInstrumentKey ?? market?.ce_option.instrument_key ?? null,
        peInstrumentKey: peInstrumentKey ?? market?.pe_option.instrument_key ?? null,
        optionLtps,
      },
      market
    );
  }, [
    userOrder,
    liveCePremium,
    livePePremium,
    ceInstrumentKey,
    peInstrumentKey,
    optionLtps,
    ltpTickSeq,
    market,
  ]);

  const hasLivePrices = liveNifty > 0 || liveCePremium != null || livePePremium != null;

  if (!market && !hasLivePrices && isLoading) {
    return (
      <Card className="animate-pulse">
        <CardContent className="h-36" />
      </Card>
    );
  }

  if (!market && !hasLivePrices && isError) {
    return (
      <Card>
        <CardContent className="py-8 text-center space-y-3">
          <p className="text-sm text-muted-foreground">Market data unavailable right now.</p>
          <Button size="sm" variant="outline" onClick={() => void refetch()} disabled={isFetching}>
            {isFetching ? "Retrying…" : "Retry"}
          </Button>
        </CardContent>
      </Card>
    );
  }

  const fallbackMarket: MarketOverview | null = market ?? null;
  const niftyLtp = liveNifty > 0 ? liveNifty : (fallbackMarket?.nifty.ltp ?? 0);
  const ceKey =
    ceInstrumentKey ?? fallbackMarket?.ce_option.instrument_key ?? "";
  const peKey =
    peInstrumentKey ?? fallbackMarket?.pe_option.instrument_key ?? "";
  const ceLtp =
    lookupOptionLtp(ceKey, optionLtps) ??
    liveCePremium ??
    fallbackMarket?.ce_option.premium ??
    0;
  const peLtp =
    lookupOptionLtp(peKey, optionLtps) ??
    livePePremium ??
    fallbackMarket?.pe_option.premium ??
    0;
  const liveLabel =
    tickSource === "websocket"
      ? "Live"
      : tickSource === "rest"
        ? "REST"
        : tickSource === "cached"
          ? "Cached"
          : null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="text-base">Market</CardTitle>
          {liveLabel && (
            <Badge variant="outline" className="text-[10px]">
              {liveLabel}
            </Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="rounded-lg border border-border p-4">
            <div className="flex items-center justify-between mb-1">
              <span className="text-sm text-muted-foreground">NIFTY 50</span>
              <Activity className="h-4 w-4 text-primary" />
            </div>
            <div className="text-3xl font-bold">
              {niftyLtp > 0 ? formatNumber(niftyLtp) : "—"}
            </div>
            {fallbackMarket && (
              <p className="text-xs text-muted-foreground mt-1">
                H {formatNumber(fallbackMarket.nifty.high)} · L{" "}
                {formatNumber(fallbackMarket.nifty.low)}
              </p>
            )}
          </div>

          <div className="rounded-lg border border-border p-4">
            {userOrder ? (
              <>
                <div className="flex items-center justify-between mb-1 gap-2">
                  <span className="text-sm text-muted-foreground">Your position</span>
                  <Badge variant={userOrder.direction === "CE" ? "success" : "destructive"}>
                    {userOrder.direction}
                  </Badge>
                </div>
                <p className="text-xs font-mono text-muted-foreground truncate mb-1">
                  {userOrder.option_symbol ?? userOrder.instrument_key}
                </p>
                <div
                  className={`text-3xl font-bold ${
                    userOrder.direction === "CE" ? "text-green-500" : "text-red-400"
                  }`}
                >
                  {userOrderLtp != null ? formatCurrency(userOrderLtp) : "—"}
                </div>
                <p className="text-xs font-medium mt-1 text-foreground">
                  {statusTitle(userOrder.status)}
                </p>
                <p className="text-xs text-muted-foreground">{orderSummary(userOrder)}</p>
                <p className="text-xs text-muted-foreground">
                  Entry {formatCurrency(userOrder.entry_price ?? userOrder.price ?? 0)}
                  {userOrder.target_price != null && (
                    <> · Target {formatCurrency(userOrder.target_price)}</>
                  )}
                </p>
              </>
            ) : (
              <>
                <span className="text-sm text-muted-foreground">Your position</span>
                <p className="text-sm text-muted-foreground mt-3">No order placed yet</p>
              </>
            )}
          </div>
        </div>

        <div>
          <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide mb-2">
            In-the-money
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div className="flex items-center justify-between rounded-md border border-border px-3 py-2.5 text-sm">
              <div className="flex items-center gap-2 min-w-0">
                <TrendingUp className="h-4 w-4 text-green-500 shrink-0" />
                <div className="min-w-0">
                  <p className="font-medium text-green-500">CE</p>
                  <p className="text-[10px] font-mono text-muted-foreground truncate">
                    {(fallbackMarket?.ce_option.option_symbol ?? ceKey) || "—"}
                  </p>
                </div>
              </div>
              <span className="font-semibold shrink-0 ml-2">
                {ceLtp > 0 ? formatCurrency(ceLtp) : "—"}
              </span>
            </div>
            <div className="flex items-center justify-between rounded-md border border-border px-3 py-2.5 text-sm">
              <div className="flex items-center gap-2 min-w-0">
                <TrendingDown className="h-4 w-4 text-red-500 shrink-0" />
                <div className="min-w-0">
                  <p className="font-medium text-red-400">PE</p>
                  <p className="text-[10px] font-mono text-muted-foreground truncate">
                    {(fallbackMarket?.pe_option.option_symbol ?? peKey) || "—"}
                  </p>
                </div>
              </div>
              <span className="font-semibold shrink-0 ml-2">
                {peLtp > 0 ? formatCurrency(peLtp) : "—"}
              </span>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
