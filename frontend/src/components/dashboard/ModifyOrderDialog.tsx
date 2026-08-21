import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/api/client";
import { refreshTradingDataAfterOrder, applyModifyOrderToCache } from "@/lib/refetchTradingData";
import {
  apiExecutionId,
  pendingOrderLabel,
  validateSellPrice,
} from "@/lib/tradeUtils";
import { formatCurrency } from "@/lib/utils";
import type { TradeExecution } from "@/types";

interface Props {
  execution: TradeExecution | null;
  leg: "buy" | "sell";
  open: boolean;
  onClose: () => void;
  targetPoints?: number;
}

function isStopLossOrder(execution: TradeExecution): boolean {
  return (
    execution.exit_role === "sl" ||
    execution.price_type === "sl" ||
    (execution.order_type === "sell" &&
      Boolean(execution.trigger_price) &&
      execution.exit_role !== "target")
  );
}

export function ModifyOrderDialog({
  execution,
  leg,
  open,
  onClose,
  targetPoints = 10,
}: Props) {
  const queryClient = useQueryClient();
  const [limitPrice, setLimitPrice] = useState("");
  const [quantity, setQuantity] = useState("");
  const [error, setError] = useState<string | null>(null);

  const isSl = execution != null && leg === "sell" && isStopLossOrder(execution);
  const isTarget =
    execution != null &&
    leg === "sell" &&
    !isSl &&
    (execution.exit_role === "target" || execution.order_type === "sell");

  useEffect(() => {
    if (!execution || !open) return;
    const entry = execution.entry_price ?? 0;
    let defaultPrice = 0;
    if (leg === "buy") {
      defaultPrice = execution.price ?? entry;
    } else if (isStopLossOrder(execution)) {
      defaultPrice =
        execution.trigger_price ??
        execution.price ??
        (entry > 0 ? Math.max(0.05, entry - targetPoints) : 0);
    } else {
      defaultPrice =
        execution.target_price ??
        execution.price ??
        (entry > 0 ? entry + targetPoints : 0);
    }
    setLimitPrice(defaultPrice > 0 ? defaultPrice.toFixed(2) : "");
    setQuantity(String(execution.quantity));
    setError(null);
  }, [execution, open, leg, targetPoints]);

  const execId = execution ? apiExecutionId(execution) : "";

  const modifyMutation = useMutation({
    mutationFn: async () => {
      if (!execution) throw new Error("No order selected");
      const price = Number(limitPrice);
      const qty = Number(quantity);
      if (!Number.isFinite(price) || price <= 0) {
        throw new Error(
          isSl ? "Enter a valid stop loss price" : "Enter a valid limit price"
        );
      }
      if (leg === "sell") {
        const err = validateSellPrice(price);
        if (err) throw new Error(err);
        const entry = execution.entry_price;
        if (entry != null && entry > 0) {
          if (isSl && price >= entry) {
            throw new Error(
              `Stop loss must be below entry ${formatCurrency(entry)}`
            );
          }
          if (isTarget && price <= entry) {
            throw new Error(
              `Target must be above entry ${formatCurrency(entry)}`
            );
          }
        }
      }
      if (!Number.isFinite(qty) || qty <= 0) {
        throw new Error("Enter a valid quantity");
      }
      return api.modifyOrder(execId, leg, price, qty);
    },
    onSuccess: async (result) => {
      applyModifyOrderToCache(queryClient, result);
      try {
        await api.syncOrders();
      } catch {
        // ignore rate limit
      }
      await refreshTradingDataAfterOrder(queryClient);
      onClose();
    },
    onError: (err: Error) => setError(err.message),
  });

  const cancelMutation = useMutation({
    mutationFn: async () => {
      if (!execution) throw new Error("No order selected");
      return api.cancelOrder(execId, leg);
    },
    onSuccess: async () => {
      try {
        await api.syncOrders();
      } catch {
        // ignore rate limit
      }
      await refreshTradingDataAfterOrder(queryClient);
      onClose();
    },
    onError: (err: Error) => setError(err.message),
  });

  const busy = modifyMutation.isPending || cancelMutation.isPending;

  if (!execution) return null;

  const title =
    leg === "buy"
      ? "Modify buy order"
      : isSl
        ? "Modify stop loss"
        : isTarget
          ? "Modify target"
          : "Modify sell order";

  const priceLabel = isSl
    ? "Stop loss trigger price"
    : isTarget
      ? "Target limit price"
      : "Limit price";

  const saveLabel = isSl
    ? "Update stop loss"
    : isTarget
      ? "Update target"
      : "Update limit";

  return (
    <Dialog open={open} onClose={() => !busy && onClose()}>
      <DialogTitle>{title}</DialogTitle>

      <div className="space-y-4 text-sm mt-3">
        <p className="font-mono text-xs text-muted-foreground truncate">
          {execution.option_symbol ?? execution.instrument_key}
        </p>
        <p className="text-xs text-muted-foreground">
          {pendingOrderLabel(execution)}
          {execution.entry_price != null
            ? ` · Entry ${formatCurrency(execution.entry_price)}`
            : ""}
        </p>
        {execution.order_id && (
          <p className="text-xs text-muted-foreground font-mono">
            Order {execution.order_id}
          </p>
        )}

        <label className="flex flex-col gap-1 text-muted-foreground">
          {priceLabel}
          <input
            type="number"
            step="0.05"
            min={0}
            value={limitPrice}
            onChange={(e) => setLimitPrice(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-foreground text-sm"
          />
          {isSl && (
            <span className="text-[11px]">
              Order triggers when premium falls to this price
            </span>
          )}
        </label>

        <label className="flex flex-col gap-1 text-muted-foreground">
          Quantity
          <input
            type="number"
            min={1}
            step={1}
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-3 text-foreground text-sm"
          />
        </label>

        {error && <p className="text-xs text-destructive">{error}</p>}
      </div>

      <DialogFooter>
        <Button variant="outline" disabled={busy} onClick={onClose}>
          Close
        </Button>
        <Button
          variant="destructive"
          disabled={busy}
          onClick={() => {
            setError(null);
            cancelMutation.mutate();
          }}
        >
          {cancelMutation.isPending ? "Cancelling…" : "Cancel order"}
        </Button>
        <Button
          disabled={busy}
          onClick={() => {
            setError(null);
            modifyMutation.mutate();
          }}
        >
          {modifyMutation.isPending ? "Saving…" : saveLabel}
        </Button>
      </DialogFooter>
    </Dialog>
  );
}
