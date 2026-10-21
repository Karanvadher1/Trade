import { useEffect, useMemo, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { api } from "@/api/client";
import { normalizeInstrumentKey } from "@/lib/instrumentKey";
import { cn, formatNumber } from "@/lib/utils";
import {
  lookupOptionLtp,
  useMarketStore,
} from "@/stores/marketStore";
import type { OptionChainGrid, OptionChainLeg, OptionChainRow } from "@/types";
import type { PlaceOrderConfig } from "./placeOrderTypes";

interface Props {
  depth?: number;
  lotSize: number;
  timeframe: string;
  canPlaceOrders: boolean;
  onPlaceOrder: (config: PlaceOrderConfig) => void;
  className?: string;
  embedded?: boolean;
}

function formatLtp(value: number): string {
  return value.toLocaleString("en-IN", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 2,
  });
}

function formatStrike(value: number): string {
  return value.toLocaleString("en-IN", { maximumFractionDigits: 0 });
}

function pickLtp(
  leg: OptionChainLeg | null | undefined,
  optionLtps: Record<string, number>
): number | null {
  if (!leg) return null;
  const live = lookupOptionLtp(leg.instrument_key, optionLtps);
  if (live != null && live > 0) return live;
  return leg.premium > 0 ? leg.premium : null;
}

function isCeItm(strike: number, spot: number): boolean {
  return spot > 0 && strike < spot;
}

function isPeItm(strike: number, spot: number): boolean {
  return spot > 0 && strike > spot;
}

function chainSections(data: OptionChainGrid): {
  belowSpot: OptionChainRow[];
  aboveSpot: OptionChainRow[];
} {
  return {
    belowSpot: [...data.below_spot].sort((a, b) => a.strike - b.strike),
    aboveSpot: [...data.above_spot].sort((a, b) => a.strike - b.strike),
  };
}

/** Hollow = strikes shown but no Upstox instrument keys (boot fallback before contracts load). */
function chainHasLiveKeys(data: OptionChainGrid | undefined): boolean {
  if (!data) return false;
  for (const section of [data.below_spot, data.above_spot]) {
    for (const row of section) {
      for (const leg of [row.ce, row.pe]) {
        if (leg?.instrument_key?.trim()) return true;
      }
    }
  }
  return false;
}

function LtpButton({
  leg,
  ltp,
  align,
  itm,
  canPlaceOrders,
  onClick,
}: {
  leg: OptionChainLeg | null | undefined;
  ltp: number | null;
  align: "left" | "right";
  itm: boolean;
  canPlaceOrders: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={!leg || !canPlaceOrders || ltp == null}
      onClick={onClick}
      className={cn(
        "w-full h-full px-3 py-2 transition-colors tabular-nums text-sm font-medium",
        "focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-primary/40",
        align === "right" ? "text-left" : "text-right",
        itm ? "bg-amber-500/[0.12] dark:bg-amber-400/[0.10]" : "bg-transparent",
        leg && canPlaceOrders && ltp != null
          ? "hover:bg-muted/40 cursor-pointer"
          : "cursor-default",
        ltp != null ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground"
      )}
    >
      {ltp != null ? formatLtp(ltp) : "—"}
    </button>
  );
}

function ChainTableRow({
  row,
  spot,
  optionLtps,
  lotSize,
  timeframe,
  niftyLtp,
  canPlaceOrders,
  onPlaceOrder,
}: {
  row: OptionChainRow;
  spot: number;
  optionLtps: Record<string, number>;
  lotSize: number;
  timeframe: string;
  niftyLtp: number;
  canPlaceOrders: boolean;
  onPlaceOrder: (config: PlaceOrderConfig) => void;
}) {
  const ceLtp = pickLtp(row.ce, optionLtps);
  const peLtp = pickLtp(row.pe, optionLtps);
  const ceItm = isCeItm(row.strike, spot);
  const peItm = isPeItm(row.strike, spot);

  const openOrder = (leg: OptionChainLeg | null, ltp: number | null) => {
    if (!leg || ltp == null || niftyLtp <= 0) return;
    onPlaceOrder({
      symbol: leg.option_symbol,
      direction: leg.option_type,
      strike: leg.strike_price,
      ltp,
      defaultSide: "buy",
      allowedSides: ["buy"],
      defaultQuantity: lotSize,
      lotSize,
      source: {
        kind: "breakout",
        direction: leg.option_type as "CE" | "PE",
        niftyLtp,
        timeframe,
        instrumentKey: leg.instrument_key,
        optionSymbol: leg.option_symbol,
      },
    });
  };

  return (
    <div className="grid grid-cols-[1fr_5.5rem_1fr] border-b border-border/30 min-h-[2.5rem]">
      <LtpButton
        leg={row.ce}
        ltp={ceLtp}
        align="left"
        itm={ceItm}
        canPlaceOrders={canPlaceOrders}
        onClick={() => openOrder(row.ce, ceLtp)}
      />
      <div className="flex flex-col items-center justify-center bg-muted/25 border-x border-border/30 px-1 py-1">
        <span className="text-sm font-semibold tabular-nums leading-none">
          {formatStrike(row.strike)}
        </span>
      </div>
      <LtpButton
        leg={row.pe}
        ltp={peLtp}
        align="right"
        itm={peItm}
        canPlaceOrders={canPlaceOrders}
        onClick={() => openOrder(row.pe, peLtp)}
      />
    </div>
  );
}

function SpotDivider({ spot }: { spot: number }) {
  return (
    <div className="relative grid grid-cols-[1fr_5.5rem_1fr] items-center py-1.5 bg-card z-[1]">
      <div className="border-t border-dashed border-primary/45" />
      <div className="flex items-center justify-center gap-0.5 px-1 border-x border-dashed border-primary/45 bg-card">
        <span className="text-[11px] font-medium text-muted-foreground whitespace-nowrap">
          Spot
        </span>
        <ChevronDown className="h-3 w-3 text-muted-foreground shrink-0" />
        <span className="text-[11px] font-semibold tabular-nums whitespace-nowrap">
          {formatNumber(spot)}
        </span>
      </div>
      <div className="border-t border-dashed border-primary/45" />
    </div>
  );
}

export function OptionChainPanel({
  depth = 4,
  lotSize,
  timeframe,
  canPlaceOrders,
  onPlaceOrder,
  className,
  embedded = false,
}: Props) {
  const liveNifty = useMarketStore((s) => s.niftyPrice);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);
  useMarketStore((s) => s.ltpTickSeq);

  const queryClient = useQueryClient();
  const lastStrikeRollRef = useRef<number | null>(null);

  const lastLiveChainRef = useRef<OptionChainGrid | null>(null);

  const { data: rawData, isLoading, isError, isFetching } = useQuery({
    queryKey: ["option-chain", depth],
    queryFn: () => api.getOptionChain(depth),
    staleTime: 45_000,
    // Hollow fallback (no keys) right after server start — poll fast until live.
    refetchInterval: (query) =>
      chainHasLiveKeys(query.state.data) ? 45_000 : 3_000,
    refetchOnWindowFocus: true,
    retry: 3,
    retryDelay: (attempt) => Math.min(2000 * 2 ** attempt, 15_000),
    placeholderData: (previous) => previous,
  });

  useEffect(() => {
    if (chainHasLiveKeys(rawData)) {
      lastLiveChainRef.current = rawData!;
    }
  }, [rawData]);

  // Never replace a live chain with a hollow boot fallback.
  const data =
    chainHasLiveKeys(rawData) || !lastLiveChainRef.current
      ? rawData
      : lastLiveChainRef.current;

  const liveChain = chainHasLiveKeys(data);

  useEffect(() => {
    if (!data) return;
    const ltps: Record<string, number> = {};
    for (const section of [data.below_spot, data.above_spot]) {
      for (const row of section) {
        for (const leg of [row.ce, row.pe]) {
          if (leg?.instrument_key && leg.premium > 0) {
            ltps[normalizeInstrumentKey(leg.instrument_key)] = leg.premium;
          }
        }
      }
    }
    if (Object.keys(ltps).length) mergeOptionLtps(ltps);
  }, [data, mergeOptionLtps]);

  const niftyLtp = liveNifty > 0 ? liveNifty : (data?.nifty_ltp ?? 0);

  // Re-resolve strikes when spot crosses ~half a strike interval (WS handles LTP ticks).
  useEffect(() => {
    if (niftyLtp <= 0) return;
    const anchor = lastStrikeRollRef.current;
    if (anchor == null) {
      lastStrikeRollRef.current = niftyLtp;
      return;
    }
    if (Math.abs(niftyLtp - anchor) >= 25) {
      lastStrikeRollRef.current = niftyLtp;
      void queryClient.invalidateQueries({ queryKey: ["option-chain", depth] });
    }
  }, [niftyLtp, depth, queryClient]);

  const { belowSpot, aboveSpot } = useMemo(
    () => (data ? chainSections(data) : { belowSpot: [], aboveSpot: [] }),
    [data]
  );

  return (
    <div
      className={cn(
        embedded
          ? "flex flex-col min-h-0 min-w-0 h-full"
          : "rounded-lg border border-border/60 bg-card shadow-none overflow-hidden",
        className
      )}
    >
      <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-border/40 bg-muted/10">
        <p className="text-sm font-medium">Option chain</p>
        <div className="flex items-center gap-2">
          {data && !liveChain && (
            <span className="text-[10px] text-amber-600 dark:text-amber-400">
              Waiting for live contracts…
            </span>
          )}
          {data?.expiry && (
            <span className="text-[10px] text-muted-foreground tabular-nums">
              Exp {data.expiry}
            </span>
          )}
        </div>
      </div>

      {isLoading && !data ? (
        <p className="text-xs text-muted-foreground py-8 text-center">Loading chain…</p>
      ) : isError && !data ? (
        <p className="text-xs text-muted-foreground py-8 text-center">
          Option chain unavailable{isFetching ? " — retrying…" : ""}
        </p>
      ) : !data ? (
        <p className="text-xs text-muted-foreground py-8 text-center">
          Option chain unavailable
        </p>
      ) : (
        <div className="overflow-x-auto overflow-y-auto flex-1 min-h-0">
          <div className="min-w-[280px]">
            <div className="grid grid-cols-[1fr_5.5rem_1fr] border-b border-border/50 bg-muted/15 text-[10px] uppercase tracking-wide text-muted-foreground">
              <span className="px-3 py-1.5 text-right">Call LTP</span>
              <span className="py-1.5 text-center border-x border-border/30">Strike</span>
              <span className="px-3 py-1.5 text-left">Put LTP</span>
            </div>

            {belowSpot.map((row) => (
              <ChainTableRow
                key={`below-${row.strike}`}
                row={row}
                spot={niftyLtp}
                optionLtps={optionLtps}
                lotSize={lotSize}
                timeframe={timeframe}
                niftyLtp={niftyLtp}
                canPlaceOrders={canPlaceOrders}
                onPlaceOrder={onPlaceOrder}
              />
            ))}

            {niftyLtp > 0 && <SpotDivider spot={niftyLtp} />}

            {aboveSpot.map((row) => (
              <ChainTableRow
                key={`above-${row.strike}`}
                row={row}
                spot={niftyLtp}
                optionLtps={optionLtps}
                lotSize={lotSize}
                timeframe={timeframe}
                niftyLtp={niftyLtp}
                canPlaceOrders={canPlaceOrders}
                onPlaceOrder={onPlaceOrder}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
