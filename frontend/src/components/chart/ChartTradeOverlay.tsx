import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  LineStyle,
  type IChartApi,
  type ISeriesApi,
  type LineData,
  type UTCTimestamp,
} from "lightweight-charts";
import { TrendingUp, TrendingDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { CANDLE_UP_COLOR } from "@/lib/chartTheme";
import { formatCurrency } from "@/lib/utils";
import type { ChartOverlay, ChartSetupOverlay, ChartSignalOverlay } from "@/types";

interface Props {
  timeframe: string;
  chart: IChartApi | null;
  chartReady: boolean;
  tradeSetupEvent: ChartSetupOverlay | null;
  tradeSignalEvent: ChartSignalOverlay | null;
}

function setupLineColor(setup: ChartSetupOverlay): string {
  if (setup.direction === "CE") return CANDLE_UP_COLOR;
  return "#ef4444";
}

function isConfirmedSetup(setup: ChartSetupOverlay): boolean {
  return setup.status.toLowerCase() === "confirmed";
}

function rangeLineColor(setup: ChartSetupOverlay): string {
  if (setup.direction === "CE") {
    return "rgba(245, 158, 11, 0.45)";
  }
  return "rgba(251, 146, 60, 0.45)";
}

export function ChartTradeOverlay({
  timeframe,
  chart,
  chartReady,
  tradeSetupEvent,
  tradeSignalEvent,
}: Props) {
  const segmentSeriesRef = useRef<ISeriesApi<"Line">[]>([]);
  const [overlay, setOverlay] = useState<ChartOverlay | null>(null);
  const [orderingId, setOrderingId] = useState<string | null>(null);

  const clearSegmentLines = useCallback(() => {
    if (!chart) return;
    for (const s of segmentSeriesRef.current) {
      try {
        chart.removeSeries(s);
      } catch {
        // series may already be removed
      }
    }
    segmentSeriesRef.current = [];
  }, [chart]);

  const addSegment = useCallback(
    (
      startTime: number,
      endTime: number,
      price: number,
      color: string,
      lineWidth: 1 | 2 | 3 | 4,
      lineStyle: LineStyle
    ) => {
      if (!chart || startTime <= 0 || endTime <= 0) return;

      const lineSeries = chart.addLineSeries({
        color,
        lineWidth,
        lineStyle,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      const data: LineData[] = [
        { time: startTime as UTCTimestamp, value: price },
        { time: endTime as UTCTimestamp, value: price },
      ];
      lineSeries.setData(data);
      segmentSeriesRef.current.push(lineSeries);
    },
    [chart]
  );

  const drawSetupSegments = useCallback(
    (setups: ChartSetupOverlay[]) => {
      if (!chart) return;
      clearSegmentLines();

      for (const setup of setups) {
        if (setup.timeframe !== timeframe || setup.symbol !== "NIFTY") continue;
        if (!isConfirmedSetup(setup)) continue;

        const start = setup.setup_start_time;
        const end = setup.setup_end_time;
        if (!start || !end) continue;

        const isCE = setup.direction === "CE";

        addSegment(
          start,
          end,
          setup.breakout_price,
          setupLineColor(setup),
          2,
          LineStyle.Solid
        );

        const rangePrice = isCE ? setup.setup_low : setup.setup_high;
        addSegment(start, end, rangePrice, rangeLineColor(setup), 1, LineStyle.Dotted);
      }
    },
    [chart, timeframe, clearSegmentLines, addSegment]
  );

  const loadOverlay = useCallback(async () => {
    try {
      const data = await api.getChartOverlay();
      setOverlay(data);
      const tradeTf = data.timeframe ?? timeframe;
      drawSetupSegments(tradeTf === timeframe ? data.setups : []);
    } catch (e) {
      console.error("Failed to load chart trade overlay", e);
    }
  }, [timeframe, drawSetupSegments]);

  useEffect(() => {
    if (!chartReady || !chart) return;
    loadOverlay();
    return () => clearSegmentLines();
  }, [chartReady, chart, loadOverlay, clearSegmentLines]);

  useEffect(() => {
    if (!tradeSetupEvent || tradeSetupEvent.timeframe !== timeframe) return;
    if (!isConfirmedSetup(tradeSetupEvent)) return;
    void loadOverlay();
  }, [tradeSetupEvent, timeframe, loadOverlay]);

  useEffect(() => {
    if (!tradeSignalEvent || tradeSignalEvent.timeframe !== timeframe) return;
    setOverlay((prev) => {
      const signals = prev?.signals ?? [];
      const idx = signals.findIndex((s) => s.id === tradeSignalEvent.id);
      const nextSignals =
        idx >= 0
          ? signals.map((s, i) => (i === idx ? tradeSignalEvent : s))
          : [tradeSignalEvent, ...signals];
      return {
        timeframe,
        target_points: tradeSignalEvent.target_points ?? prev?.target_points ?? 0,
        setups: prev?.setups ?? [],
        signals: nextSignals,
      };
    });
  }, [tradeSignalEvent, timeframe]);

  const orderMutation = useMutation({
    mutationFn: ({ signalId, lots }: { signalId: string; lots: number }) =>
      api.executeOrder(signalId, { lots }),
    onSettled: () => setOrderingId(null),
    onSuccess: () => loadOverlay(),
  });

  const tradeTf = overlay?.timeframe ?? null;
  const chartMatchesTrade = tradeTf === timeframe;
  const activeSetups =
    overlay?.setups.filter((s) => s.symbol === "NIFTY" && isConfirmedSetup(s)) ?? [];
  const activeSignals =
    overlay?.signals.filter((s) => s.status === "ACTIVE") ?? [];

  if (
    activeSetups.length === 0 &&
    activeSignals.length === 0 &&
    !(tradeTf && !chartMatchesTrade)
  ) {
    return null;
  }

  return (
    <div className="absolute top-2 right-2 z-20 flex flex-col gap-2 max-w-xs w-full pointer-events-auto">
      {tradeTf && !chartMatchesTrade && (
        <div className="rounded-md border border-amber-500/40 bg-card/95 backdrop-blur-sm p-2 shadow-lg text-xs text-amber-600 dark:text-amber-400">
          Trade lines use <span className="font-semibold">{tradeTf}</span> — switch chart to{" "}
          {tradeTf} to see breakout lines.
        </div>
      )}
      {activeSetups.length > 0 && (
        <div className="rounded-md border border-border bg-card/95 backdrop-blur-sm p-3 shadow-lg text-xs">
          <p className="font-semibold text-foreground mb-2">Confirmed breakouts</p>
          <div className="space-y-2">
            {activeSetups.map((setup) => {
              const isCE = setup.direction === "CE";
              return (
                <div key={setup.id} className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    {isCE ? (
                      <TrendingUp
                        className="h-3.5 w-3.5 shrink-0"
                        style={{ color: setupLineColor(setup) }}
                      />
                    ) : (
                      <TrendingDown
                        className="h-3.5 w-3.5 shrink-0"
                        style={{ color: setupLineColor(setup) }}
                      />
                    )}
                    <span className="text-muted-foreground truncate">
                      {isCE ? "CE" : "PE"} breakout
                    </span>
                  </div>
                  <div className="text-right shrink-0">
                    <span className="font-mono font-medium" style={{ color: setupLineColor(setup) }}>
                      {setup.breakout_price.toLocaleString("en-IN")}
                    </span>
                    <p className="text-[10px] text-muted-foreground">
                      {isCE ? "break above" : "break below"}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
          <p className="text-[10px] text-muted-foreground mt-2 border-t border-border pt-2">
            Trade calc: {tradeTf ?? "—"}
            {!chartMatchesTrade && tradeTf
              ? ` · switch chart to ${tradeTf} to see lines`
              : " · line spans setup → breakout"}
          </p>
        </div>
      )}
      {activeSignals.map((signal) => {
        const isCE = signal.direction === "CE";
        const busy = orderingId === signal.id;
        return (
          <div
            key={signal.id}
            className="rounded-md border border-border bg-card/95 backdrop-blur-sm p-3 shadow-lg text-sm"
          >
            <div className="flex items-center gap-2 mb-2">
              {isCE ? (
                <TrendingUp className="h-4 w-4 text-green-500 shrink-0" />
              ) : (
                <TrendingDown className="h-4 w-4 text-red-500 shrink-0" />
              )}
              <span className="font-semibold text-foreground">{signal.direction} Trade</span>
              <Badge variant="outline" className="text-xs">
                {signal.timeframe}
              </Badge>
            </div>
            <p className="font-mono text-xs text-muted-foreground truncate mb-2">{signal.option_symbol}</p>
            <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs mb-3">
              <span className="text-muted-foreground">Entry</span>
              <span className="text-foreground font-medium">{formatCurrency(signal.entry_price)}</span>
              <span className="text-muted-foreground">Target (+{signal.target_points})</span>
              <span className="text-green-400 font-medium">
                {signal.target_price != null ? formatCurrency(signal.target_price) : "—"}
              </span>
              {signal.breakout_price != null && (
                <>
                  <span className="text-muted-foreground">Breakout</span>
                  <span className="text-amber-400 font-medium">
                    {signal.breakout_price.toLocaleString("en-IN")}
                  </span>
                </>
              )}
            </div>
            <Button
              size="sm"
              className="w-full"
              disabled={busy || orderMutation.isPending}
              onClick={() => {
                setOrderingId(signal.id);
                orderMutation.mutate({ signalId: signal.id, lots: 1 });
              }}
            >
              {busy ? "Placing…" : "Buy"}
            </Button>
            {orderMutation.isSuccess && orderingId === null && (
              <p className="text-xs text-green-400 mt-1">Buy limit placed — modify in Pending</p>
            )}
            {orderMutation.isError && (
              <p className="text-xs text-red-400 mt-1">
                {(orderMutation.error as Error).message}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
