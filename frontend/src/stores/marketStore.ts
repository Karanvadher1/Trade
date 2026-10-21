import { create } from "zustand";
import type { AlertPayload } from "@/types";
import { normalizeInstrumentKey } from "@/lib/instrumentKey";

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
  chartRefresh: ChartRefreshUpdate | null;
  tradeSetupSeq: number;
  chartRefreshSeq: number;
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
  /** One store write per NIFTY tick — single ``ltpTickSeq`` bump. */
  applyNiftyTick: (patch: {
    nifty?: number;
    optionLtps?: Record<string, number>;
    cePremium?: number | null;
    pePremium?: number | null;
    ceInstrumentKey?: string | null;
    peInstrumentKey?: string | null;
    ceStrike?: number | null;
    peStrike?: number | null;
    ceSymbol?: string | null;
    peSymbol?: string | null;
    source?: "websocket" | "rest";
  }) => void;
  setActiveAlert: (alert: AlertPayload | null) => void;
  setHighlightedActionId: (id: string | null) => void;
  setChartCandle: (update: ChartCandleUpdate | null) => void;
  setChartRefresh: (update: ChartRefreshUpdate) => void;
  /** Bump seq so chart overlays refetch. */
  notifyTradeSetup: () => void;
  resetChartLive: () => void;
}

export type ChartTickListener = (update: ChartCandleUpdate) => void;

let chartTickListener: ChartTickListener | null = null;

/** Direct chart updates on every WS tick (bypasses React render batching). */
export function setChartTickListener(listener: ChartTickListener | null) {
  chartTickListener = listener;
}

export function notifyChartTick(update: ChartCandleUpdate) {
  chartTickListener?.(update);
}

export function lookupOptionLtp(
  instrumentKey: string,
  optionLtps: Record<string, number>
): number | null {
  const target = normalizeInstrumentKey(instrumentKey);
  if (optionLtps[target] != null) return optionLtps[target];
  for (const [key, ltp] of Object.entries(optionLtps)) {
    if (normalizeInstrumentKey(key) === target) return ltp;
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
  chartRefresh: null,
  tradeSetupSeq: 0,
  chartRefreshSeq: 0,
  ltpTickSeq: 0,
  highlightedActionId: null,
  setNiftyPrice: (price, source) =>
    set((s) => {
      const tickSource = source ?? s.tickSource;
      if (price === s.niftyPrice && tickSource === s.tickSource) return s;
      return {
        niftyPrice: price,
        tickSource,
        lastUpdate: new Date().toISOString(),
        ltpTickSeq: Date.now(),
      };
    }),
  setOptionPremiums: (ce, pe, keys) =>
    set((s) => {
      const ceKeyChanged =
        keys?.ceInstrumentKey != null && keys.ceInstrumentKey !== s.ceInstrumentKey;
      const peKeyChanged =
        keys?.peInstrumentKey != null && keys.peInstrumentKey !== s.peInstrumentKey;
      const cePremium =
        ce !== null && ce !== undefined ? ce : ceKeyChanged ? null : s.cePremium;
      const pePremium =
        pe !== null && pe !== undefined ? pe : peKeyChanged ? null : s.pePremium;
      const ceInstrumentKey = keys?.ceInstrumentKey ?? s.ceInstrumentKey;
      const peInstrumentKey = keys?.peInstrumentKey ?? s.peInstrumentKey;
      const ceStrike = keys?.ceStrike ?? s.ceStrike;
      const peStrike = keys?.peStrike ?? s.peStrike;
      const ceSymbol = keys?.ceSymbol ?? s.ceSymbol;
      const peSymbol = keys?.peSymbol ?? s.peSymbol;
      const tickSource = keys?.source ?? s.tickSource;
      if (
        cePremium === s.cePremium &&
        pePremium === s.pePremium &&
        ceInstrumentKey === s.ceInstrumentKey &&
        peInstrumentKey === s.peInstrumentKey &&
        ceStrike === s.ceStrike &&
        peStrike === s.peStrike &&
        ceSymbol === s.ceSymbol &&
        peSymbol === s.peSymbol &&
        tickSource === s.tickSource
      ) {
        return s;
      }
      return {
        cePremium,
        pePremium,
        ceInstrumentKey,
        peInstrumentKey,
        ceStrike,
        peStrike,
        ceSymbol,
        peSymbol,
        tickSource,
        lastUpdate: new Date().toISOString(),
        ltpTickSeq: Date.now(),
      };
    }),
  mergeOptionLtps: (ltps) =>
    set((s) => {
      let changed = false;
      const next = { ...s.optionLtps };
      for (const [key, value] of Object.entries(ltps)) {
        if (next[key] !== value) {
          next[key] = value;
          changed = true;
        }
      }
      if (!changed) return s;
      return {
        optionLtps: next,
        lastUpdate: new Date().toISOString(),
        ltpTickSeq: Date.now(),
      };
    }),
  applyNiftyTick: (patch) =>
    set((s) => {
      let optionLtps = s.optionLtps;
      let ltpsChanged = false;
      if (patch.optionLtps && Object.keys(patch.optionLtps).length > 0) {
        const next = { ...s.optionLtps };
        for (const [key, value] of Object.entries(patch.optionLtps)) {
          if (next[key] !== value) {
            next[key] = value;
            ltpsChanged = true;
          }
        }
        if (ltpsChanged) optionLtps = next;
      }

      const ceKey =
        patch.ceInstrumentKey !== undefined
          ? patch.ceInstrumentKey
          : s.ceInstrumentKey;
      const peKey =
        patch.peInstrumentKey !== undefined
          ? patch.peInstrumentKey
          : s.peInstrumentKey;
      const ceKeyChanged =
        patch.ceInstrumentKey != null && patch.ceInstrumentKey !== s.ceInstrumentKey;
      const peKeyChanged =
        patch.peInstrumentKey != null && patch.peInstrumentKey !== s.peInstrumentKey;

      let cePremium = s.cePremium;
      if (patch.cePremium !== undefined) {
        cePremium =
          patch.cePremium !== null
            ? patch.cePremium
            : ceKeyChanged
              ? null
              : s.cePremium;
      }
      let pePremium = s.pePremium;
      if (patch.pePremium !== undefined) {
        pePremium =
          patch.pePremium !== null
            ? patch.pePremium
            : peKeyChanged
              ? null
              : s.pePremium;
      }

      const niftyPrice =
        patch.nifty !== undefined && Number.isFinite(patch.nifty)
          ? patch.nifty
          : s.niftyPrice;
      const ceStrike =
        patch.ceStrike !== undefined ? patch.ceStrike : s.ceStrike;
      const peStrike =
        patch.peStrike !== undefined ? patch.peStrike : s.peStrike;
      const ceSymbol =
        patch.ceSymbol !== undefined ? patch.ceSymbol : s.ceSymbol;
      const peSymbol =
        patch.peSymbol !== undefined ? patch.peSymbol : s.peSymbol;
      const tickSource = patch.source ?? s.tickSource;

      const unchanged =
        niftyPrice === s.niftyPrice &&
        cePremium === s.cePremium &&
        pePremium === s.pePremium &&
        ceKey === s.ceInstrumentKey &&
        peKey === s.peInstrumentKey &&
        ceStrike === s.ceStrike &&
        peStrike === s.peStrike &&
        ceSymbol === s.ceSymbol &&
        peSymbol === s.peSymbol &&
        tickSource === s.tickSource &&
        !ltpsChanged;
      if (unchanged) return s;

      return {
        niftyPrice,
        cePremium,
        pePremium,
        ceInstrumentKey: ceKey,
        peInstrumentKey: peKey,
        ceStrike,
        peStrike,
        ceSymbol,
        peSymbol,
        optionLtps,
        tickSource,
        lastUpdate: new Date().toISOString(),
        ltpTickSeq: Date.now(),
      };
    }),
  setActiveAlert: (alert) => set({ activeAlert: alert }),
  setHighlightedActionId: (id) => set({ highlightedActionId: id }),
  setChartCandle: (update) => set({ chartCandle: update }),
  setChartRefresh: (update) =>
    set((s) => ({ chartRefresh: update, chartRefreshSeq: s.chartRefreshSeq + 1 })),
  notifyTradeSetup: () =>
    set((s) => ({ tradeSetupSeq: s.tradeSetupSeq + 1 })),
  resetChartLive: () =>
    set({
      chartCandle: null,
      chartRefresh: null,
      chartRefreshSeq: 0,
    }),
}));
