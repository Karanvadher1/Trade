import { useCallback, useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  LineStyle,
  type IChartApi,
  type ISeriesApi,
  type LineData,
  type UTCTimestamp,
} from "lightweight-charts";
import { api } from "@/api/client";
import { CANDLE_UP_COLOR } from "@/lib/chartTheme";
import { isConfirmedSetup } from "@/lib/tradeUtils";
import { useMarketStore } from "@/stores/marketStore";
import type { ChartSetupOverlay } from "@/types";

/** How many breakout segments to draw — most recent by breakout time. */
const MAX_CHART_BREAKOUT_LINES = 2;

interface Props {
  timeframe: string;
  chart: IChartApi | null;
  chartReady: boolean;
}

function setupLineColor(setup: ChartSetupOverlay): string {
  return setup.direction === "CE" ? CANDLE_UP_COLOR : "#ef4444";
}

function rangeLineColor(setup: ChartSetupOverlay): string {
  return setup.direction === "CE"
    ? "rgba(245, 158, 11, 0.45)"
    : "rgba(251, 146, 60, 0.45)";
}

function breakoutLevel(setup: ChartSetupOverlay): number {
  return (
    setup.breakout_price ??
    (setup.direction === "CE" ? setup.setup_high : setup.setup_low)
  );
}

function breakoutTimeMs(setup: ChartSetupOverlay): number {
  const iso = setup.breakout_at ?? setup.confirmed_at ?? setup.detected_at;
  if (!iso) return 0;
  const t = Date.parse(iso);
  return Number.isFinite(t) ? t : 0;
}

/** Last N confirmed breakouts by time (most recent first). */
function latestBreakoutsByTime(
  setups: ChartSetupOverlay[],
  limit = MAX_CHART_BREAKOUT_LINES
): ChartSetupOverlay[] {
  const confirmed = setups.filter(
    (s) =>
      s.symbol === "NIFTY" &&
      isConfirmedSetup(s) &&
      s.setup_start_time &&
      s.setup_end_time
  );
  return [...confirmed]
    .sort((a, b) => breakoutTimeMs(b) - breakoutTimeMs(a))
    .slice(0, limit);
}

/** Draws breakout line segments only — isolated from trade/order APIs. */
export function ChartBreakoutLines({ timeframe, chart, chartReady }: Props) {
  const segmentSeriesRef = useRef<ISeriesApi<"Line">[]>([]);
  const queryClient = useQueryClient();
  const tradeSetupSeq = useMarketStore((s) => s.tradeSetupSeq);

  const { data: overlay } = useQuery({
    queryKey: ["chart-trade-overlay"],
    queryFn: api.getChartOverlay,
    enabled: chartReady && !!chart,
    refetchInterval: 30_000,
    staleTime: 5_000,
  });

  useEffect(() => {
    if (tradeSetupSeq > 0) {
      void queryClient.invalidateQueries({ queryKey: ["chart-trade-overlay"] });
    }
  }, [tradeSetupSeq, queryClient]);

  const clearSegmentLines = useCallback(() => {
    if (!chart) return;
    for (const s of segmentSeriesRef.current) {
      try {
        chart.removeSeries(s);
      } catch {
        // already removed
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
    (setups: ChartSetupOverlay[], tradeTf: string) => {
      if (!chart) return;
      clearSegmentLines();
      if (tradeTf !== timeframe) return;

      const toDraw = latestBreakoutsByTime(
        setups.filter((s) => s.timeframe === timeframe)
      );

      for (const setup of toDraw) {
        const start = setup.setup_start_time;
        const end = setup.setup_end_time;
        if (!start || !end) continue;

        const isCE = setup.direction === "CE";
        addSegment(
          start,
          end,
          breakoutLevel(setup),
          setupLineColor(setup),
          2,
          LineStyle.Solid
        );
        addSegment(
          start,
          end,
          isCE ? setup.setup_low : setup.setup_high,
          rangeLineColor(setup),
          1,
          LineStyle.Dotted
        );
      }
    },
    [chart, timeframe, clearSegmentLines, addSegment]
  );

  useEffect(() => {
    if (!chartReady || !chart || !overlay) return;
    const tradeTf = overlay.timeframe ?? timeframe;
    drawSetupSegments(overlay.setups, tradeTf);
    return () => clearSegmentLines();
  }, [chartReady, chart, overlay, timeframe, drawSetupSegments, clearSegmentLines]);

  const tradeTf = overlay?.timeframe ?? null;
  const chartMatchesTrade = !tradeTf || tradeTf === timeframe;

  if (tradeTf && !chartMatchesTrade) {
    return (
      <div className="absolute top-2 right-2 z-20 max-w-xs pointer-events-auto">
        <div className="rounded-md border border-amber-500/40 bg-card/95 backdrop-blur-sm p-2 shadow-lg text-xs text-amber-600 dark:text-amber-400">
          Trade lines use <span className="font-semibold">{tradeTf}</span> — switch chart
          to {tradeTf} to see breakout lines.
        </div>
      </div>
    );
  }

  return null;
}
