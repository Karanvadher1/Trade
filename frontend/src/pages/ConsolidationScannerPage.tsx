import { memo, useCallback, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ScanSearch } from "lucide-react";
import { api } from "@/api/client";
import {
  ConsolidationFilters,
  type ConsolidationFilterState,
} from "@/components/consolidation/ConsolidationFilters";
import { ConsolidationStockDetail } from "@/components/consolidation/ConsolidationStockDetail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { ConsolidationStock } from "@/types";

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

const DEFAULT_FILTERS: ConsolidationFilterState = {
  timeframe: "15m",
  minScore: 70,
  customScore: "70",
  capCategory: "All",
  capMin: "",
  capMax: "",
  durationPreset: "any",
  customDuration: "",
  rangeMin: "",
  rangeMax: "",
  minVolume: "",
  pressure: "All",
  sortBy: "score",
  sortDir: "desc",
  perPage: 50,
};

const FALLBACK_TIMEFRAMES = ["5m", "15m", "30m", "1h", "4h", "1d"];

export const ConsolidationScannerPage = memo(function ConsolidationScannerPage() {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<ConsolidationFilterState>(DEFAULT_FILTERS);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<ConsolidationStock | null>(null);

  const onCommit = useCallback((next: ConsolidationFilterState) => {
    setFilters(next);
    setPage(1);
  }, []);

  const filtersQuery = useQuery({
    queryKey: ["consolidation-filters"],
    queryFn: api.getConsolidationFilters,
    staleTime: 60_000,
  });

  const timeframes = useMemo(
    () => filtersQuery.data?.timeframes ?? FALLBACK_TIMEFRAMES,
    [filtersQuery.data?.timeframes]
  );

  const scoreValue =
    filters.minScore === "custom"
      ? Number(filters.customScore) || undefined
      : filters.minScore;
  const durationMinutes =
    filters.durationPreset === "any"
      ? undefined
      : filters.durationPreset === "custom"
        ? Number(filters.customDuration) || undefined
        : filters.durationPreset;

  const listParams = useMemo(
    () => ({
      timeframe: filters.timeframe,
      min_score: scoreValue,
      consolidating_only: true,
      market_cap_category: filters.capCategory === "All" ? undefined : filters.capCategory,
      market_cap_min: filters.capMin ? Number(filters.capMin) * 10_000_000 : undefined,
      market_cap_max: filters.capMax ? Number(filters.capMax) * 10_000_000 : undefined,
      min_duration_minutes: durationMinutes,
      min_range_width: filters.rangeMin ? Number(filters.rangeMin) : undefined,
      max_range_width: filters.rangeMax ? Number(filters.rangeMax) : undefined,
      min_avg_volume: filters.minVolume ? Number(filters.minVolume) : undefined,
      pressure: filters.pressure === "All" ? undefined : filters.pressure,
      sort_by: filters.sortBy,
      sort_dir: filters.sortDir,
      page,
      per_page: filters.perPage,
    }),
    [
      filters.timeframe,
      scoreValue,
      filters.capCategory,
      filters.capMin,
      filters.capMax,
      durationMinutes,
      filters.rangeMin,
      filters.rangeMax,
      filters.minVolume,
      filters.pressure,
      filters.sortBy,
      filters.sortDir,
      page,
      filters.perPage,
    ]
  );

  const listQuery = useQuery({
    queryKey: ["consolidation-stocks", listParams],
    queryFn: () => api.getConsolidationStocks(listParams),
    refetchInterval: 60_000,
  });

  const syncMutation = useMutation({
    mutationFn: api.syncConsolidationUniverse,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["consolidation-stocks"] }),
  });

  const scanMutation = useMutation({
    mutationFn: () => api.runConsolidationScan(filters.timeframe, 25),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["consolidation-stocks"] }),
  });

  const rows = listQuery.data?.data ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / filters.perPage));

  return (
    <div className="p-4 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold flex items-center gap-2">
            <ScanSearch className="h-5 w-5" />
            Consolidation Scanner
          </h1>
          <p className="text-sm text-muted-foreground">
            Isolated NSE equity consolidation scan — independent of NIFTY options trading.
          </p>
        </div>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={syncMutation.isPending}
            onClick={() => syncMutation.mutate()}
          >
            {syncMutation.isPending ? "Syncing…" : "Sync Universe"}
          </Button>
          <Button
            size="sm"
            disabled={scanMutation.isPending}
            onClick={() => scanMutation.mutate()}
          >
            {scanMutation.isPending ? "Scanning…" : "Scan Batch"}
          </Button>
        </div>
      </div>

      <ConsolidationFilters
        timeframes={timeframes}
        initial={DEFAULT_FILTERS}
        onCommit={onCommit}
      />

      <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
        <Card>
          <CardHeader className="py-3 flex-row items-center justify-between space-y-0">
            <CardTitle className="text-base">
              Consolidating stocks
              <span className="ml-2 text-sm font-normal text-muted-foreground">
                {total} total
              </span>
            </CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {listQuery.isLoading && (
              <div className="p-6 text-sm text-muted-foreground">Loading…</div>
            )}
            {listQuery.isError && (
              <div className="p-6 text-sm text-destructive">
                Failed to load scanner results. {(listQuery.error as Error).message}
              </div>
            )}
            {!listQuery.isLoading && !listQuery.isError && rows.length === 0 && (
              <div className="p-6 text-sm text-muted-foreground">
                No consolidating stocks for these filters. Sync the equity universe and run a
                scan batch during market hours.
              </div>
            )}
            {rows.length > 0 && (
              <div className="overflow-auto max-h-[70vh]">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-card border-b border-border text-xs text-muted-foreground">
                    <tr>
                      <th className="text-left font-medium px-3 py-2">Symbol</th>
                      <th className="text-right font-medium px-3 py-2">Price</th>
                      <th className="text-right font-medium px-3 py-2">MCap</th>
                      <th className="text-right font-medium px-3 py-2">Score</th>
                      <th className="text-right font-medium px-3 py-2">Support</th>
                      <th className="text-right font-medium px-3 py-2">Resistance</th>
                      <th className="text-right font-medium px-3 py-2">Range %</th>
                      <th className="text-right font-medium px-3 py-2">Duration</th>
                      <th className="text-left font-medium px-3 py-2">Fresh</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr
                        key={row.id}
                        className={cn(
                          "border-b border-border/60 cursor-pointer hover:bg-secondary/40",
                          selected?.equity_id === row.equity_id && "bg-primary/10"
                        )}
                        onClick={() => setSelected(row)}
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
                        <td className="px-3 py-2 text-right font-semibold tabular-nums">
                          {row.score.toFixed(0)}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {formatInr(row.support)}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {formatInr(row.resistance)}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {row.range_width_percent != null
                            ? `${row.range_width_percent.toFixed(2)}%`
                            : "—"}
                        </td>
                        <td className="px-3 py-2 text-right text-xs">
                          {row.duration_candles}c
                          <div className="text-muted-foreground">{row.timeframe}</div>
                        </td>
                        <td className="px-3 py-2">
                          <Badge className={cn("text-[10px]", freshnessClass(row.freshness))}>
                            {row.freshness}
                          </Badge>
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

        <ConsolidationStockDetail selected={selected} timeframe={filters.timeframe} />
      </div>
    </div>
  );
});
