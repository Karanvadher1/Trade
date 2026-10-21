import { useCallback, useEffect, useRef } from "react";
import { LineStyle, type IChartApi, type ISeriesApi, type IPriceLine } from "lightweight-charts";
import { api } from "@/api/client";
import { useMarketStore } from "@/stores/marketStore";
import type { SupportResistanceLevel } from "@/types";

interface Props {
  chart: IChartApi | null;
  series: ISeriesApi<"Candlestick"> | null;
  chartReady: boolean;
  /** Bumps after setData — price lines are wiped and must be redrawn. */
  paintEpoch: number;
}

/** Prefer levels near the live NIFTY price so lines stay on the visible scale. */
const CHART_SR_MAX_DISTANCE_POINTS = 400;

/**
 * S/R price lines on the chart.
 * Levels are always calculated from 15m candles (nearby zones already merged
 * server-side) and shown on every chart timeframe without recalculating per TF.
 */
function lineStyleFor(level: SupportResistanceLevel): {
  color: string;
  title: string;
  width: 1 | 2 | 3 | 4;
  style: LineStyle;
} {
  const isSupport =
    level.level_type.includes("support") ||
    level.label === "15S" ||
    level.label === "GS";
  const label =
    level.label ||
    (level.source_data_timeframe === "15m"
      ? isSupport
        ? "15S"
        : "15R"
      : isSupport
        ? "S"
        : "R");
  const priceLabel = `${label}: ${Math.round(level.price).toLocaleString("en-IN")}`;

  return {
    color: isSupport ? "#22c55e" : "#ef4444",
    title: priceLabel,
    width: 2,
    style: LineStyle.Dashed,
  };
}

function levelsNearPrice(
  levels: SupportResistanceLevel[],
  spot: number
): SupportResistanceLevel[] {
  if (!(spot > 0)) return levels;
  const near = levels.filter(
    (l) => Math.abs(l.price - spot) <= CHART_SR_MAX_DISTANCE_POINTS
  );
  if (near.length > 0) return near;
  return [...levels]
    .sort((a, b) => Math.abs(a.price - spot) - Math.abs(b.price - spot))
    .slice(0, 8);
}

function levelKey(levels: SupportResistanceLevel[]): string {
  return levels
    .map((l) => `${l.level_type}:${l.price}`)
    .sort()
    .join("|");
}

export function ChartSupportResistanceLines({
  chart,
  series,
  chartReady,
  paintEpoch,
}: Props) {
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const rawLevelsRef = useRef<SupportResistanceLevel[]>([]);
  const drawnKeyRef = useRef("");
  const niftyPriceRef = useRef(useMarketStore.getState().niftyPrice);

  useEffect(() => {
    return useMarketStore.subscribe((s) => {
      niftyPriceRef.current = s.niftyPrice;
    });
  }, []);

  const clearLines = useCallback(() => {
    if (!series) {
      priceLinesRef.current = [];
      return;
    }
    for (const line of priceLinesRef.current) {
      try {
        series.removePriceLine(line);
      } catch {
        // already removed (e.g. after setData)
      }
    }
    priceLinesRef.current = [];
    drawnKeyRef.current = "";
  }, [series]);

  const drawLevels = useCallback(
    (levels: SupportResistanceLevel[], force = false) => {
      if (!series) return;
      const key = levelKey(levels);
      if (!force && key && key === drawnKeyRef.current) return;

      clearLines();
      for (const level of levels) {
        const style = lineStyleFor(level);
        const priceLine = series.createPriceLine({
          price: level.price,
          color: style.color,
          lineWidth: style.width,
          lineStyle: style.style,
          axisLabelVisible: true,
          title: style.title,
        });
        priceLinesRef.current.push(priceLine);
      }
      drawnKeyRef.current = key;
    },
    [series, clearLines]
  );

  const loadLevels = useCallback(async (forceRefresh = false) => {
    if (!chart || !series) return;
    try {
      const levels = await api.getSupportResistance15mLevels({
        force_refresh: forceRefresh,
      });
      rawLevelsRef.current = levels;
      drawLevels(levelsNearPrice(levels, niftyPriceRef.current), true);
    } catch (err) {
      console.warn("Failed to load 15m S/R levels", err);
    }
  }, [chart, series, drawLevels]);

  useEffect(() => {
    if (!chartReady || !chart || !series) return;
    // First paint: recompute so algorithm/config changes are not stuck behind
    // stale DB rows. Later polls use the fast persisted path.
    void loadLevels(true);
    const interval = setInterval(() => void loadLevels(false), 60_000);
    return () => {
      clearInterval(interval);
      clearLines();
    };
  }, [chartReady, chart, series, loadLevels, clearLines]);

  // setData wipes price lines — redraw from cache without refetch.
  useEffect(() => {
    if (!chartReady || !series || paintEpoch === 0) return;
    if (!rawLevelsRef.current.length) {
      void loadLevels(true);
      return;
    }
    drawnKeyRef.current = "";
    drawLevels(levelsNearPrice(rawLevelsRef.current, niftyPriceRef.current), true);
  }, [paintEpoch, chartReady, series, drawLevels, loadLevels]);

  return null;
}
