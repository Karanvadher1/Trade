import { create } from "zustand";
import type { AlertPayload, ChartSetupOverlay, ChartSignalOverlay } from "@/types";

export interface ChartCandlePayload {
  /** Chart axis slot (lightweight-charts time). */
  time?: number;
  chart_time?: number;
  /** DB / broker candle timestamp (identifies forming bucket). */
  timestamp?: string;
  historical_last_time?: number;
  open?: number;
  high?: number;
  low?: number;
  close: number;
  volume?: number;
  display_time?: string;
  display_date?: string;
  session?: string;
  is_live?: boolean;
  /** True when a new forming candle starts after period roll. */
  is_new?: boolean;
}

export interface ChartCandleUpdate {
  timeframe: string;
  candle: ChartCandlePayload;
}

export interface ChartRefreshUpdate {
  timeframe: string;
  historical_last_time: number;
  boundary_index: number;
  reconciled_count: number;
  historical: { candles: ChartCandlePayload[] };
  live: { candle: ChartCandlePayload | null };
}

interface MarketState {
  niftyPrice: number;
  cePremium: number | null;
  pePremium: number | null;
  ceInstrumentKey: string | null;
  peInstrumentKey: string | null;
  ceStrike: number | null;
  peStrike: number | null;
  ceSymbol: string | null;
  peSymbol: string | null;
  optionLtps: Record<string, number>;
  tickSource: "websocket" | "rest" | null;
  lastUpdate: string | null;
  activeAlert: AlertPayload | null;
  chartCandle: ChartCandleUpdate | null;
  chartTick: ChartCandleUpdate | null;
  chartRefresh: ChartRefreshUpdate | null;
  tradeSetup: ChartSetupOverlay | null;
  tradeSignal: ChartSignalOverlay | null;
  chartTickSeq: number;
  chartRefreshSeq: number;
  tradeSetupSeq: number;
  tradeSignalSeq: number;
  ltpTickSeq: number;
  highlightedActionId: string | null;
  setNiftyPrice: (price: number, source?: "websocket" | "rest") => void;
  setOptionPremiums: (
    ce: number | null,
    pe: number | null,
    keys?: {
      ceInstrumentKey?: string | null;
      peInstrumentKey?: string | null;
      ceStrike?: number | null;
      peStrike?: number | null;
      ceSymbol?: string | null;
      peSymbol?: string | null;
      source?: "websocket" | "rest";
    }
  ) => void;
  mergeOptionLtps: (ltps: Record<string, number>) => void;
  setActiveAlert: (alert: AlertPayload | null) => void;
  setHighlightedActionId: (id: string | null) => void;
  setChartCandle: (update: ChartCandleUpdate | null) => void;
  setChartTick: (update: ChartCandleUpdate) => void;
  setChartRefresh: (update: ChartRefreshUpdate) => void;
  setTradeSetup: (setup: ChartSetupOverlay) => void;
  setTradeSignal: (signal: ChartSignalOverlay) => void;
  resetChartLive: () => void;
}

export type ChartTickListener = (update: ChartCandleUpdate) => void;

export interface OptionTickUpdate {
  direction: "CE" | "PE";
  instrumentKey: string;
  premium: number;
  symbol?: string | null;
  strike?: number | null;
  source?: "websocket" | "rest";
}

export type OptionTickListener = (update: OptionTickUpdate) => void;

let chartTickListener: ChartTickListener | null = null;
let optionTickListener: OptionTickListener | null = null;

/** Direct chart updates on every WS tick (bypasses React render batching). */
export function setChartTickListener(listener: ChartTickListener | null) {
  chartTickListener = listener;
}

export function notifyChartTick(update: ChartCandleUpdate) {
  chartTickListener?.(update);
}

/** Direct CE/PE price updates on every WS option tick (bypasses React render batching). */
export function setOptionTickListener(listener: OptionTickListener | null) {
  optionTickListener = listener;
}

export function notifyOptionTick(update: OptionTickUpdate) {
  optionTickListener?.(update);
}

function normInstrumentKey(key: string): string {
  return key.replace(/:/g, "|").trim();
}

export function lookupOptionLtp(
  instrumentKey: string,
  optionLtps: Record<string, number>
): number | null {
  const target = normInstrumentKey(instrumentKey);
  if (optionLtps[target] != null) return optionLtps[target];
  for (const [key, ltp] of Object.entries(optionLtps)) {
    if (normInstrumentKey(key) === target) return ltp;
  }
  return null;
}

export const useMarketStore = create<MarketState>((set) => ({
  niftyPrice: 0,
  cePremium: null,
  pePremium: null,
  ceInstrumentKey: null,
  peInstrumentKey: null,
  ceStrike: null,
  peStrike: null,
  ceSymbol: null,
  peSymbol: null,
  optionLtps: {},
  tickSource: null,
  lastUpdate: null,
  activeAlert: null,
  chartCandle: null,
  chartTick: null,
  chartRefresh: null,
  tradeSetup: null,
  tradeSignal: null,
  chartTickSeq: 0,
  chartRefreshSeq: 0,
  tradeSetupSeq: 0,
  tradeSignalSeq: 0,
  ltpTickSeq: 0,
  highlightedActionId: null,
  setNiftyPrice: (price, source) =>
    set((s) => ({
      niftyPrice: price,
      tickSource: source ?? s.tickSource,
      lastUpdate: new Date().toISOString(),
      ltpTickSeq: Date.now(),
    })),
  setOptionPremiums: (ce, pe, keys) =>
    set((s) => {
      const ceKeyChanged =
        keys?.ceInstrumentKey != null && keys.ceInstrumentKey !== s.ceInstrumentKey;
      const peKeyChanged =
        keys?.peInstrumentKey != null && keys.peInstrumentKey !== s.peInstrumentKey;
      return {
        cePremium:
          ce !== null && ce !== undefined ? ce : ceKeyChanged ? null : s.cePremium,
        pePremium:
          pe !== null && pe !== undefined ? pe : peKeyChanged ? null : s.pePremium,
        ceInstrumentKey: keys?.ceInstrumentKey ?? s.ceInstrumentKey,
        peInstrumentKey: keys?.peInstrumentKey ?? s.peInstrumentKey,
        ceStrike: keys?.ceStrike ?? s.ceStrike,
        peStrike: keys?.peStrike ?? s.peStrike,
        ceSymbol: keys?.ceSymbol ?? s.ceSymbol,
        peSymbol: keys?.peSymbol ?? s.peSymbol,
        tickSource: keys?.source ?? s.tickSource,
        lastUpdate: new Date().toISOString(),
        ltpTickSeq: Date.now(),
      };
    }),
  mergeOptionLtps: (ltps) =>
    set((s) => ({
      optionLtps: { ...s.optionLtps, ...ltps },
      lastUpdate: new Date().toISOString(),
      ltpTickSeq: Date.now(),
    })),
  setActiveAlert: (alert) => set({ activeAlert: alert }),
  setHighlightedActionId: (id) => set({ highlightedActionId: id }),
  setChartCandle: (update) => set({ chartCandle: update }),
  setChartTick: (update) =>
    set((s) => ({ chartTick: update, chartTickSeq: s.chartTickSeq + 1 })),
  setChartRefresh: (update) =>
    set((s) => ({ chartRefresh: update, chartRefreshSeq: s.chartRefreshSeq + 1 })),
  setTradeSetup: (setup) =>
    set((s) => ({ tradeSetup: setup, tradeSetupSeq: s.tradeSetupSeq + 1 })),
  setTradeSignal: (signal) =>
    set((s) => ({ tradeSignal: signal, tradeSignalSeq: s.tradeSignalSeq + 1 })),
  resetChartLive: () =>
    set({
      chartTick: null,
      chartCandle: null,
      chartRefresh: null,
      chartTickSeq: 0,
      chartRefreshSeq: 0,
    }),
}));
