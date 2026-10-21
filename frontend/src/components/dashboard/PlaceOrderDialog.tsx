import { useEffect, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/api/client";
import { refreshTradingDataAfterOrder } from "@/live";
import { dismissAvailableTradeKeys } from "@/lib/dismissedTrades";
import { validateSellPrice } from "@/lib/tradeUtils";
import { cn, formatCurrency, formatNumber } from "@/lib/utils";
import type { OrderSide, PlaceOrderConfig } from "./placeOrderTypes";

interface Props {
  config: PlaceOrderConfig | null;
  open: boolean;
  onClose: () => void;
  canPlaceOrders: boolean;
}

function lotsHint(quantity: number, lotSize: number): string {
  if (lotSize <= 0) return "";
  const lots = quantity / lotSize;
  if (Number.isInteger(lots)) {
    return `${lots} lot${lots === 1 ? "" : "s"}`;
  }
  return `≈ ${(quantity / lotSize).toFixed(2)} lots`;
}

export function PlaceOrderDialog({ config, open, onClose, canPlaceOrders }: Props) {
  const queryClient = useQueryClient();
  const [side, setSide] = useState<OrderSide>("buy");
  const [quantity, setQuantity] = useState("");
  const [limitPrice, setLimitPrice] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!config || !open) return;
    setSide(config.defaultSide);
    setQuantity(String(config.defaultQuantity));
    setLimitPrice("");
    setError(null);
  }, [config, open]);

  const priceType = useMemo((): "market" | "limit" => {
    const price = Number(limitPrice);
    if (Number.isFinite(price) && price > 0) return "limit";
    return "market";
  }, [limitPrice]);

  const placeMutation = useMutation({
    mutationFn: async () => {
      if (!config) throw new Error("No order configured");

      const qty = Number(quantity);
      if (!Number.isFinite(qty) || qty <= 0) {
        throw new Error("Enter a valid quantity");
      }
      if (config.maxQuantity != null && qty > config.maxQuantity) {
        throw new Error(`Maximum quantity is ${config.maxQuantity}`);
      }
      if (qty % config.lotSize !== 0) {
        throw new Error(`Quantity must be a multiple of lot size (${config.lotSize})`);
      }

      const limit = priceType === "limit" ? Number(limitPrice) : undefined;
      if (priceType === "limit") {
        const err = validateSellPrice(limit!);
        if (err) throw new Error(err);
      }

      if (side === "sell") {
        if (config.source.kind !== "sell") {
          throw new Error("Sell not available for this instrument");
        }
        return api.placeSellOrder(config.source.executionId, {
          quantity: qty,
          priceType,
          targetPrice: limit,
        });
      }

      if (config.source.kind === "signal") {
        return api.executeOrder(config.source.signalId, {
          quantity: qty,
          priceType,
          limitPrice: limit,
        });
      }

      if (config.source.kind === "breakout") {
        const { direction, niftyLtp, timeframe, setupId, instrumentKey, optionSymbol } = config.source;
        return api.executeBreakoutOrder({
          direction,
          timeframe,
          setup_high: niftyLtp,
          setup_low: niftyLtp,
          breakout_price: niftyLtp,
          setup_id: setupId,
          quantity: qty,
          price_type: priceType,
          limit_price: limit,
          instrument_key: instrumentKey,
          option_symbol: optionSymbol,
        });
      }

      throw new Error("Unsupported order source");
    },
    onSuccess: async () => {
      if (config?.defaultSide === "buy") {
        if (config.source.kind === "signal") {
          dismissAvailableTradeKeys({
            signalId: config.source.signalId,
            setupId: config.source.setup?.id,
            direction: config.direction,
            timeframe: config.source.signal?.timeframe,
            optionSymbol:
              config.symbol || config.source.signal?.option_symbol || undefined,
            breakoutAt:
              config.source.setup?.breakout_at ??
              config.source.signal?.triggered_at ??
              config.source.setup?.confirmed_at ??
              config.source.setup?.detected_at,
            setupHigh: config.source.setup?.setup_high,
            setupLow: config.source.setup?.setup_low,
          });
        } else if (config.source.kind === "breakout") {
          dismissAvailableTradeKeys({
            setupId: config.source.setupId,
            direction: config.direction,
            timeframe: config.source.timeframe,
            optionSymbol: config.source.optionSymbol ?? config.symbol,
          });
        }
      }
      // Don't block the UI on broker sync — placement already ran server-side.
      void api.syncOrders().catch(() => undefined);
      await refreshTradingDataAfterOrder(queryClient);
      onClose();
    },
    onError: async (err: Error) => {
      setError(err.message);
      void api.syncOrders().catch(() => undefined);
      await refreshTradingDataAfterOrder(queryClient);
    },
    retry: false,
  });

  if (!config) return null;

  const accent =
    config.direction === "CE"
      ? "text-green-500 border-green-500/30 bg-green-500/5"
      : config.direction === "PE"
        ? "text-red-400 border-red-400/30 bg-red-400/5"
        : "text-foreground border-border bg-background/50";

  const qtyNum = Number(quantity);
  const hint =
    Number.isFinite(qtyNum) && qtyNum > 0 ? lotsHint(qtyNum, config.lotSize) : "";

  return (
    <Dialog
      open={open}
      onClose={() => {
        if (!placeMutation.isPending) onClose();
      }}
    >
      <DialogTitle>Place order</DialogTitle>

      <div className="space-y-4 text-sm mt-3">
        <div className={cn("rounded-lg border p-3", accent)}>
          <p className="font-mono text-base font-medium truncate" title={config.symbol}>
            {config.symbol}
          </p>
          {config.strike != null && (
            <p className="text-muted-foreground mt-1">
              Strike {formatNumber(config.strike)}
            </p>
          )}
          {config.ltp != null && config.ltp > 0 && (
            <p className="text-xl font-bold tabular-nums mt-2">
              {formatCurrency(config.ltp)}
            </p>
          )}
        </div>

        <div className="flex rounded-md border border-border p-0.5">
          {(["buy", "sell"] as const).map((tab) => {
            const allowed = config.allowedSides.includes(tab);
            return (
              <button
                key={tab}
                type="button"
                disabled={!allowed}
                onClick={() => allowed && setSide(tab)}
                className={cn(
                  "flex-1 rounded px-3 py-2 text-sm font-medium capitalize transition-colors",
                  !allowed && "opacity-40 cursor-not-allowed",
                  side === tab && allowed
                    ? tab === "buy"
                      ? "bg-green-500/15 text-green-500"
                      : "bg-red-400/15 text-red-400"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {tab}
              </button>
            );
          })}
        </div>

        <label className="flex flex-col gap-1 text-muted-foreground">
          Quantity
          <input
            type="number"
            min={config.lotSize}
            step={config.lotSize}
            max={config.maxQuantity}
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-foreground text-sm"
          />
          <span className="text-[11px]">
            Lot size {config.lotSize}
            {hint ? ` · ${hint}` : ""}
            {config.maxQuantity != null ? ` · max ${config.maxQuantity}` : ""}
          </span>
        </label>

        <label className="flex flex-col gap-1 text-muted-foreground">
          Price
          <input
            type="number"
            step="0.05"
            min={0}
            placeholder="Market (leave empty)"
            value={limitPrice}
            onChange={(e) => setLimitPrice(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-foreground text-sm"
          />
          <span className="text-[11px]">
            {priceType === "market"
              ? "Market — fills immediately at best available (leave empty for fastest buy)"
              : side === "buy"
                ? `Limit @ ${formatCurrency(Number(limitPrice))} — if LTP is already ≤ this, we send MARKET for instant fill`
                : `Limit @ ${formatCurrency(Number(limitPrice))}`}
            {side === "sell" &&
              config.suggestedSellPrice != null &&
              !limitPrice && (
                <button
                  type="button"
                  className="ml-2 text-primary hover:underline"
                  onClick={() =>
                    setLimitPrice(config.suggestedSellPrice!.toFixed(2))
                  }
                >
                  Use {formatCurrency(config.suggestedSellPrice)}
                </button>
              )}
          </span>
        </label>

        {!canPlaceOrders && (
          <p className="text-xs text-amber-500">
            Connect Upstox and wait for market open to place orders.
          </p>
        )}
        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>

      <DialogFooter>
        <Button
          variant="outline"
          disabled={placeMutation.isPending}
          onClick={onClose}
        >
          Cancel
        </Button>
        <Button
          disabled={!canPlaceOrders || placeMutation.isPending}
          variant={side === "sell" ? "destructive" : "default"}
          onClick={() => {
            setError(null);
            placeMutation.mutate();
          }}
        >
          {placeMutation.isPending
            ? side === "buy"
              ? "Placing buy & confirming…"
              : "Placing sell & confirming…"
            : `Place ${side} order`}
        </Button>
      </DialogFooter>
    </Dialog>
  );
}
