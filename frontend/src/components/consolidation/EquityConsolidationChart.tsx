import { useEffect, useRef } from "react";
import {
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import type { ConsolidationChartResponse } from "@/types";

type Props = {
  data: ConsolidationChartResponse | undefined;
  isLoading?: boolean;
  /** Live LTP — updates the last (forming) candle without a full refetch. */
  liveLtp?: number | null;
};

/**
 * Isolated equity chart for Consolidation Scanner.
 * Does not share state with ChartPage / NIFTY overlays.
 */
export function EquityConsolidationChart({ data, isLoading, liveLtp }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const lastBarRef = useRef<{
    time: number;
    open: number;
    high: number;
    low: number;
    close: number;
  } | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      layout: {
        background: { color: "transparent" },
        textColor: "#94a3b8",
      },
      grid: {
        vertLines: { color: "rgba(148,163,184,0.12)" },
        horzLines: { color: "rgba(148,163,184,0.12)" },
      },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      height: 420,
    });
    const candles = chart.addCandlestickSeries({
      upColor: "#16a34a",
      downColor: "#dc2626",
      borderVisible: false,
      wickUpColor: "#16a34a",
      wickDownColor: "#dc2626",
    });
    const volume = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volume.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });
    chartRef.current = chart;
    candleRef.current = candles;
    volumeRef.current = volume;

    const ro = new ResizeObserver(() => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      volumeRef.current = null;
      priceLinesRef.current = [];
      lastBarRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!data || !candleRef.current || !volumeRef.current) return;

    for (const line of priceLinesRef.current) {
      try {
        candleRef.current.removePriceLine(line);
      } catch {
        // ignore
      }
    }
    priceLinesRef.current = [];

    const rows = data.candles.map((c) => ({
      time: c.time as UTCTimestamp,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));
    candleRef.current.setData(rows);
    volumeRef.current.setData(
      data.candles.map((c) => ({
        time: c.time as UTCTimestamp,
        value: c.volume,
        color: c.close >= c.open ? "rgba(22,163,74,0.4)" : "rgba(220,38,38,0.4)",
      }))
    );

    const last = data.candles[data.candles.length - 1];
    lastBarRef.current = last
      ? {
          time: last.time,
          open: last.open,
          high: last.high,
          low: last.low,
          close: last.close,
        }
      : null;

    const overlay = data.overlay;
    const addLine = (opts: Parameters<ISeriesApi<"Candlestick">["createPriceLine"]>[0]) => {
      if (!candleRef.current) return;
      priceLinesRef.current.push(candleRef.current.createPriceLine(opts));
    };

    if (overlay?.support != null) {
      addLine({
        price: overlay.support,
        color: "#22c55e",
        lineWidth: 2,
        lineStyle: 2,
        axisLabelVisible: true,
        title: "Support",
      });
    }
    if (overlay?.resistance != null) {
      addLine({
        price: overlay.resistance,
        color: "#ef4444",
        lineWidth: 2,
        lineStyle: 2,
        axisLabelVisible: true,
        title: "Resistance",
      });
    }
    const ltp = liveLtp ?? overlay?.current_price;
    if (ltp != null) {
      addLine({
        price: ltp,
        color: "#38bdf8",
        lineWidth: 1,
        lineStyle: 0,
        axisLabelVisible: true,
        title: "LTP",
      });
    }
    chartRef.current?.timeScale().fitContent();
  }, [data, liveLtp]);

  // Push live quote into the forming candle between chart refetches.
  useEffect(() => {
    if (!candleRef.current || liveLtp == null || !Number.isFinite(liveLtp)) return;
    const prev = lastBarRef.current;
    if (prev == null) return;
    if (Math.abs(prev.close - liveLtp) < 0.01) return;

    const next = {
      time: prev.time as UTCTimestamp,
      open: prev.open,
      high: Math.max(prev.high, liveLtp),
      low: Math.min(prev.low, liveLtp),
      close: liveLtp,
    };
    try {
      candleRef.current.update(next);
      lastBarRef.current = { ...next, time: prev.time };
    } catch {
      // setData not run yet — wait for data effect
    }
  }, [liveLtp]);

  return (
    <div className="relative w-full min-h-[420px] rounded-md border border-border bg-background/40">
      {isLoading && (
        <div className="absolute inset-0 z-10 flex items-center justify-center text-sm text-muted-foreground bg-background/50">
          Loading chart…
        </div>
      )}
      {!isLoading && data && data.candles.length === 0 && (
        <div className="absolute inset-0 z-10 flex items-center justify-center text-sm text-muted-foreground">
          Chart data unavailable
        </div>
      )}
      <div ref={containerRef} className="w-full h-[420px]" />
    </div>
  );
}
