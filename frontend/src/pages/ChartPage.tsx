import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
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
import { Maximize2, Minimize2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ChartBreakoutLines } from "@/components/chart/ChartBreakoutLines";
import { ChartSupportResistanceLines } from "@/components/chart/ChartSupportResistanceLines";
import { CANDLE_UP_COLOR, getChartTheme } from "@/lib/chartTheme";
import { useThemeStore } from "@/stores/themeStore";
import {
  useMarketStore,
  lookupOptionLtp,
  setChartTickListener,
  type ChartCandleUpdate,
} from "@/stores/marketStore";
import { formatNumber } from "@/lib/utils";
import { SymbolLtp } from "@/components/ui/SymbolLtp";

const CHART_TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m"] as const;
type ChartTimeframe = (typeof CHART_TIMEFRAMES)[number];
const DEFAULT_TIMEFRAME: ChartTimeframe = "3m";
const CHART_TF_STORAGE_KEY = "trade-chart-timeframe";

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

interface HistoricalResponse {
  timeframe: string;
  market_open: boolean;
  source: string;
  paper_trading: boolean;
  sessions: { date: string; role: string }[];
  boundary_index: number;
  historical_last_time: number;
  candles: CandleRow[];
}

interface LiveResponse {
  timeframe: string;
  market_open: boolean;
  source: string;
  historical_last_time: number;
  candle: CandleRow | null;
}

interface ChartLoadResponse {
  timeframe: string;
  market_open: boolean;
  source: string;
  paper_trading: boolean;
  sessions: { date: string; role: string }[];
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

/** Zoom to today's session; user can scroll left to see the previous day. */
function focusTodaySession(
  chart: IChartApi,
  boundaryIndex: number,
  historicalCount: number,
  hasLive: boolean
) {
  const startIdx = boundaryIndex > 0 ? boundaryIndex : 0;
  const endIdx = historicalCount - 1 + (hasLive ? 1 : 0);
  if (historicalCount === 0) return;

  if (endIdx < startIdx) {
    chart.timeScale().fitContent();
    return;
  }

  chart.timeScale().setVisibleLogicalRange({
    from: startIdx,
    to: endIdx + 1,
  });
}

export function ChartPage() {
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
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [hoverOhlc, setHoverOhlc] = useState<HoverOhlc | null>(null);
  const [data, setData] = useState<ChartLoadResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const setChartCandle = useMarketStore((s) => s.setChartCandle);
  const chartCandleEvent = useMarketStore((s) => s.chartCandle);
  const chartRefreshEvent = useMarketStore((s) => s.chartRefresh);
  const chartRefreshSeq = useMarketStore((s) => s.chartRefreshSeq);
  const theme = useThemeStore((s) => s.theme);
  const resetChartLive = useMarketStore((s) => s.resetChartLive);
  const niftyPrice = useMarketStore((s) => s.niftyPrice);
  const cePremium = useMarketStore((s) => s.cePremium);
  const pePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const ceSymbol = useMarketStore((s) => s.ceSymbol);
  const peSymbol = useMarketStore((s) => s.peSymbol);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  useMarketStore((s) => s.ltpTickSeq);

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

      try {
        seriesRef.current.setData(bars);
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
          focusTodaySession(
            chartRef.current,
            boundary,
            bars.length,
            liveBar !== null
          );
          focusTodayOnPaintRef.current = false;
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

      const [histRes, liveRes] = await Promise.all([
        fetch(`/api/v1/market/candles?symbol=NIFTY&timeframe=${timeframe}`),
        fetch(`/api/v1/market/candles/live?symbol=NIFTY&timeframe=${timeframe}`),
      ]);
      if (!histRes.ok || !liveRes.ok) throw new Error("Failed to load chart");

      const historical = (await histRes.json()) as HistoricalResponse;
      const livePayload = (await liveRes.json()) as LiveResponse;
      if (historical.candles.length === 0 && !livePayload.candle) {
        throw new Error("No candle data");
      }

      const json: ChartLoadResponse = {
        timeframe: historical.timeframe,
        market_open: historical.market_open,
        source: historical.source,
        paper_trading: historical.paper_trading,
        sessions: historical.sessions,
        boundary_index: historical.boundary_index,
        historical_last_time: historical.historical_last_time,
        historical: { candles: historical.candles },
        live: { candle: livePayload.candle },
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
        setHoverOhlc(null);
        return;
      }
      const bar = param.seriesData.get(series);
      if (!bar || typeof bar !== "object" || !("open" in bar)) {
        setHoverOhlc(null);
        return;
      }
      const candle = bar as CandlestickData;
      const tick = resolveLabel(param.time as number, tickIndexRef.current);
      setHoverOhlc({
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close,
        label: tick.time ? `${tick.date} ${tick.time}` : "",
      });
    };

    chart.subscribeCrosshairMove(onCrosshairMove);
    return () => chart.unsubscribeCrosshairMove(onCrosshairMove);
  }, [chartReady]);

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
      if (!seriesRef.current || !hasPaintedRef.current || loading) return;
      if (update.timeframe !== timeframe) return;

      const c = update.candle;
      const histLast = c.historical_last_time ?? historicalLastTimeRef.current;
      const chartTime = (c.chart_time ?? c.time) as number | undefined;
      const isLiveTick =
        chartTime !== undefined &&
        c.open !== undefined &&
        c.high !== undefined &&
        c.low !== undefined;
      const isNewBucket =
        Boolean(c.is_new) ||
        (c.timestamp !== undefined &&
          liveTimestampRef.current !== null &&
          c.timestamp !== liveTimestampRef.current);

      let bar: CandlestickData;

      if (isLiveTick && liveBarRef.current && !isNewBucket) {
        bar = {
          time: liveBarRef.current.time,
          open: c.open!,
          high: c.high!,
          low: c.low!,
          close: c.close,
        };
      } else {
        if (!chartTime || chartTime <= histLast) return;

        bar = {
          time: chartTime as UTCTimestamp,
          open: c.open ?? c.close,
          high: c.high ?? c.close,
          low: c.low ?? c.close,
          close: c.close,
        };

        if (isNewBucket && liveBarRef.current) {
          historicalLastTimeRef.current = liveBarRef.current.time as number;
        }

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
      }

      if (c.timestamp) {
        liveTimestampRef.current = c.timestamp;
      }

      liveBarRef.current = bar;
      try {
        seriesRef.current.update(bar);
      } catch (e) {
        console.error("Chart tick update failed", e);
        return;
      }

    },
    [loading, timeframe, applyTimeFormatters]
  );

  useEffect(() => {
    setChartTickListener(applyLiveTick);
    return () => setChartTickListener(null);
  }, [applyLiveTick]);

  useEffect(() => {
    if (!chartRefreshEvent || !seriesRef.current || chartRefreshSeq === 0) return;
    if (!hasPaintedRef.current || loading || chartRefreshEvent.timeframe !== timeframe) return;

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
    if (chartRef.current) applyTimeFormatters(chartRef.current);
  }, [chartRefreshEvent, chartRefreshSeq, loading, timeframe, applyTimeFormatters]);

  useEffect(() => {
    if (!chartCandleEvent || !seriesRef.current) return;
    if (!hasPaintedRef.current || loading || chartCandleEvent.timeframe !== timeframe) return;

    const c = chartCandleEvent.candle;
    if (c.time === undefined) return;
    const bar: CandlestickData = {
      time: c.time as UTCTimestamp,
      open: c.open ?? c.close,
      high: c.high ?? c.close,
      low: c.low ?? c.close,
      close: c.close,
    };

    historicalLastTimeRef.current =
      c.historical_last_time ?? (c.time as number);
    liveBarRef.current = null;
    liveTimestampRef.current = null;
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

    setChartCandle(null);
  }, [chartCandleEvent, loading, timeframe, setChartCandle, applyTimeFormatters]);

  const historical = data?.historical.candles ?? [];
  const liveCandle = data?.live.candle ?? null;
  const hasCandles = historical.length > 0 || liveCandle !== null;

  const ceLtp =
    lookupOptionLtp(ceInstrumentKey ?? "", optionLtps) ?? cePremium ?? null;
  const peLtp =
    lookupOptionLtp(peInstrumentKey ?? "", optionLtps) ?? pePremium ?? null;

  return (
    <div className={isFullscreen ? "bg-background min-h-screen" : "p-6 space-y-4"}>
      <Card className={isFullscreen ? "border-0 rounded-none bg-background h-screen flex flex-col" : ""}>
        <div
          className={`flex items-center justify-between gap-3 shrink-0 border-b border-border ${
            isFullscreen ? "px-3 py-2" : "px-4 py-2"
          }`}
        >
          <div className="flex items-center gap-2 flex-wrap min-w-0">
            <span className="font-semibold text-sm text-foreground">
              NIFTY {niftyPrice > 0 ? formatNumber(niftyPrice) : ""}
            </span>
            <span className="text-xs text-green-500 font-medium min-w-0 max-w-[40%]">
              <SymbolLtp
                symbol={ceSymbol ?? "CE"}
                ltp={ceLtp}
                symbolClassName="text-green-500"
                ltpClassName="text-green-500"
              />
            </span>
            <span className="text-xs text-red-400 font-medium min-w-0 max-w-[40%]">
              <SymbolLtp
                symbol={peSymbol ?? "PE"}
                ltp={peLtp}
                symbolClassName="text-red-400"
                ltpClassName="text-red-400"
              />
            </span>
            <select
              value={timeframe}
              disabled={loading}
              onChange={(e) => {
                const tf = e.target.value as ChartTimeframe;
                setTimeframe(tf);
                storeTimeframe(tf);
              }}
              className="h-8 rounded-md border border-border bg-background px-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              aria-label="Chart timeframe"
            >
              {CHART_TIMEFRAMES.map((tf) => (
                <option key={tf} value={tf}>
                  {tf}
                </option>
              ))}
            </select>
            {data?.source === "mock" && (
              <Link to="/login">
                <Badge variant="warning" className="cursor-pointer hover:opacity-90">
                  No token — connect Upstox
                </Badge>
              </Link>
            )}
          </div>
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            onClick={toggleFullscreen}
            title={isFullscreen ? "Exit fullscreen" : "Fullscreen"}
          >
            {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
          </Button>
        </div>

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
              {hoverOhlc && (
                <div className="absolute top-2 left-1/2 -translate-x-1/2 z-20 pointer-events-none">
                  <div className="rounded-md border border-border bg-card/95 backdrop-blur-sm px-3 py-1.5 text-xs font-mono shadow-sm flex items-center gap-3 flex-wrap justify-center">
                    {hoverOhlc.label && (
                      <span className="text-muted-foreground font-sans">{hoverOhlc.label}</span>
                    )}
                    <span>
                      O <span className="text-foreground">{hoverOhlc.open.toLocaleString("en-IN")}</span>
                    </span>
                    <span>
                      H <span className="text-foreground">{hoverOhlc.high.toLocaleString("en-IN")}</span>
                    </span>
                    <span>
                      L <span className="text-foreground">{hoverOhlc.low.toLocaleString("en-IN")}</span>
                    </span>
                    <span>
                      C <span className="text-foreground">{hoverOhlc.close.toLocaleString("en-IN")}</span>
                    </span>
                  </div>
                </div>
              )}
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
              />
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
