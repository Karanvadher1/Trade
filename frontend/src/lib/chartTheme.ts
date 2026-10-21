import type { Theme } from "@/stores/themeStore";

/** Natural leaf green for bullish candles and CE breakout lines. */
export const CANDLE_UP_COLOR = "#4F7942";

/** Brighter badge colors for the live price + countdown popup (white text contrast). */
export const LIVE_LABEL_UP = "#3f8f3a";
export const LIVE_LABEL_DOWN = "#e11d48";

export interface ChartColors {
  background: string;
  text: string;
  grid: string;
  border: string;
}

const CHART_THEMES: Record<Theme, ChartColors> = {
  dark: {
    background: "#0f1419",
    text: "#94a3b8",
    grid: "#1e293b",
    border: "#1e293b",
  },
  light: {
    background: "#ffffff",
    text: "#64748b",
    grid: "#e2e8f0",
    border: "#cbd5e1",
  },
};

export function getChartTheme(theme: Theme): ChartColors {
  return CHART_THEMES[theme];
}
