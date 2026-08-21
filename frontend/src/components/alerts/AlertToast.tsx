import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, TrendingDown, TrendingUp, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { api } from "@/api/client";
import { useMarketStore } from "@/stores/marketStore";
import { formatCurrency } from "@/lib/utils";

export function AlertToast() {
  const activeAlert = useMarketStore((s) => s.activeAlert);
  const setActiveAlert = useMarketStore((s) => s.setActiveAlert);
  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: api.getSettings,
    staleTime: 60_000,
  });
  const autoExecute = settings?.auto_execute_trades !== false;
  const isSystemBuy = activeAlert?.kind === "system_buy";

  useEffect(() => {
    if (!activeAlert) return;

    if ("Notification" in window && Notification.permission === "granted") {
      if (isSystemBuy) {
        new Notification(`System bought ${activeAlert.direction}`, {
          body: `${activeAlert.option_symbol} @ ₹${activeAlert.option_premium}`,
          icon: "/vite.svg",
        });
      } else {
        new Notification(`${activeAlert.direction} Signal — NIFTY`, {
          body: `${activeAlert.option_symbol} @ ₹${activeAlert.option_premium}`,
          icon: "/vite.svg",
        });
      }
    }

    const timer = window.setTimeout(() => {
      setActiveAlert(null);
    }, isSystemBuy ? 16000 : 12000);
    return () => window.clearTimeout(timer);
  }, [activeAlert, setActiveAlert, isSystemBuy]);

  if (!activeAlert) return null;

  const isCE = activeAlert.direction === "CE";

  if (isSystemBuy) {
    const qtyLabel =
      activeAlert.lots != null && activeAlert.lots > 0
        ? `${activeAlert.lots} lot${activeAlert.lots === 1 ? "" : "s"}`
        : activeAlert.quantity != null
          ? `Qty ${activeAlert.quantity}`
          : null;

    return (
      <div className="fixed bottom-4 right-4 z-50 max-w-sm rounded-lg border border-green-500/40 bg-card shadow-lg p-4 space-y-3 animate-in slide-in-from-bottom-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-5 w-5 text-green-500 shrink-0" />
            <div>
              <p className="font-medium text-sm flex items-center gap-2 flex-wrap">
                System bought {activeAlert.direction}
                {activeAlert.timeframe ? (
                  <Badge variant="outline" className="text-[10px]">
                    {activeAlert.timeframe}
                  </Badge>
                ) : null}
                <Badge className="text-[10px] bg-green-600/20 text-green-500 border-green-500/30">
                  Auto
                </Badge>
              </p>
              <p className="text-xs text-muted-foreground font-mono truncate">
                {activeAlert.option_symbol}
              </p>
            </div>
          </div>
          <button
            type="button"
            className="text-muted-foreground hover:text-foreground"
            onClick={() => setActiveAlert(null)}
            aria-label="Dismiss"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="text-xs text-muted-foreground">
          {activeAlert.option_premium > 0
            ? formatCurrency(activeAlert.option_premium)
            : "Market"}
          {qtyLabel ? ` · ${qtyLabel}` : ""}
          {activeAlert.status ? ` · ${activeAlert.status}` : ""}
        </p>

        <p className="text-xs">
          System placed an option buy for this trade. Track it under Pending / Open
          positions.
        </p>

        <div className="flex gap-2">
          <a href="#orders-panel" className={buttonVariants({ size: "sm", variant: "default" })}>
            View orders
          </a>
          <Link to="/chart" className={buttonVariants({ size: "sm", variant: "outline" })}>
            Chart
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed bottom-4 right-4 z-50 max-w-sm rounded-lg border border-primary/40 bg-card shadow-lg p-4 space-y-3 animate-in slide-in-from-bottom-2">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          {isCE ? (
            <TrendingUp className="h-5 w-5 text-green-500" />
          ) : (
            <TrendingDown className="h-5 w-5 text-red-400" />
          )}
          <div>
            <p className="font-medium text-sm flex items-center gap-2">
              {activeAlert.direction} signal
              <Badge variant="outline" className="text-[10px]">
                {activeAlert.timeframe}
              </Badge>
            </p>
            <p className="text-xs text-muted-foreground font-mono truncate">
              {activeAlert.option_symbol}
            </p>
          </div>
        </div>
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground"
          onClick={() => setActiveAlert(null)}
          aria-label="Dismiss"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <p className="text-xs text-muted-foreground">
        {formatCurrency(activeAlert.option_premium)} · strength{" "}
        {activeAlert.signal_strength.toFixed(0)}
      </p>

      <p className="text-xs">
        {autoExecute
          ? "Auto-trade is on — system will place the option buy for this trade."
          : "Added to your action queue — confirm buy when ready."}
      </p>

      <div className="flex gap-2">
        <a href="#action-queue" className={buttonVariants({ size: "sm", variant: "default" })}>
          View queue
        </a>
        <Link to="/chart" className={buttonVariants({ size: "sm", variant: "outline" })}>
          Chart
        </Link>
      </div>
    </div>
  );
}
