import { useCallback, useEffect, useRef } from "react";
import { LineStyle, type IChartApi, type ISeriesApi, type IPriceLine } from "lightweight-charts";
import { api } from "@/api/client";
import type { SupportResistanceLevel } from "@/types";

interface Props {
  chart: IChartApi | null;
  series: ISeriesApi<"Candlestick"> | null;
  chartReady: boolean;
}

const STRONG_SUPPORT = "strong_support";
const STRONG_RESISTANCE = "strong_resistance";

export function ChartSupportResistanceLines({ chart, series, chartReady }: Props) {
  const priceLinesRef = useRef<IPriceLine[]>([]);

  const clearLines = useCallback(() => {
    if (!series) return;
    for (const line of priceLinesRef.current) {
      try {
        series.removePriceLine(line);
      } catch {
        // already removed
      }
    }
    priceLinesRef.current = [];
  }, [series]);

  const drawLevels = useCallback(
    (levels: SupportResistanceLevel[]) => {
      if (!series) return;
      clearLines();

      for (const level of levels) {
        const isSupport = level.level_type === STRONG_SUPPORT;
        const isResistance = level.level_type === STRONG_RESISTANCE;
        if (!isSupport && !isResistance) continue;

        const priceLine = series.createPriceLine({
          price: level.price,
          color: isSupport ? "#22c55e" : "#ef4444",
          lineWidth: 2,
          lineStyle: LineStyle.Solid,
          axisLabelVisible: true,
          title: isSupport ? "Support" : "Resistance",
        });
        priceLinesRef.current.push(priceLine);
      }
    },
    [series, clearLines]
  );

  const loadLevels = useCallback(async () => {
    if (!chart || !series) return;
    try {
      const levels = await api.getSupportResistance();
      const strong = levels.filter(
        (l) => l.level_type === STRONG_SUPPORT || l.level_type === STRONG_RESISTANCE
      );
      drawLevels(strong);
    } catch {
      // chart unaffected
    }
  }, [chart, series, drawLevels]);

  useEffect(() => {
    if (!chartReady || !chart || !series) return;
    void loadLevels();
    const interval = setInterval(() => void loadLevels(), 60000);
    return () => {
      clearInterval(interval);
      clearLines();
    };
  }, [chartReady, chart, series, loadLevels, clearLines]);

  return null;
}
