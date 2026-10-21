import { memo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { EquityConsolidationChart } from "@/components/consolidation/EquityConsolidationChart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { ConsolidationStock, ConsolidationTradeInfo } from "@/types";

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

function freshnessClass(f: string): string {
  if (f === "LIVE") return "bg-emerald-500/15 text-emerald-600";
  if (f === "RECENT") return "bg-sky-500/15 text-sky-600";
  if (f === "STALE") return "bg-amber-500/15 text-amber-700";
  return "bg-muted text-muted-foreground";
}

function TradeInformationPanel({
  data,
  isLoading,
  error,
}: {
  data: ConsolidationTradeInfo | undefined;
  isLoading: boolean;
  error: Error | null;
}) {
  const rows: { label: string; value: string }[] = [
    {
      label: "Traded Volume (Lakhs)",
      value: formatNum(data?.traded_volume_lakhs),
    },
    {
      label: "Traded Value (₹ Cr.)",
      value: formatNum(data?.traded_value_cr),
    },
    {
      label: "Total Market Cap (₹ Cr.)",
      value: formatNum(data?.total_market_cap_cr),
    },
    {
      label: "Free Float Market Cap (₹ Cr.)",
      value: formatNum(data?.free_float_market_cap_cr),
    },
    {
      label: "Impact cost",
      value: formatNum(data?.impact_cost, 4),
    },
    {
      label: "Face Value",
      value: formatNum(data?.face_value),
    },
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
    <div className="rounded-md border border-border/70 p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="text-sm font-medium">Trade Information</div>
        {data?.stale && (
          <span className="text-[10px] text-amber-700">Cached / stale</span>
        )}
      </div>
      {isLoading && !data && (
        <p className="text-xs text-muted-foreground">Loading NSE trade info…</p>
      )}
      {error && !data && (
        <p className="text-xs text-destructive">
          {error.message || "Failed to load trade information"}
        </p>
      )}
      <div className="grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
        {rows.map((row) => (
          <div key={row.label}>
            <div className="text-[11px] text-muted-foreground leading-tight">
              {row.label}
            </div>
            <div className="tabular-nums">{row.value}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

type Props = {
  selected: ConsolidationStock | null;
  timeframe: string;
};

/** Quote/chart polling isolated so filter dropdowns are not re-rendered every 10s. */
export const ConsolidationStockDetail = memo(function ConsolidationStockDetail({
  selected,
  timeframe,
}: Props) {
  const chartQuery = useQuery({
    queryKey: ["consolidation-chart", selected?.equity_id, timeframe],
    queryFn: () => api.getConsolidationChart(selected!.equity_id, timeframe),
    enabled: !!selected?.equity_id,
    refetchInterval: 30_000,
  });

  const quoteQuery = useQuery({
    queryKey: ["consolidation-quote", selected?.equity_id],
    queryFn: () => api.getConsolidationQuote(selected!.equity_id),
    enabled: !!selected?.equity_id,
    refetchInterval: 10_000,
  });

  const tradeInfoQuery = useQuery({
    queryKey: ["consolidation-trade-info", selected?.equity_id],
    queryFn: () => api.getConsolidationTradeInfo(selected!.equity_id),
    enabled: !!selected?.equity_id,
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
  });

  const mcapDisplay =
    tradeInfoQuery.data?.total_market_cap_cr != null
      ? `₹${formatNum(tradeInfoQuery.data.total_market_cap_cr)} Cr`
      : selected?.market_cap_display ?? "—";

  return (
    <Card>
      <CardHeader className="py-3">
        <CardTitle className="text-base">
          {selected ? `${selected.symbol} detail` : "Stock detail"}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {!selected && (
          <p className="text-sm text-muted-foreground">
            Select a stock to view consolidation metrics and live chart.
          </p>
        )}
        {selected && (
          <>
            <div className="grid grid-cols-2 gap-2 text-sm">
              <div>
                <div className="text-xs text-muted-foreground">Company</div>
                <div>{selected.company_name ?? selected.symbol}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Live LTP</div>
                <div className="tabular-nums">
                  {quoteQuery.data
                    ? formatInr(quoteQuery.data.ltp)
                    : formatInr(selected.current_price)}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Score</div>
                <div className="font-semibold">{selected.score.toFixed(1)}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Market Cap</div>
                <div>
                  {mcapDisplay}{" "}
                  <span className="text-xs text-muted-foreground">
                    ({selected.market_cap_category})
                  </span>
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Support</div>
                <div>{formatInr(selected.support)}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Resistance</div>
                <div>{formatInr(selected.resistance)}</div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Range</div>
                <div>
                  {selected.range_width_percent != null
                    ? `${selected.range_width_percent.toFixed(2)}%`
                    : "—"}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Duration</div>
                <div>
                  {selected.duration_candles} candles ({selected.duration_minutes}m)
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Detected</div>
                <div className="text-xs">
                  {selected.detected_at
                    ? new Date(selected.detected_at).toLocaleString()
                    : "—"}
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">Freshness</div>
                <Badge className={cn("text-[10px]", freshnessClass(selected.freshness))}>
                  {selected.freshness}
                </Badge>
              </div>
            </div>
            <TradeInformationPanel
              data={tradeInfoQuery.data}
              isLoading={tradeInfoQuery.isLoading}
              error={tradeInfoQuery.error as Error | null}
            />
            <EquityConsolidationChart
              data={chartQuery.data}
              isLoading={chartQuery.isLoading}
              liveLtp={quoteQuery.data?.ltp ?? selected.current_price}
            />
          </>
        )}
      </CardContent>
    </Card>
  );
});
