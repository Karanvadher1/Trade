import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { TrendingUp, TrendingDown } from "lucide-react";
import { Dialog, DialogTitle, DialogFooter, Button } from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { useMarketStore } from "@/stores/marketStore";
import { formatCurrency, formatNumber } from "@/lib/utils";

export function AlertPopup() {
  const activeAlert = useMarketStore((s) => s.activeAlert);
  const setActiveAlert = useMarketStore((s) => s.setActiveAlert);
  const [confirmBuy, setConfirmBuy] = useState(false);
  const [lots, setLots] = useState(1);
  const queryClient = useQueryClient();

  const buyMutation = useMutation({
    mutationFn: () => api.executeOrder(activeAlert!.signal_id, { lots }),
    onSuccess: async () => {
      setActiveAlert(null);
      setConfirmBuy(false);
      await api.syncOrders();
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      queryClient.invalidateQueries({ queryKey: ["signals"] });
    },
  });

  const ignoreMutation = useMutation({
    mutationFn: () => api.ignoreSignal(activeAlert!.signal_id),
    onSuccess: () => {
      setActiveAlert(null);
      queryClient.invalidateQueries({ queryKey: ["signals"] });
    },
  });

  if (!activeAlert) return null;

  const isCE = activeAlert.direction === "CE";
  const strengthVariant =
    activeAlert.signal_strength >= 70 ? "success" : activeAlert.signal_strength >= 50 ? "warning" : "destructive";

  return (
    <Dialog open={!!activeAlert} onClose={() => setActiveAlert(null)}>
      <div className="flex items-center gap-3 mb-4">
        {isCE ? (
          <TrendingUp className="h-8 w-8 text-success" />
        ) : (
          <TrendingDown className="h-8 w-8 text-destructive" />
        )}
        <div>
          <DialogTitle className="flex items-center gap-2">
            {activeAlert.direction} Signal
            <Badge variant={isCE ? "success" : "destructive"}>{activeAlert.timeframe}</Badge>
          </DialogTitle>
          <p className="text-sm text-muted-foreground mt-1">
            {new Date(activeAlert.triggered_at).toLocaleString("en-IN")}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4 text-sm">
        <div>
          <p className="text-muted-foreground">NIFTY Value</p>
          <p className="text-lg font-semibold">{formatNumber(activeAlert.nifty_value)}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Signal Strength</p>
          <Badge variant={strengthVariant} className="mt-1">
            {activeAlert.signal_strength.toFixed(1)} / 100
          </Badge>
        </div>
        <div>
          <p className="text-muted-foreground">Option Symbol</p>
          <p className="font-mono font-medium">{activeAlert.option_symbol}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Option Premium</p>
          <p className="text-lg font-semibold">{formatCurrency(activeAlert.option_premium)}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Entry Price</p>
          <p className="font-semibold">{formatCurrency(activeAlert.entry_price)}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Nearest Support</p>
          <p className="text-success">{formatNumber(activeAlert.nearest_support)}</p>
        </div>
        <div className="col-span-2">
          <p className="text-muted-foreground">Nearest Resistance</p>
          <p className="text-destructive">{formatNumber(activeAlert.nearest_resistance)}</p>
        </div>
      </div>

      {confirmBuy && (
        <div className="mt-4 p-4 rounded-md bg-secondary">
          <p className="text-sm font-medium mb-2">Confirm market buy</p>
          <div className="flex items-center gap-2">
            <label className="text-sm">Lots:</label>
            <input
              type="number"
              min={1}
              max={100}
              value={lots}
              onChange={(e) => setLots(Number(e.target.value))}
              className="w-20 px-2 py-1 rounded border border-border bg-background text-sm"
            />
          </div>
          <p className="text-xs text-muted-foreground mt-2">
            Places a market buy at current price. After fill, set a limit sell target.
          </p>
        </div>
      )}

      <DialogFooter>
        <Button variant="outline" onClick={() => ignoreMutation.mutate()} disabled={ignoreMutation.isPending}>
          Ignore
        </Button>
        <Button variant="secondary" onClick={() => window.open("/chart", "_blank")}>
          View Chart
        </Button>
        {!confirmBuy ? (
          <Button variant="default" onClick={() => setConfirmBuy(true)}>
            Buy Now
          </Button>
        ) : (
          <Button
            variant="default"
            onClick={() => buyMutation.mutate()}
            disabled={buyMutation.isPending}
          >
            {buyMutation.isPending ? "Placing buy…" : "Confirm Buy"}
          </Button>
        )}
      </DialogFooter>
    </Dialog>
  );
}
