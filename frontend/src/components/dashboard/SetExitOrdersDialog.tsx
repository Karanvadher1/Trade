import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/api/client";
import { refreshTradingDataAfterOrder } from "@/lib/refetchTradingData";
import { validateSellPrice } from "@/lib/tradeUtils";
import { cn, formatCurrency } from "@/lib/utils";
import type { ExitOrdersConfig } from "./exitOrderTypes";

interface Props {
  config: ExitOrdersConfig | null;
  open: boolean;
  onClose: () => void;
  canPlaceOrders: boolean;
}

function roundTick(price: number): number {
  return Math.round(Math.max(0.05, price) * 20) / 20;
}

export function SetExitOrdersDialog({ config, open, onClose, canPlaceOrders }: Props) {
  const queryClient = useQueryClient();
  const [targetPrice, setTargetPrice] = useState("");
  const [stopLossPrice, setStopLossPrice] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!config || !open) return;
    setTargetPrice(
      config.defaultTargetPrice != null && config.defaultTargetPrice > 0
        ? config.defaultTargetPrice.toFixed(2)
        : ""
    );
    setStopLossPrice(
      config.defaultStopLossPrice != null && config.defaultStopLossPrice > 0
        ? config.defaultStopLossPrice.toFixed(2)
        : ""
    );
    setError(null);
  }, [config, open]);

  const placeMutation = useMutation({
    mutationFn: async () => {
      if (!config) throw new Error("No position selected");

      const target = Number(targetPrice);
      const sl = Number(stopLossPrice);
      const targetErr = validateSellPrice(target);
      if (targetErr) throw new Error(`Target: ${targetErr}`);
      const slErr = validateSellPrice(sl);
      if (slErr) throw new Error(`Stop loss: ${slErr}`);
      if (target <= config.entryPrice) {
        throw new Error(
          `Target must be above entry ${formatCurrency(config.entryPrice)}`
        );
      }
      if (sl >= config.entryPrice) {
        throw new Error(
          `Stop loss must be below entry ${formatCurrency(config.entryPrice)}`
        );
      }

      return api.placeExitOrders(config.executionId, {
        targetPrice: roundTick(target),
        stopLossPrice: roundTick(sl),
      });
    },
    onSuccess: async () => {
      try {
        await api.syncOrders();
      } catch {
        // best effort
      }
      await refreshTradingDataAfterOrder(queryClient);
      onClose();
    },
    onError: async (err: Error) => {
      setError(err.message);
      try {
        await api.syncOrders();
      } catch {
        // ignore
      }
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

  return (
    <Dialog
      open={open}
      onClose={() => {
        if (!placeMutation.isPending) onClose();
      }}
    >
      <DialogTitle>Set target &amp; stop loss</DialogTitle>

      <div className="space-y-4 text-sm mt-3">
        <div className={cn("rounded-lg border p-3", accent)}>
          <p className="font-mono text-base font-medium truncate" title={config.symbol}>
            {config.symbol}
          </p>
          <p className="text-muted-foreground mt-1">
            Entry {formatCurrency(config.entryPrice)} · Qty {config.quantity}
          </p>
          {config.ltp != null && config.ltp > 0 && (
            <p className="text-xl font-bold tabular-nums mt-2">
              LTP {formatCurrency(config.ltp)}
            </p>
          )}
        </div>

        <label className="flex flex-col gap-1 text-muted-foreground">
          Target price (limit sell)
          <input
            type="number"
            step="0.05"
            min={0}
            value={targetPrice}
            onChange={(e) => setTargetPrice(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-foreground text-sm"
          />
          <span className="text-[11px]">Sell when price reaches this level</span>
        </label>

        <label className="flex flex-col gap-1 text-muted-foreground">
          Stop loss price
          <input
            type="number"
            step="0.05"
            min={0}
            value={stopLossPrice}
            onChange={(e) => setStopLossPrice(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-foreground text-sm"
          />
          <span className="text-[11px]">SL order triggers when price falls to this level</span>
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
          onClick={() => {
            setError(null);
            placeMutation.mutate();
          }}
        >
          {placeMutation.isPending ? "Placing orders…" : "Place target & SL"}
        </Button>
      </DialogFooter>
    </Dialog>
  );
}
