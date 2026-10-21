import { memo, useCallback, useEffect, useRef, useState } from "react";
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type CandlestickData,
  type MouseEventParams,
  type UTCTimestamp,
  ColorType,
  TickMarkType,
} from "lightweight-charts";
import { Card, CardContent } from "@/components/ui/card";
import { ChartBreakoutLines } from "@/components/chart/ChartBreakoutLines";
import { ChartSupportResistanceLines } from "@/components/chart/ChartSupportResistanceLines";
import {
  ChartToolbar,
  CHART_TIMEFRAMES,
  type ChartTimeframe,
} from "@/components/chart/ChartToolbar";
import { CANDLE_UP_COLOR, LIVE_LABEL_DOWN, LIVE_LABEL_UP, getChartTheme } from "@/lib/chartTheme";
import { useThemeStore } from "@/stores/themeStore";
import {
  useMarketStore,
  setChartTickListener,
  type ChartCandleUpdate,
  type ChartRefreshUpdate,
} from "@/stores/marketStore";
import { formatNumber, parseUtcIso } from "@/lib/utils";
const DEFAULT_TIMEFRAME: ChartTimeframe = "3m";
const CHART_TF_STORAGE_KEY = "trade-chart-timeframe";
const TF_MINUTES: Record<ChartTimeframe, number> = {
  "1m": 1,
  "3m": 3,
  "5m": 5,
  "15m": 15,
  "30m": 30,
};
/** NSE cash session open — candle buckets align here (matches backend). */
const MARKET_OPEN_MINS = 9 * 60 + 15;
const IST_TZ = "Asia/Kolkata";

function readStoredTimeframe(): ChartTimeframe {
  try {
    const value = localStorage.getItem(CHART_TF_STORAGE_KEY);
    if (value && CHART_TIMEFRAMES.includes(value as ChartTimeframe)) {
      return value as ChartTimeframe;
    }
  } catch {
    // ignore
  }
  return DEFAULT_TIMEFRAME;
}

function storeTimeframe(tf: ChartTimeframe) {
  try {
    localStorage.setItem(CHART_TF_STORAGE_KEY, tf);
  } catch {
    // ignore
  }
}
const CHART_HEIGHT = 520;

function parseCandleStartMs(timestamp: string | null | undefined): number | null {
  if (!timestamp) return null;
  const ms = parseUtcIso(timestamp).getTime();
  return Number.isNaN(ms) ? null : ms;
}

/** Current IST wall-clock parts (hour/minute/second). */
function istClockParts(nowMs: number): { hour: number; minute: number; second: number } {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: IST_TZ,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).formatToParts(new Date(nowMs));
  const num = (type: string) =>
    Number(parts.find((p) => p.type === type)?.value ?? "0");
  return { hour: num("hour") % 24, minute: num("minute"), second: num("second") };
}

/**
 * Ms until the current TF candle closes.
 * Prefer live bucket `timestamp` (period open); fall back to IST 09:15-aligned clock.
 */
function msUntilCandleClose(
  timeframe: ChartTimeframe,
  liveTimestamp: string | null | undefined,
  nowMs = Date.now()
): number {
  const periodMs = TF_MINUTES[timeframe] * 60_000;
  const startMs = parseCandleStartMs(liveTimestamp);
  if (startMs != null) {
    const endMs = startMs + periodMs;
    // If timestamp is stale/past (missed roll), fall through to clock alignment.
    if (endMs > nowMs - 1500) {
      return Math.max(0, endMs - nowMs);
    }
  }

  const { hour, minute, second } = istClockParts(nowMs);
  const candleMins = hour * 60 + minute;
  const minsFromOpen = candleMins - MARKET_OPEN_MINS;
  if (minsFromOpen < 0) return 0;

  const minutes = TF_MINUTES[timeframe];
  const intoBucket = minsFromOpen % minutes;
  const secsLeftInMinute = 60 - second;
  const wholeMinutesLeft = minutes - intoBucket - 1;
  return Math.max(0, wholeMinutesLeft * 60_000 + secsLeftInMinute * 1000);
}

function formatCountdown(ms: number): string {
  const totalSec = Math.max(0, Math.ceil(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

interface HoverOhlc {
  open: number;
  high: number;
  low: number;
  close: number;
  label: string;
}

interface CandleRow {
  time: number;
  display_time: string;
  display_date: string;
  session: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  timestamp?: string;
  chart_time?: number;
}

interface ChartLoadResponse {
  timeframe: string;
  source: string;
  boundary_index: number;
  historical_last_time: number;
  historical: { candles: CandleRow[] };
  live: { candle: CandleRow | null };
}

type DisplayLabel = { time: string; date: string };

function buildTickIndex(
  historical: CandleRow[],
  live: CandleRow | null
): { time: number; label: DisplayLabel }[] {
  const rows = live ? [...historical, live] : historical;
  return rows
    .map((c) => ({
      time: c.time,
      label: { time: c.display_time, date: c.display_date },
    }))
    .sort((a, b) => a.time - b.time);
}

function resolveLabel(
  time: number,
  tickIndex: { time: number; label: DisplayLabel }[]
): DisplayLabel {
  if (tickIndex.length === 0) return { time: "", date: "" };

  const exact = tickIndex.find((t) => t.time === time);
  if (exact) return exact.label;

  let lo = 0;
  let hi = tickIndex.length - 1;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (tickIndex[mid].time < time) lo = mid + 1;
    else hi = mid;
  }

  const right = tickIndex[lo];
  const left = lo > 0 ? tickIndex[lo - 1] : right;
  const pick =
    Math.abs(left.time - time) <= Math.abs(right.time - time) ? left : right;
  return pick.label;
}

function toBar(c: CandleRow): CandlestickData {
  return {
    time: c.time as UTCTimestamp,
    open: c.open,
    high: c.high,
    low: c.low,
    close: c.close,
  };
}

function buildSeriesData(
  historical: CandleRow[],
  live: CandleRow | null,
  histLastTime: number
): { bars: CandlestickData[]; liveBar: CandlestickData | null } {
  const bars = historical.map(toBar);
  if (!live) return { bars, liveBar: null };

  // Live must sit in its own slot after the last completed bar.
  if (histLastTime > 0 && live.time <= histLastTime) {
    return { bars, liveBar: null };
  }

  return { bars, liveBar: toBar(live) };
}

function normalizeBars(bars: CandlestickData[]): CandlestickData[] {
  const byTime = new Map<number, CandlestickData>();
  for (const bar of bars) {
    byTime.set(bar.time as number, bar);
  }
  return [...byTime.values()].sort((a, b) => (a.time as number) - (b.time as number));
}

export const ChartPage = memo(function ChartPage() {
  const chartShellRef = useRef<HTMLDivElement>(null);
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const tickIndexRef = useRef<{ time: number; label: DisplayLabel }[]>([]);
  const historicalLastTimeRef = useRef<number>(0);
  const liveBarRef = useRef<CandlestickData | null>(null);
  const liveTimestampRef = useRef<string | null>(null);
  const hasPaintedRef = useRef(false);
  const focusTodayOnPaintRef = useRef(true);

  const [timeframe, setTimeframe] = useState<ChartTimeframe>(readStoredTimeframe);
  const [chartReady, setChartReady] = useState(false);
  const [paintEpoch, setPaintEpoch] = useState(0);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [data, setData] = useState<ChartLoadResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  // Imperative overlays — avoid setState on tick/hover (closes native <select>).
  const liveBadgeRef = useRef<HTMLDivElement>(null);
  const liveBadgeInnerRef = useRef<HTMLDivElement>(null);
  const liveBadgePriceRef = useRef<HTMLDivElement>(null);
  const liveBadgeCountdownRef = useRef<HTMLDivElement>(null);
  const hoverTooltipRef = useRef<HTMLDivElement>(null);
  const hoverLabelRef = useRef<HTMLSpanElement>(null);
  const hoverOpenRef = useRef<HTMLSpanElement>(null);
  const hoverHighRef = useRef<HTMLSpanElement>(null);
  const hoverLowRef = useRef<HTMLSpanElement>(null);
  const hoverCloseRef = useRef<HTMLSpanElement>(null);

  const loadingRef = useRef(loading);
  loadingRef.current = loading;
  const timeframeRef = useRef(timeframe);
  timeframeRef.current = timeframe;

  const theme = useThemeStore((s) => s.theme);
  const resetChartLive = useMarketStore((s) => s.resetChartLive);

  const updateHoverOhlc = useCallback((hover: HoverOhlc | null) => {
    const tooltip = hoverTooltipRef.current;
    if (!tooltip) return;
    if (!hover) {
      tooltip.style.display = "none";
      return;
    }
    tooltip.style.display = "block";
    if (hoverLabelRef.current) {
      hoverLabelRef.current.textContent = hover.label;
      hoverLabelRef.current.style.display = hover.label ? "" : "none";
    }
    hoverOpenRef.current!.textContent = hover.open.toLocaleString("en-IN");
    hoverHighRef.current!.textContent = hover.high.toLocaleString("en-IN");
    hoverLowRef.current!.textContent = hover.low.toLocaleString("en-IN");
    hoverCloseRef.current!.textContent = hover.close.toLocaleString("en-IN");
  }, []);

  const resizeChart = useCallback(() => {
    if (!chartRef.current || !chartContainerRef.current) return;
    const { clientWidth, clientHeight } = chartContainerRef.current;
    if (clientWidth > 0 && clientHeight > 0) {
      chartRef.current.applyOptions({ width: clientWidth, height: clientHeight });
    }
  }, []);

  const applyTimeFormatters = useCallback((chart: IChartApi) => {
    chart.applyOptions({
      localization: {
        timeFormatter: (time: number) => {
          const label = resolveLabel(time, tickIndexRef.current);
          if (!label.time) return "";
          return `${label.date} ${label.time}`;
        },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        shiftVisibleRangeOnNewBar: false,
        tickMarkFormatter: (time: UTCTimestamp, tickMarkType: TickMarkType) => {
          const label = resolveLabel(time as number, tickIndexRef.current);
          if (!label.time) return "";
          if (tickMarkType === TickMarkType.DayOfMonth) return label.date;
          return label.time;
        },
      },
    });
  }, []);

  const paintChart = useCallback((payload: ChartLoadResponse) => {
      if (!seriesRef.current) return false;

      const historical = payload.historical.candles;
      const live = payload.live.candle;
      const histLastTime = payload.historical_last_time;

      tickIndexRef.current = buildTickIndex(historical, live);
      const { bars, liveBar } = buildSeriesData(historical, live, histLastTime);
      if (bars.length === 0) return false;

      // Preserve user zoom/pan across soft reloads (setData can reset the time scale).
      let savedRange: { from: number; to: number } | null = null;
      if (!focusTodayOnPaintRef.current && chartRef.current) {
        try {
          const range = chartRef.current.timeScale().getVisibleLogicalRange();
          if (range) savedRange = { from: range.from, to: range.to };
        } catch {
          // ignore
        }
      }

      const normalized = normalizeBars(bars);

      try {
        seriesRef.current.setData(normalized);
        if (liveBar) {
          seriesRef.current.update(liveBar);
        }
      } catch (e) {
        console.error("Chart setData failed", e);
        return false;
      }

      historicalLastTimeRef.current = histLastTime;
      liveBarRef.current = liveBar;
      liveTimestampRef.current = payload.live.candle?.timestamp ?? null;
      if (chartRef.current) {
        applyTimeFormatters(chartRef.current);
      }

      const boundary = payload.boundary_index;
      if (boundary > 0 && boundary < historical.length) {
        seriesRef.current.setMarkers([
          {
            time: historical[boundary].time as UTCTimestamp,
            position: "aboveBar",
            color: "#f59e0b",
            shape: "circle",
            text: "New day",
          },
        ]);
      } else {
        seriesRef.current.setMarkers([]);
      }

      if (chartRef.current) {
        if (focusTodayOnPaintRef.current) {
          // Show full history (previous session + today); zoom-to-today hid past bars.
          chartRef.current.timeScale().fitContent();
          focusTodayOnPaintRef.current = false;
        } else if (savedRange) {
          try {
            chartRef.current.timeScale().setVisibleLogicalRange(savedRange);
          } catch {
            // ignore
          }
        }
      }
      return true;
  }, [applyTimeFormatters]);

  const loadChart = useCallback(async () => {
    const isRefresh = hasPaintedRef.current;
    if (!isRefresh) {
      setLoading(true);
    }
    setError(false);

    try {
      await fetch(`/api/v1/market/chart/active?timeframe=${timeframe}`, {
        method: "POST",
      });

      const chartRes = await fetch(
        `/api/v1/market/chart?symbol=NIFTY&timeframe=${timeframe}`
      );
      if (!chartRes.ok) throw new Error("Failed to load chart");

      const chartPayload = (await chartRes.json()) as {
        timeframe: string;
        source: string;
        boundary_index: number;
        historical_last_time: number;
        historical: { candles: CandleRow[] };
        live: { candle: CandleRow | null };
      };

      const historical = chartPayload.historical.candles;
      const liveCandle = chartPayload.live.candle;
      if (historical.length === 0 && !liveCandle) {
        throw new Error("No candle data");
      }

      const json: ChartLoadResponse = {
        timeframe: chartPayload.timeframe,
        source: chartPayload.source,
        boundary_index: chartPayload.boundary_index,
        historical_last_time: chartPayload.historical_last_time,
        historical: { candles: historical },
        live: { candle: liveCandle },
      };

      resetChartLive();
      liveTimestampRef.current = null;
      setData(json);
    } catch {
      if (!hasPaintedRef.current) {
        setError(true);
      }
    } finally {
      setLoading(false);
    }
  }, [resetChartLive, timeframe]);

  useEffect(() => {
    loadChart();
  }, [loadChart]);

  useEffect(() => {
    focusTodayOnPaintRef.current = true;
  }, [timeframe]);

  useEffect(() => {
    if (!data || !chartReady || !seriesRef.current) return;
    if (paintChart(data)) {
      hasPaintedRef.current = true;
      setPaintEpoch((n) => n + 1);
    }
  }, [data, chartReady, paintChart]);

  const applyChartColors = useCallback((chart: IChartApi, mode: typeof theme) => {
    const colors = getChartTheme(mode);
    chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: colors.background },
        textColor: colors.text,
      },
      grid: {
        vertLines: { color: colors.grid },
        horzLines: { color: colors.grid },
      },
      rightPriceScale: { borderColor: colors.border },
    });
  }, []);

  useEffect(() => {
    if (!chartContainerRef.current) return;

    const container = chartContainerRef.current;
    const colors = getChartTheme(theme);
    const chart = createChart(container, {
      layout: {
        background: { type: ColorType.Solid, color: colors.background },
        textColor: colors.text,
      },
      grid: {
        vertLines: { color: colors.grid },
        horzLines: { color: colors.grid },
      },
      width: container.clientWidth,
      height: container.clientHeight || CHART_HEIGHT,
      rightPriceScale: { borderColor: colors.border },
      timeScale: { shiftVisibleRangeOnNewBar: false, rightOffset: 8 },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
      handleScale: {
        mouseWheel: true,
        pinch: true,
        axisPressedMouseMove: true,
        axisDoubleClickReset: true,
      },
    });

    const series = chart.addCandlestickSeries({
      upColor: CANDLE_UP_COLOR,
      downColor: "#ef4444",
      borderUpColor: CANDLE_UP_COLOR,
      borderDownColor: "#ef4444",
      wickUpColor: CANDLE_UP_COLOR,
      wickDownColor: "#ef4444",
      // Custom HTML badge (price + countdown) replaces the built-in last-value popup.
      lastValueVisible: false,
      priceLineVisible: true,
    });

    chartRef.current = chart;
    seriesRef.current = series;
    applyTimeFormatters(chart);
    setChartReady(true);

    const resizeObserver = new ResizeObserver(() => resizeChart());
    resizeObserver.observe(container);
    resizeChart();

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      setChartReady(false);
      hasPaintedRef.current = false;
    };
    // Chart instance must survive data/timeframe updates — mount once only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (chartRef.current) {
      applyChartColors(chartRef.current, theme);
    }
  }, [theme, applyChartColors]);

  useEffect(() => {
    if (!chartRef.current || !seriesRef.current || !chartReady) return;

    const chart = chartRef.current;
    const series = seriesRef.current;

    const onCrosshairMove = (param: MouseEventParams) => {
      if (param.point === undefined || param.time === undefined) {
        updateHoverOhlc(null);
        return;
      }
      const bar = param.seriesData.get(series);
      if (!bar || typeof bar !== "object" || !("open" in bar)) {
        updateHoverOhlc(null);
        return;
      }
      const candle = bar as CandlestickData;
      const tick = resolveLabel(param.time as number, tickIndexRef.current);
      updateHoverOhlc({
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close,
        label: tick.time ? `${tick.date} ${tick.time}` : "",
      });
    };

    chart.subscribeCrosshairMove(onCrosshairMove);
    return () => chart.unsubscribeCrosshairMove(onCrosshairMove);
  }, [chartReady, updateHoverOhlc]);

  useEffect(() => {
    const onFullscreenChange = () => {
      setIsFullscreen(document.fullscreenElement === chartShellRef.current);
      requestAnimationFrame(resizeChart);
    };
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", onFullscreenChange);
  }, [resizeChart]);

  const toggleFullscreen = useCallback(async () => {
    if (!chartShellRef.current) return;
    try {
      if (document.fullscreenElement === chartShellRef.current) {
        await document.exitFullscreen();
      } else {
        await chartShellRef.current.requestFullscreen();
      }
    } catch {
      // fullscreen not supported or denied
    }
  }, []);

  const applyLiveTick = useCallback(
    (update: ChartCandleUpdate) => {
      if (!seriesRef.current || !hasPaintedRef.current || loadingRef.current) return;
      if (update.timeframe !== timeframeRef.current) return;

      const c = update.candle;
      const histLast =
        c.historical_last_time ?? historicalLastTimeRef.current;
      const chartTime = (c.chart_time ?? c.time) as number | undefined;
      if (chartTime === undefined || c.close === undefined) return;

      const liveTime = liveBarRef.current
        ? (liveBarRef.current.time as number)
        : null;

      const isNewBucket =
        Boolean(c.is_new) ||
        (c.timestamp !== undefined &&
          liveTimestampRef.current !== null &&
          c.timestamp !== liveTimestampRef.current) ||
        (liveTime !== null && chartTime > liveTime);

      const hasFullOhlc =
        c.open !== undefined && c.high !== undefined && c.low !== undefined;

      // Same forming bucket — update OHLC in place (prefer broker OHLC when present).
      if (liveTime !== null && !isNewBucket && chartTime <= liveTime) {
        const prev = liveBarRef.current!;
        const close = c.close;
        const bar: CandlestickData = hasFullOhlc
          ? {
              time: prev.time,
              open: c.open!,
              high: c.high!,
              low: c.low!,
              close,
            }
          : {
              time: prev.time,
              open: prev.open,
              high: Math.max(prev.high, c.high ?? close, close),
              low: Math.min(prev.low, c.low ?? close, close),
              close,
            };
        if (c.timestamp) liveTimestampRef.current = c.timestamp;
        try {
          seriesRef.current.update(bar);
          liveBarRef.current = bar;
        } catch (e) {
          console.error("Chart tick update failed", e);
        }
        return;
      }

      // New bucket — seal the previous live bar into historical before advancing.
      if (isNewBucket && liveBarRef.current) {
        historicalLastTimeRef.current = Math.max(
          historicalLastTimeRef.current,
          liveBarRef.current.time as number
        );
      }

      const closedLast = Math.max(historicalLastTimeRef.current, histLast);
      if (chartTime <= closedLast) return;

      const open = c.open ?? c.close;
      const high = c.high ?? c.close;
      const low = c.low ?? c.close;
      const bar: CandlestickData = {
        time: chartTime as UTCTimestamp,
        open,
        high,
        low,
        close: c.close,
      };
      if (c.display_time && c.display_date) {
        tickIndexRef.current = [
          ...tickIndexRef.current,
          {
            time: chartTime,
            label: { time: c.display_time, date: c.display_date },
          },
        ].sort((a, b) => a.time - b.time);
        if (chartRef.current) applyTimeFormatters(chartRef.current);
      }
      if (c.timestamp) liveTimestampRef.current = c.timestamp;

      try {
        seriesRef.current.update(bar);
        liveBarRef.current = bar;
      } catch {
        if (!liveBarRef.current) return;
        try {
          const fallback: CandlestickData = {
            time: liveBarRef.current.time,
            open: liveBarRef.current.open,
            high: Math.max(liveBarRef.current.high, high, c.close),
            low: Math.min(liveBarRef.current.low, low, c.close),
            close: c.close,
          };
          seriesRef.current.update(fallback);
          liveBarRef.current = fallback;
        } catch (e) {
          console.error("Chart tick update failed", e);
        }
      }
    },
    [applyTimeFormatters]
  );

  useEffect(() => {
    setChartTickListener(applyLiveTick);
    return () => setChartTickListener(null);
  }, [applyLiveTick]);

  // If chart_tick stalls but nifty_tick still flows, keep the forming candle close alive.
  // Subscribe outside React render so LTP ticks don't remount the timeframe <select>.
  useEffect(() => {
    if (!chartReady) return;

    return useMarketStore.subscribe((s, prev) => {
      if (!hasPaintedRef.current || !seriesRef.current) return;
      const niftyPrice = s.niftyPrice;
      if (!(niftyPrice > 0)) return;
      if (prev && Math.abs(prev.niftyPrice - niftyPrice) < 0.05) return;

      // Bootstrap forming bar when live candle API missed but LTP is flowing.
      if (!liveBarRef.current) {
        const closedLast = historicalLastTimeRef.current;
        if (closedLast <= 0) return;
        const slotTime = (closedLast + TF_MINUTES[timeframe] * 60) as UTCTimestamp;
        const bar: CandlestickData = {
          time: slotTime,
          open: niftyPrice,
          high: niftyPrice,
          low: niftyPrice,
          close: niftyPrice,
        };
        try {
          seriesRef.current.update(bar);
          liveBarRef.current = bar;
        } catch {
          // ignore — wait for chart_tick with a proper bucket
        }
        return;
      }

      const bar = liveBarRef.current;
      if (Math.abs(bar.close - niftyPrice) < 0.05) return;

      const next: CandlestickData = {
        time: bar.time,
        open: bar.open,
        high: Math.max(bar.high, niftyPrice),
        low: Math.min(bar.low, niftyPrice),
        close: niftyPrice,
      };
      try {
        seriesRef.current.update(next);
        liveBarRef.current = next;
      } catch {
        // ignore — lightweight-charts may reject during paint races
      }
    });
  }, [chartReady, timeframe]);

  // Combined live price + candle-close countdown on the right (replaces last-value popup).
  // Updates DOM directly — setState here would re-render ChartPage every 250ms and
  // close the native timeframe <select> while the user is choosing.
  useEffect(() => {
    const hideBadge = () => {
      const el = liveBadgeRef.current;
      if (el) el.style.display = "none";
    };

    if (!chartReady) {
      hideBadge();
      return;
    }

    const tick = () => {
      const badge = liveBadgeRef.current;
      const inner = liveBadgeInnerRef.current;
      const priceEl = liveBadgePriceRef.current;
      const countEl = liveBadgeCountdownRef.current;
      if (!badge || !inner || !priceEl || !countEl) return;

      if (!hasPaintedRef.current || !liveBarRef.current) {
        badge.style.display = "none";
        return;
      }

      const bar = liveBarRef.current;
      const ms = msUntilCandleClose(timeframe, liveTimestampRef.current);
      const countdown = formatCountdown(ms);

      const series = seriesRef.current;
      if (!series || !Number.isFinite(bar.close)) {
        badge.style.display = "none";
        return;
      }

      const isUp = bar.close >= bar.open;
      const color = isUp ? LIVE_LABEL_UP : LIVE_LABEL_DOWN;
      try {
        series.applyOptions({ priceLineColor: color });
        const y = series.priceToCoordinate(bar.close);
        if (y == null) {
          badge.style.display = "none";
          return;
        }
        badge.style.display = "block";
        badge.style.top = `${y}px`;
        inner.style.backgroundColor = color;
        priceEl.textContent = formatNumber(bar.close);
        countEl.textContent = countdown;
      } catch {
        badge.style.display = "none";
      }
    };

    tick();
    const id = window.setInterval(tick, 250);
    return () => {
      window.clearInterval(id);
      hideBadge();
    };
  }, [chartReady, timeframe]);

  useEffect(() => {
    const applyChartRefresh = (chartRefreshEvent: ChartRefreshUpdate) => {
      if (!seriesRef.current) return;
      if (
        !hasPaintedRef.current ||
        loadingRef.current ||
        chartRefreshEvent.timeframe !== timeframeRef.current
      ) {
        return;
      }

      for (const c of chartRefreshEvent.historical.candles) {
        if (!c.time) continue;
        const bar: CandlestickData = {
          time: c.time as UTCTimestamp,
          open: c.open ?? c.close,
          high: c.high ?? c.close,
          low: c.low ?? c.close,
          close: c.close,
        };
        try {
          seriesRef.current.update(bar);
        } catch (e) {
          console.error("Chart refresh update failed", e);
        }
        if (c.display_time && c.display_date) {
          const idx = tickIndexRef.current.findIndex((t) => t.time === c.time);
          const entry = {
            time: c.time,
            label: { time: c.display_time, date: c.display_date },
          };
          if (idx >= 0) {
            tickIndexRef.current[idx] = entry;
          } else {
            tickIndexRef.current.push(entry);
          }
        }
      }
      tickIndexRef.current.sort((a, b) => a.time - b.time);
      historicalLastTimeRef.current = chartRefreshEvent.historical_last_time;

      const live = chartRefreshEvent.live?.candle;
      if (live) {
        const liveTime = (live.chart_time ?? live.time) as number | undefined;
        if (
          liveTime !== undefined &&
          liveTime > chartRefreshEvent.historical_last_time &&
          live.open !== undefined &&
          live.high !== undefined &&
          live.low !== undefined
        ) {
          const liveBar: CandlestickData = {
            time: liveTime as UTCTimestamp,
            open: live.open,
            high: live.high,
            low: live.low,
            close: live.close,
          };
          try {
            seriesRef.current.update(liveBar);
            liveBarRef.current = liveBar;
            if (live.timestamp) liveTimestampRef.current = live.timestamp;
            if (live.display_time && live.display_date) {
              const idx = tickIndexRef.current.findIndex((t) => t.time === liveTime);
              const entry = {
                time: liveTime,
                label: { time: live.display_time, date: live.display_date },
              };
              if (idx >= 0) tickIndexRef.current[idx] = entry;
              else tickIndexRef.current.push(entry);
              tickIndexRef.current.sort((a, b) => a.time - b.time);
            }
          } catch (e) {
            console.error("Chart refresh live update failed", e);
          }
        }
      }

      if (chartRef.current) applyTimeFormatters(chartRef.current);
    };

    const applyChartCandle = (chartCandleEvent: ChartCandleUpdate) => {
      if (!seriesRef.current) return;
      if (
        !hasPaintedRef.current ||
        loadingRef.current ||
        chartCandleEvent.timeframe !== timeframeRef.current
      ) {
        return;
      }

      const c = chartCandleEvent.candle;
      if (c.time === undefined) return;
      const bar: CandlestickData = {
        time: c.time as UTCTimestamp,
        open: c.open ?? c.close,
        high: c.high ?? c.close,
        low: c.low ?? c.close,
        close: c.close,
      };

      const completedTime = c.time as number;
      historicalLastTimeRef.current = Math.max(
        historicalLastTimeRef.current,
        completedTime
      );

      const liveTime = liveBarRef.current
        ? (liveBarRef.current.time as number)
        : null;
      if (liveTime === null || liveTime <= completedTime) {
        liveBarRef.current = null;
        liveTimestampRef.current = null;
      }

      try {
        seriesRef.current.update(bar);
      } catch (e) {
        console.error("Chart candle update failed", e);
        return;
      }

      const displayTime = c.display_time;
      const displayDate = c.display_date;
      if (displayTime && displayDate && c.time !== undefined) {
        const barTime = c.time;
        tickIndexRef.current = tickIndexRef.current
          .map((t) =>
            t.time === barTime
              ? { time: barTime, label: { time: displayTime, date: displayDate } }
              : t
          )
          .sort((a, b) => a.time - b.time);
      }
      if (chartRef.current) applyTimeFormatters(chartRef.current);
    };

    return useMarketStore.subscribe((state, prev) => {
      if (state.chartRefreshSeq !== prev.chartRefreshSeq && state.chartRefresh) {
        applyChartRefresh(state.chartRefresh);
      }
      if (state.chartCandle !== prev.chartCandle && state.chartCandle) {
        applyChartCandle(state.chartCandle);
        useMarketStore.getState().setChartCandle(null);
      }
    });
  }, [applyTimeFormatters]);

  const handleTimeframeChange = useCallback((tf: ChartTimeframe) => {
    setTimeframe(tf);
    storeTimeframe(tf);
  }, []);

  const historical = data?.historical.candles ?? [];
  const liveCandle = data?.live.candle ?? null;
  const hasCandles = historical.length > 0 || liveCandle !== null;

  return (
    <div className={isFullscreen ? "bg-background min-h-screen" : "p-6 space-y-4"}>
      <Card className={isFullscreen ? "border-0 rounded-none bg-background h-screen flex flex-col" : ""}>
        <ChartToolbar
          timeframe={timeframe}
          onTimeframeChange={handleTimeframeChange}
          selectDisabled={loading}
          showMockBadge={data?.source === "mock"}
          isFullscreen={isFullscreen}
          onToggleFullscreen={toggleFullscreen}
        />

        <CardContent className={`p-0 flex flex-col flex-1 min-h-0 ${isFullscreen ? "h-full" : ""}`}>
          <div
            ref={chartShellRef}
            className={`flex flex-col flex-1 min-h-0 ${
              isFullscreen ? "h-full p-3 bg-background" : "px-4 pb-4 pt-2"
            }`}
          >
            <div className="relative flex-1 min-h-0 w-full">
              {loading && (
                <div className="absolute inset-0 flex items-center justify-center bg-card/80 z-10 rounded-md">
                  <span className="text-muted-foreground text-sm">Loading {timeframe} chart…</span>
                </div>
              )}
              {error && (
                <div className="absolute inset-0 flex items-center justify-center bg-card/80 z-10 rounded-md">
                  <span className="text-destructive text-sm">Failed to load chart</span>
                </div>
              )}
              {!loading && !hasCandles && (
                <div className="absolute inset-0 flex items-center justify-center z-10 pointer-events-none">
                  <span className="text-muted-foreground text-sm">No candle data</span>
                </div>
              )}
              <div
                ref={hoverTooltipRef}
                className="absolute top-2 left-1/2 -translate-x-1/2 z-20 pointer-events-none"
                style={{ display: "none" }}
              >
                <div className="rounded-md border border-border bg-card/95 backdrop-blur-sm px-3 py-1.5 text-xs font-mono shadow-sm flex items-center gap-3 flex-wrap justify-center">
                  <span
                    ref={hoverLabelRef}
                    className="text-muted-foreground font-sans"
                  />
                  <span>
                    O <span ref={hoverOpenRef} className="text-foreground" />
                  </span>
                  <span>
                    H <span ref={hoverHighRef} className="text-foreground" />
                  </span>
                  <span>
                    L <span ref={hoverLowRef} className="text-foreground" />
                  </span>
                  <span>
                    C <span ref={hoverCloseRef} className="text-foreground" />
                  </span>
                </div>
              </div>
              <div
                ref={liveBadgeRef}
                className="absolute z-20 pointer-events-none -translate-y-1/2"
                style={{ display: "none", right: 1 }}
                title="Live price · time until candle close"
              >
                <div
                  ref={liveBadgeInnerRef}
                  className="min-w-[4.75rem] overflow-hidden rounded-md text-white shadow-[0_1px_3px_rgba(0,0,0,0.45),0_0_0_1px_rgba(0,0,0,0.25)]"
                >
                  <div
                    ref={liveBadgePriceRef}
                    className="px-2 pt-1.5 pb-1 text-center text-[12px] font-mono font-bold tabular-nums leading-none tracking-tight"
                  />
                  <div
                    ref={liveBadgeCountdownRef}
                    className="border-t border-white/40 bg-black/25 px-2 py-1 text-center text-[12px] font-mono font-bold tabular-nums leading-none tracking-wide"
                  />
                </div>
              </div>
              <div
                ref={chartContainerRef}
                className="w-full h-full"
                style={isFullscreen ? undefined : { minHeight: CHART_HEIGHT, height: CHART_HEIGHT }}
              />
              <ChartBreakoutLines
                timeframe={timeframe}
                chart={chartReady ? chartRef.current : null}
                chartReady={chartReady}
              />
              <ChartSupportResistanceLines
                chart={chartReady ? chartRef.current : null}
                series={chartReady ? seriesRef.current : null}
                chartReady={chartReady}
                paintEpoch={paintEpoch}
              />
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
});
