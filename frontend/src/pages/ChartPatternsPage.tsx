import { memo, useCallback, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ScanSearch, Star } from "lucide-react";
import { api } from "@/api/client";
import {
  PatternFilters,
  resolveMarketCapPreset,
  type PatternFilterState,
} from "@/components/chart-patterns/PatternFilters";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import type { PatternResultStock } from "@/types";

function formatInr(n: number | null | undefined): string {
  if (n == null || Number.isNaN(n)) return "—";
  return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function freshnessClass(f: string): string {
  if (f === "LIVE") return "bg-emerald-500/15 text-emerald-600";
  if (f === "RECENT") return "bg-sky-500/15 text-sky-600";
  if (f === "STALE") return "bg-amber-500/15 text-amber-700";
  return "bg-muted text-muted-foreground";
}

const DEFAULT_FILTERS: PatternFilterState = {
  pattern: "consolidation",
  timeframe: "15m",
  marketCapPreset: "any",
};

function readFilters(params: URLSearchParams): PatternFilterState {
  return {
    pattern: params.get("pattern") || DEFAULT_FILTERS.pattern,
    timeframe: params.get("timeframe") || DEFAULT_FILTERS.timeframe,
    marketCapPreset: params.get("mcap") || DEFAULT_FILTERS.marketCapPreset,
  };
}

function openStockTab(equityId: string, filters: PatternFilterState) {
  const qs = new URLSearchParams({
    timeframe: filters.timeframe,
    pattern: filters.pattern,
  });
  window.open(
    `/chart-patterns/stocks/${equityId}?${qs.toString()}`,
    "_blank",
    "noopener,noreferrer"
  );
}

export const ChartPatternsPage = memo(function ChartPatternsPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => readFilters(searchParams), [searchParams]);
  const page = Math.max(1, Number(searchParams.get("page") || "1") || 1);
  const [pickForEquity, setPickForEquity] = useState<PatternResultStock | null>(null);

  const metaQuery = useQuery({
    queryKey: ["chart-patterns-meta"],
    queryFn: api.getChartPatternsMeta,
    staleTime: 60_000,
  });

  const wishlistsQuery = useQuery({
    queryKey: ["wishlists"],
    queryFn: api.getWishlists,
    staleTime: 15_000,
  });

  const onApply = useCallback(
    (next: PatternFilterState) => {
      const p = new URLSearchParams(searchParams);
      p.set("pattern", next.pattern);
      p.set("timeframe", next.timeframe);
      if (next.marketCapPreset && next.marketCapPreset !== "any") {
        p.set("mcap", next.marketCapPreset);
      } else {
        p.delete("mcap");
      }
      p.set("page", "1");
      setSearchParams(p, { replace: true });
    },
    [searchParams, setSearchParams]
  );

  const setPage = useCallback(
    (nextPage: number | ((prev: number) => number)) => {
      const resolved = typeof nextPage === "function" ? nextPage(page) : nextPage;
      const p = new URLSearchParams(searchParams);
      p.set("page", String(Math.max(1, resolved)));
      setSearchParams(p, { replace: true });
    },
    [page, searchParams, setSearchParams]
  );

  const listParams = useMemo(() => {
    const presets = metaQuery.data?.market_cap_presets ?? [];
    const preset = resolveMarketCapPreset(presets, filters.marketCapPreset);
    const params: Record<string, string | number | undefined> = {
      pattern: filters.pattern,
      timeframe: filters.timeframe,
      market_cap_op: preset.op,
      page,
      per_page: 50,
      sort_by: "score",
      sort_dir: "desc",
    };
    if (preset.op === "between") {
      if (preset.min_cr != null) params.market_cap_min_cr = preset.min_cr;
      if (preset.max_cr != null) params.market_cap_max_cr = preset.max_cr;
    } else if (preset.op !== "any" && preset.value_cr != null) {
      params.market_cap_value_cr = preset.value_cr;
    }
    return params;
  }, [filters, page, metaQuery.data?.market_cap_presets]);

  const listQuery = useQuery({
    queryKey: ["chart-pattern-results", listParams],
    queryFn: () => api.getPatternResults(listParams),
    refetchInterval: 60_000,
  });

  const rows = listQuery.data?.data ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / 50));
  const wishlists = wishlistsQuery.data?.data ?? [];

  const addMutation = useMutation({
    mutationFn: ({ wid, equityId }: { wid: string; equityId: string }) =>
      api.addWishlistStock(wid, equityId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["wishlists"] });
      queryClient.invalidateQueries({ queryKey: ["wishlist-stocks"] });
      queryClient.invalidateQueries({ queryKey: ["chart-pattern-results"] });
      setPickForEquity(null);
    },
  });

  const removeMutation = useMutation({
    mutationFn: ({ wid, equityId }: { wid: string; equityId: string }) =>
      api.removeWishlistStock(wid, equityId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["wishlists"] });
      queryClient.invalidateQueries({ queryKey: ["wishlist-stocks"] });
      queryClient.invalidateQueries({ queryKey: ["chart-pattern-results"] });
    },
  });

  const toggleWishlist = (row: PatternResultStock) => {
    if (row.in_wishlist && row.wishlist_ids?.length) {
      removeMutation.mutate({ wid: row.wishlist_ids[0], equityId: row.equity_id });
      return;
    }
    if (wishlists.length === 1) {
      addMutation.mutate({ wid: wishlists[0].id, equityId: row.equity_id });
      return;
    }
    if (wishlists.length === 0) {
      api.createWishlist("My Watchlist").then((w) => {
        queryClient.invalidateQueries({ queryKey: ["wishlists"] });
        addMutation.mutate({ wid: w.id, equityId: row.equity_id });
      });
      return;
    }
    setPickForEquity(row);
  };

  const patternName =
    metaQuery.data?.patterns?.find((p) => p.key === filters.pattern)?.name ??
    (filters.pattern === "consolidation" ? "Consolidation" : filters.pattern);

  return (
    <div className="p-4 space-y-4">
      <div>
        <h1 className="text-xl font-semibold flex items-center gap-2">
          <ScanSearch className="h-5 w-5" />
          Chart Patterns
        </h1>
        <p className="text-sm text-muted-foreground">
          Screen equities by chart pattern. Consolidation is the first supported pattern.
        </p>
      </div>

      <PatternFilters
        key={`${filters.pattern}|${filters.timeframe}|${filters.marketCapPreset}`}
        meta={metaQuery.data}
        initial={filters}
        onApply={onApply}
      />

      <Card>
        <CardHeader className="py-3 flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base">
            {patternName} stocks
            <span className="ml-2 text-sm font-normal text-muted-foreground">
              {total} · {filters.timeframe}
            </span>
          </CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {listQuery.isLoading && (
            <div className="p-6 text-sm text-muted-foreground">Loading…</div>
          )}
          {listQuery.isError && (
            <div className="p-6 text-sm text-destructive">
              Failed to load results. {(listQuery.error as Error).message}
            </div>
          )}
          {!listQuery.isLoading && !listQuery.isError && rows.length === 0 && (
            <div className="p-6 text-sm text-muted-foreground">
              No matching stocks. Pattern results are produced by the background scanner —
              ensure the equity universe is synced and scans have run during market hours.
            </div>
          )}
          {rows.length > 0 && (
            <div className="overflow-auto max-h-[70vh]">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-card border-b border-border text-xs text-muted-foreground">
                  <tr>
                    <th className="text-left font-medium px-3 py-2">Symbol</th>
                    <th className="text-right font-medium px-3 py-2">Price</th>
                    <th className="text-right font-medium px-3 py-2">Market Cap</th>
                    <th className="text-right font-medium px-3 py-2">Range</th>
                    <th className="text-right font-medium px-3 py-2">Level Δ</th>
                    <th className="text-left font-medium px-3 py-2">Detected</th>
                    <th className="text-center font-medium px-3 py-2">Wish</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr
                      key={row.id}
                      className="border-b border-border/60 hover:bg-secondary/40 cursor-pointer"
                      onClick={() => openStockTab(row.equity_id, filters)}
                    >
                      <td className="px-3 py-2">
                        <div className="font-medium">{row.symbol}</div>
                        <div className="text-xs text-muted-foreground truncate max-w-[10rem]">
                          {row.company_name}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {formatInr(row.current_price)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <div className="tabular-nums text-xs">
                          {row.market_cap_display ?? "—"}
                        </div>
                        <div className="text-[10px] text-muted-foreground">
                          {row.market_cap_category}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-xs">
                        {row.range_width_percent != null
                          ? `${row.range_width_percent.toFixed(2)}%`
                          : "—"}
                        <div className="text-muted-foreground">
                          {formatInr(row.support)}–{formatInr(row.resistance)}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-xs">
                        {row.level_distance != null ? formatInr(row.level_distance) : "—"}
                      </td>
                      <td className="px-3 py-2 text-xs">
                        {row.detected_at
                          ? new Date(row.detected_at).toLocaleString("en-IN", {
                              hour: "2-digit",
                              minute: "2-digit",
                              day: "2-digit",
                              month: "short",
                            })
                          : "—"}
                        <div>
                          <Badge className={cn("text-[10px]", freshnessClass(row.freshness))}>
                            {row.freshness}
                          </Badge>
                        </div>
                      </td>
                      <td className="px-3 py-2 text-center">
                        <button
                          type="button"
                          title={row.in_wishlist ? "In wishlist" : "Add to wishlist"}
                          className={cn(
                            "inline-flex p-1 rounded hover:bg-secondary",
                            row.in_wishlist ? "text-amber-500" : "text-muted-foreground"
                          )}
                          onClick={(e) => {
                            e.stopPropagation();
                            toggleWishlist(row);
                          }}
                        >
                          <Star
                            className="h-4 w-4"
                            fill={row.in_wishlist ? "currentColor" : "none"}
                          />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex items-center justify-between px-3 py-2 border-t border-border text-xs">
            <span>
              Page {page} / {totalPages}
            </span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Prev
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <Dialog open={!!pickForEquity} onClose={() => setPickForEquity(null)}>
        <DialogTitle>Add to wishlist</DialogTitle>
        <p className="mt-2 text-sm text-muted-foreground">
          Choose a list for {pickForEquity?.symbol}
        </p>
        <div className="mt-4 space-y-2">
          {wishlists.map((w) => (
            <Button
              key={w.id}
              variant="outline"
              className="w-full justify-start"
              disabled={addMutation.isPending}
              onClick={() =>
                pickForEquity &&
                addMutation.mutate({ wid: w.id, equityId: pickForEquity.equity_id })
              }
            >
              {w.name}
            </Button>
          ))}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setPickForEquity(null)}>
            Cancel
          </Button>
        </DialogFooter>
      </Dialog>
    </div>
  );
});
