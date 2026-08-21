import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { XCircle } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/api/client";
import { formatCurrency } from "@/lib/utils";
import { SymbolLtp } from "@/components/ui/SymbolLtp";
import type { PositionItem } from "@/types";
import { useState } from "react";

function unrealizedPnl(position: PositionItem): number | null {
  if (position.pnl != null) return position.pnl;
  if (
    position.average_price != null &&
    position.current_ltp != null &&
    position.quantity > 0
  ) {
    return (position.current_ltp - position.average_price) * position.quantity;
  }
  return null;
}

export function PositionsPanel() {
  const queryClient = useQueryClient();
  const [closing, setClosing] = useState<PositionItem | null>(null);
  const [closeError, setCloseError] = useState<string | null>(null);

  const { data: positions = [], isLoading } = useQuery({
    queryKey: ["positions"],
    queryFn: api.getPositions,
    staleTime: 0,
    gcTime: 0,
    refetchInterval: 2000,
    retry: 1,
  });

  const closeMutation = useMutation({
    mutationFn: (executionId: string) => api.closePosition(executionId),
    onSuccess: async () => {
      setClosing(null);
      setCloseError(null);
      await queryClient.invalidateQueries({ queryKey: ["positions"] });
      await queryClient.invalidateQueries({ queryKey: ["executions"] });
    },
    onError: (err: Error) => {
      setCloseError(err.message || "Failed to close position");
    },
  });

  if (isLoading) {
    return (
      <Card className="animate-pulse">
        <CardContent className="h-24" />
      </Card>
    );
  }

  if (positions.length === 0) {
    return (
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Open Positions</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">No open positions at broker.</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <>
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">
            Open Positions
            <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
              {positions.length}
            </Badge>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {positions.map((position) => {
            const pnl = unrealizedPnl(position);
            return (
              <div
                key={position.instrument_key}
                className="rounded-lg border border-border p-3 space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      {position.direction && (
                        <Badge
                          variant={position.direction === "CE" ? "success" : "destructive"}
                          className="text-[10px]"
                        >
                          {position.direction}
                        </Badge>
                      )}
                      <span className="text-sm font-medium truncate">
                        {position.option_symbol ?? position.trading_symbol}
                      </span>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">
                      Qty {position.quantity}
                      {position.average_price != null && (
                        <> · Avg {formatCurrency(position.average_price)}</>
                      )}
                      {(position.option_symbol ?? position.trading_symbol) &&
                        position.current_ltp != null && (
                          <>
                            {" · "}
                            <SymbolLtp
                              symbol={
                                position.option_symbol ?? position.trading_symbol
                              }
                              ltp={position.current_ltp}
                              className="inline text-xs"
                            />
                          </>
                        )}
                    </p>
                  </div>
                  {pnl != null && (
                    <span
                      className={`text-sm font-semibold shrink-0 ${
                        pnl >= 0 ? "text-green-500" : "text-red-400"
                      }`}
                    >
                      {pnl >= 0 ? "+" : ""}
                      {formatCurrency(pnl)}
                    </span>
                  )}
                </div>
                {position.execution_id && (
                  <Button
                    size="sm"
                    variant="destructive"
                    className="w-full sm:w-auto"
                    disabled={closeMutation.isPending}
                    onClick={() => setClosing(position)}
                  >
                    <XCircle className="h-3.5 w-3.5 mr-1.5" />
                    Close position
                  </Button>
                )}
              </div>
            );
          })}
        </CardContent>
      </Card>

      {closing && (
        <Dialog open={!!closing} onClose={() => setClosing(null)}>
          <DialogTitle>Close position at market?</DialogTitle>
          <div className="space-y-2 text-sm mt-2">
            <p>
              <span className="text-muted-foreground">Symbol:</span>{" "}
              {closing.option_symbol ?? closing.trading_symbol}
            </p>
            <p>
              <span className="text-muted-foreground">Quantity:</span> {closing.quantity} units
            </p>
            <p className="text-xs text-muted-foreground">
              A market sell order will be placed to exit this position.
            </p>
            {closeError && (
              <p className="text-xs text-destructive">{closeError}</p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => { setClosing(null); setCloseError(null); }}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={closeMutation.isPending || !closing.execution_id}
              onClick={() => {
                if (closing.execution_id) {
                  setCloseError(null);
                  closeMutation.mutate(closing.execution_id);
                }
              }}
            >
              {closeMutation.isPending ? "Closing…" : "Close at market"}
            </Button>
          </DialogFooter>
        </Dialog>
      )}
    </>
  );
}
