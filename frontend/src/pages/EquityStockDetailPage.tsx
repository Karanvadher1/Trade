import { memo, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, Star } from "lucide-react";
import { api } from "@/api/client";
import { EquityConsolidationChart } from "@/components/consolidation/EquityConsolidationChart";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import type { ConsolidationTradeInfo } from "@/types";

function formatInr(n: number | null | undefined): string {
  if (n == null || Number.isNaN(n)) return "—";
  return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function formatNum(n: number | null | undefined, digits = 2): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toLocaleString("en-IN", {
    maximumFractionDigits: digits,
    minimumFractionDigits: 0,
  });
}

function TradeInformationGrid({
  data,
  isLoading,
  error,
}: {
  data: ConsolidationTradeInfo | undefined;
  isLoading: boolean;
  error: Error | null;
}) {
  const rows: { label: string; value: string }[] = [
    { label: "Traded Volume (Lakhs)", value: formatNum(data?.traded_volume_lakhs) },
    { label: "Traded Value (₹ Cr.)", value: formatNum(data?.traded_value_cr) },
    { label: "Total Market Cap (₹ Cr.)", value: formatNum(data?.total_market_cap_cr) },
    {
      label: "Free Float Market Cap (₹ Cr.)",
      value: formatNum(data?.free_float_market_cap_cr),
    },
    { label: "Impact Cost", value: formatNum(data?.impact_cost, 4) },
    { label: "Face Value", value: formatNum(data?.face_value) },
    {
      label: "Applicable Margin Rate",
      value:
        data?.applicable_margin_rate != null
          ? `${formatNum(data.applicable_margin_rate)}%`
          : "—",
    },
    {
      label: "% of Deliverable / Traded Quantity",
      value:
        data?.delivery_to_traded_qty_pct != null
          ? `${formatNum(data.delivery_to_traded_qty_pct)}%`
          : "—",
    },
  ];

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold tracking-wide uppercase text-muted-foreground">
          Trade Information
        </h2>
        {data?.stale && (
          <span className="text-[10px] text-amber-700">Cached / stale</span>
        )}
        {data?.fetched_at && !data.stale && (
          <span className="text-[10px] text-muted-foreground">
            Updated {new Date(data.fetched_at).toLocaleTimeString("en-IN")}
          </span>
        )}
      </div>
      {isLoading && !data && (
        <p className="text-xs text-muted-foreground">Loading NSE trade info…</p>
      )}
      {error && !data && (
        <p className="text-xs text-destructive">{error.message}</p>
      )}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {rows.map((row) => (
          <div
            key={row.label}
            className="rounded-md border border-border/70 bg-card/40 px-3 py-2"
          >
            <div className="text-[11px] text-muted-foreground leading-tight">{row.label}</div>
            <div className="mt-1 text-sm tabular-nums font-medium">{row.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

const TIMEFRAMES = ["5m", "15m", "30m", "1h", "4h", "1d"];

export const EquityStockDetailPage = memo(function EquityStockDetailPage() {
  const { equityId = "" } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const initialTf = params.get("timeframe") || "15m";
  const pattern = params.get("pattern") || "consolidation";
  const [timeframe, setTimeframe] = useState(initialTf);
  const [pickOpen, setPickOpen] = useState(false);

  const detailQuery = useQuery({
    queryKey: ["pattern-result", equityId, pattern, timeframe],
    queryFn: () =>
      api.getConsolidationStock(equityId, timeframe).then(async (d) => ({
        ...d,
        pattern_key: pattern,
        pattern_name: "Consolidation",
      })),
    enabled: !!equityId,
  });

  const chartQuery = useQuery({
    queryKey: ["consolidation-chart", equityId, timeframe],
    queryFn: () => api.getConsolidationChart(equityId, timeframe),
    enabled: !!equityId,
    refetchInterval: 30_000,
  });

  const quoteQuery = useQuery({
    queryKey: ["consolidation-quote", equityId],
    queryFn: () => api.getConsolidationQuote(equityId),
    enabled: !!equityId,
    refetchInterval: 10_000,
  });

  const tradeInfoQuery = useQuery({
    queryKey: ["consolidation-trade-info", equityId],
    queryFn: () => api.getConsolidationTradeInfo(equityId),
    enabled: !!equityId,
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
  });

  const wishlistsQuery = useQuery({
    queryKey: ["wishlists"],
    queryFn: api.getWishlists,
  });

  const membershipQuery = useQuery({
    queryKey: ["wishlist-stocks", "all"],
    queryFn: () => api.getWishlistStocks("all"),
  });

  const inLists = useMemo(() => {
    const stocks = membershipQuery.data?.data ?? [];
    return stocks.filter((s) => s.equity_id === equityId);
  }, [membershipQuery.data, equityId]);

  const inWishlist = inLists.length > 0;
  const detail = detailQuery.data;
  const ltp = quoteQuery.data?.ltp ?? detail?.current_price ?? null;
  const prevClose = quoteQuery.data?.close;
  const changePct =
    ltp != null && prevClose != null && prevClose !== 0
      ? ((ltp - prevClose) / prevClose) * 100
      : null;

  const addMutation = useMutation({
    mutationFn: (wid: string) => api.addWishlistStock(wid, equityId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["wishlists"] });
      queryClient.invalidateQueries({ queryKey: ["wishlist-stocks"] });
      setPickOpen(false);
    },
  });

  const removeMutation = useMutation({
    mutationFn: () => {
      const wid = inLists[0]?.wishlist_id;
      if (!wid) return Promise.resolve({ status: "ok" });
      return api.removeWishlistStock(wid, equityId);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["wishlists"] });
      queryClient.invalidateQueries({ queryKey: ["wishlist-stocks"] });
    },
  });

  const wishlists = wishlistsQuery.data?.data ?? [];

  return (
    <div className="p-4 space-y-4 max-w-6xl mx-auto">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" size="sm" onClick={() => navigate("/chart-patterns")}>
          <ArrowLeft className="h-4 w-4 mr-1" />
          Chart Patterns
        </Button>
        <Link
          to="/wishlists"
          className="text-sm text-muted-foreground hover:text-foreground"
        >
          Wishlists
        </Link>
      </div>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            {detail?.symbol ?? chartQuery.data?.symbol ?? "…"}
          </h1>
          <p className="text-sm text-muted-foreground">
            {detail?.company_name ?? chartQuery.data?.company_name}
          </p>
          <div className="mt-2 flex items-baseline gap-3">
            <span className="text-xl tabular-nums font-medium">{formatInr(ltp)}</span>
            {changePct != null && (
              <span
                className={cn(
                  "text-sm tabular-nums",
                  changePct >= 0 ? "text-emerald-600" : "text-red-600"
                )}
              >
                {changePct >= 0 ? "+" : ""}
                {changePct.toFixed(2)}%
              </span>
            )}
            {detail?.freshness && (
              <Badge className="text-[10px]">{detail.freshness}</Badge>
            )}
          </div>
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              if (inWishlist) removeMutation.mutate();
              else if (wishlists.length === 1)
                addMutation.mutate(wishlists[0].id);
              else if (wishlists.length === 0) {
                api.createWishlist("My Watchlist").then((w) => {
                  queryClient.invalidateQueries({ queryKey: ["wishlists"] });
                  addMutation.mutate(w.id);
                });
              } else setPickOpen(true);
            }}
          >
            <Star
              className="h-4 w-4 mr-1"
              fill={inWishlist ? "currentColor" : "none"}
            />
            {inWishlist ? "In Wishlist" : "Add to Wishlist"}
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {TIMEFRAMES.map((tf) => (
          <button
            key={tf}
            type="button"
            onClick={() => setTimeframe(tf)}
            className={cn(
              "px-2.5 py-1 rounded-md text-xs border",
              timeframe === tf
                ? "bg-primary/20 text-primary border-primary/40"
                : "border-border text-muted-foreground hover:bg-secondary"
            )}
          >
            {tf}
          </button>
        ))}
      </div>

      <Card>
        <CardHeader className="py-3">
          <CardTitle className="text-base">Chart</CardTitle>
        </CardHeader>
        <CardContent>
          <EquityConsolidationChart
            data={chartQuery.data}
            isLoading={chartQuery.isLoading}
            liveLtp={ltp}
          />
        </CardContent>
      </Card>

      {detail && detail.score != null && (
        <Card>
          <CardHeader className="py-3">
            <CardTitle className="text-base">Pattern</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
            <div>
              <div className="text-xs text-muted-foreground">Pattern</div>
              <div>Consolidation</div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Score</div>
              <div className="font-semibold">{Number(detail.score).toFixed(1)}</div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Support</div>
              <div>{formatInr(detail.support)}</div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Resistance</div>
              <div>{formatInr(detail.resistance)}</div>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="pt-4">
          <TradeInformationGrid
            data={tradeInfoQuery.data}
            isLoading={tradeInfoQuery.isLoading}
            error={tradeInfoQuery.error as Error | null}
          />
        </CardContent>
      </Card>

      <Dialog open={pickOpen} onClose={() => setPickOpen(false)}>
        <DialogTitle>Add to wishlist</DialogTitle>
        <div className="mt-4 space-y-2">
          {wishlists.map((w) => (
            <Button
              key={w.id}
              variant="outline"
              className="w-full justify-start"
              onClick={() => addMutation.mutate(w.id)}
            >
              {w.name}
            </Button>
          ))}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setPickOpen(false)}>
            Cancel
          </Button>
        </DialogFooter>
      </Dialog>
    </div>
  );
});
