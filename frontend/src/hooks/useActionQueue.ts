import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { resolveExecutionLtp, type LiveOptionLtps } from "@/lib/optionLtp";
import {
  dedupeSetupsByDirection,
  dedupeSignalsByDirection,
  defaultSellTarget,
  findSignalForSetup,
  formatBreakoutTime,
  hasBlockingBuyForSetup,
  isConfirmedSetup,
  isHistoryTrade,
  isPendingTrade,
  isOpenLongPosition,
  heldLongQuantity,
  sellableQuantity,
  pendingLeg,
  breakoutTimeIso,
} from "@/lib/tradeUtils";
import { useMarketStore } from "@/stores/marketStore";
import type {
  ChartOverlay,
  MarketOverview,
  PositionItem,
  TradeExecution,
} from "@/types";
import type {
  ActionItem,
  BrokerPositionActionItem,
  InPositionActionItem,
  PendingOrderActionItem,
  SignalActionItem,
  TodayStats,
} from "@/types/actionQueue";
import { TRADING_STALE_TIME } from "@/lib/tradingPoll";

function normKey(key: string): string {
  return key.replace(/:/g, "|").trim();
}

function unrealizedPnl(
  entry: number | null | undefined,
  ltp: number | null,
  qty: number
): number | null {
  if (entry == null || ltp == null || qty <= 0) return null;
  return (ltp - entry) * qty;
}

function buildConfirmRows(overlay: ChartOverlay | undefined) {
  if (!overlay) return [];
  const tradeTf = overlay.timeframe;
  const confirmedSetups = dedupeSetupsByDirection(
    overlay.setups.filter(
      (s) => s.symbol === "NIFTY" && isConfirmedSetup(s) && s.timeframe === tradeTf
    )
  );
  const activeSignals = dedupeSignalsByDirection(
    overlay.signals.filter(
      (s) => s.timeframe === tradeTf && ["ACTIVE", "active"].includes(s.status)
    )
  );

  const rows: {
    key: string;
    setup: (typeof confirmedSetups)[0];
    signal?: (typeof activeSignals)[0];
  }[] = [];

  for (const setup of confirmedSetups) {
    rows.push({
      key: `${setup.direction}-${setup.timeframe}-${setup.id}`,
      setup,
      signal: findSignalForSetup(setup, overlay.signals),
    });
  }

  for (const signal of activeSignals) {
    if (rows.some((r) => r.setup.direction === signal.direction)) continue;
    rows.push({
      key: `signal-${signal.id}`,
      setup: {
        id: signal.id,
        direction: signal.direction,
        asset_type: "NIFTY",
        symbol: "NIFTY",
        timeframe: signal.timeframe,
        setup_high: signal.breakout_price ?? signal.nifty_value,
        setup_low: signal.breakout_price ?? signal.nifty_value,
        breakout_price: signal.breakout_price ?? signal.nifty_value,
        status: "confirmed",
        detected_at: signal.triggered_at,
        confirmed_at: signal.triggered_at,
      },
      signal,
    });
  }

  return rows.sort((a, b) => {
    const aTs = a.signal?.triggered_at ?? a.setup.confirmed_at ?? a.setup.detected_at;
    const bTs = b.signal?.triggered_at ?? b.setup.confirmed_at ?? b.setup.detected_at;
    return parseUtc(bTs) - parseUtc(aTs);
  });
}

function rowRecency(row: {
  setup: { confirmed_at?: string | null; detected_at: string; breakout_at?: string | null };
  signal?: { triggered_at: string };
}): number {
  return parseUtc(
    breakoutTimeIso(row) ?? row.signal?.triggered_at ?? row.setup.confirmed_at ?? row.setup.detected_at
  );
}

function latestSignalRow(
  overlay: ChartOverlay | undefined,
  executions: TradeExecution[]
) {
  const candidates = buildConfirmRows(overlay).filter(
    (row) => !hasBlockingBuyForSetup(executions, row)
  );
  if (candidates.length === 0) return null;
  return candidates.reduce((latest, row) =>
    rowRecency(row) > rowRecency(latest) ? row : latest
  );
}

function parseUtc(iso?: string | null): number {
  if (!iso) return 0;
  return new Date(iso).getTime();
}

function previewPremium(
  direction: string,
  market: MarketOverview | undefined,
  ltpCtx: LiveOptionLtps
): number | null {
  if (direction === "CE") {
    return ltpCtx.cePremium ?? market?.ce_option.premium ?? null;
  }
  return ltpCtx.pePremium ?? market?.pe_option.premium ?? null;
}

function previewSymbol(direction: string, market: MarketOverview | undefined): string {
  if (direction === "CE") {
    return market?.ce_option.option_symbol ?? direction;
  }
  return market?.pe_option.option_symbol ?? direction;
}

function strikeForDirection(
  direction: string,
  market: MarketOverview | undefined,
  liveStrikes: { ceStrike: number | null; peStrike: number | null },
  niftySpot: number
): number | null {
  if (direction === "CE") {
    return (
      market?.ce_option.strike_price ??
      liveStrikes.ceStrike ??
      (niftySpot > 0 ? computeItmStrike(niftySpot, "CE") : null)
    );
  }
  if (direction === "PE") {
    return (
      market?.pe_option.strike_price ??
      liveStrikes.peStrike ??
      (niftySpot > 0 ? computeItmStrike(niftySpot, "PE") : null)
    );
  }
  return null;
}

function computeItmStrike(nifty: number, direction: string, depth = 1): number {
  const interval = 50;
  if (direction === "CE") {
    const base = Math.floor(nifty / interval) * interval;
    return base - depth * interval;
  }
  let base = Math.ceil(nifty / interval) * interval;
  if (base <= nifty) base += interval;
  return base + (depth - 1) * interval;
}

function hasOpenTradeExposure(
  executions: TradeExecution[],
  positions: PositionItem[]
): boolean {
  if (executions.some(isOpenLongPosition)) return true;
  if (executions.some(isPendingTrade)) return true;
  return positions.some((p) => p.quantity > 0);
}

export function buildActionItems(
  overlay: ChartOverlay | undefined,
  executions: TradeExecution[],
  positions: PositionItem[],
  market: MarketOverview | undefined,
  ltpCtx: LiveOptionLtps,
  targetPoints: number,
  liveStrikes: { ceStrike: number | null; peStrike: number | null } = {
    ceStrike: null,
    peStrike: null,
  },
  niftySpot = 0
): ActionItem[] {
  const items: ActionItem[] = [];
  const claimedExecutionIds = new Set<string>();
  const tradeTf = overlay?.timeframe ?? "3m";

  const signalRow =
    !hasOpenTradeExposure(executions, positions)
      ? latestSignalRow(overlay, executions)
      : null;

  if (signalRow) {
    const signal = signalRow.signal;
    const isSetupOnly = !signal;
    const entry =
      signal?.entry_price ?? previewPremium(signalRow.setup.direction, market, ltpCtx) ?? 0;
    const ltp = previewPremium(signalRow.setup.direction, market, ltpCtx);
    const breakout = formatBreakoutTime(signalRow);
    const strikePrice = strikeForDirection(
      signalRow.setup.direction,
      market,
      liveStrikes,
      niftySpot
    );
    const optionSymbol =
      signal?.option_symbol ?? previewSymbol(signalRow.setup.direction, market);

    items.push({
      id: `signal-${signalRow.key}`,
      priority: 1,
      type: "signal",
      direction: signalRow.setup.direction,
      optionSymbol,
      timeframe: tradeTf,
      signalId: signal?.id,
      isSetupOnly,
      strikePrice,
      setup: signalRow.setup,
      signal,
      entryPrice: entry,
      currentLtp: ltp,
      breakoutLabel: breakout.label,
      breakoutTitle: breakout.title,
    } satisfies SignalActionItem);
  }

  for (const e of executions) {
    if (!isOpenLongPosition(e)) continue;
    const execId = e.id.endsWith(":sell") ? (e.parent_execution_id ?? e.id) : e.id;
    if (claimedExecutionIds.has(execId)) continue;
    claimedExecutionIds.add(execId);
    const entry = e.entry_price ?? e.price ?? 0;
    const ltp = resolveExecutionLtp(e, ltpCtx, market);
    const qty = heldLongQuantity(e);
    if (qty <= 0) continue;
    items.push({
      id: `position-${execId}`,
      priority: 2,
      type: "in_position",
      direction: e.direction ?? "—",
      optionSymbol: e.option_symbol ?? e.instrument_key,
      timeframe: tradeTf,
      execution: e,
      executionId: execId,
      entryPrice: entry,
      currentLtp: ltp,
      quantity: qty,
      unrealizedPnl: unrealizedPnl(entry, ltp, qty),
      suggestedTarget: defaultSellTarget(entry, targetPoints),
    } satisfies InPositionActionItem);
  }

  for (const e of executions.filter(isPendingTrade)) {
    const execId = e.id.endsWith(":sell") ? (e.parent_execution_id ?? e.id) : e.id;
    const leg = pendingLeg(e);
    items.push({
      id: `pending-${e.id}`,
      priority: 3,
      type: "pending_order",
      direction: e.direction ?? "—",
      optionSymbol: e.option_symbol ?? e.instrument_key,
      timeframe: tradeTf,
      execution: e,
      executionId: execId,
      leg,
      limitPrice:
        leg === "sell" &&
        (e.exit_role === "sl" || e.price_type === "sl")
          ? (e.trigger_price ?? e.price ?? e.target_price ?? null)
          : (e.target_price ?? e.price ?? e.trigger_price ?? null),
      currentLtp: resolveExecutionLtp(e, ltpCtx, market),
      quantity: e.quantity,
    } satisfies PendingOrderActionItem);
  }

  const queuedPositionIds = new Set(
    items
      .filter((i): i is InPositionActionItem => i.type === "in_position")
      .map((i) => i.executionId)
  );

  for (const pos of positions) {
    if (!pos.execution_id || pos.quantity <= 0) continue;
    if (queuedPositionIds.has(pos.execution_id)) continue;
    if (items.some((i) => i.type === "pending_order" && i.executionId === pos.execution_id)) {
      continue;
    }
    const entry = pos.average_price ?? null;
    const ltp =
      pos.current_ltp ??
      resolveExecutionLtp(
        {
          direction: pos.direction ?? undefined,
          instrument_key: pos.instrument_key,
          current_ltp: pos.current_ltp,
        },
        ltpCtx,
        market
      );
    items.push({
      id: `broker-${normKey(pos.instrument_key)}`,
      priority: 4,
      type: "broker_position",
      direction: pos.direction ?? "—",
      optionSymbol: pos.option_symbol ?? pos.trading_symbol,
      timeframe: tradeTf,
      position: pos,
      executionId: pos.execution_id,
      entryPrice: entry,
      currentLtp: ltp,
      quantity: pos.quantity,
      unrealizedPnl:
        pos.pnl ?? unrealizedPnl(entry, ltp, pos.quantity),
    } satisfies BrokerPositionActionItem);
  }

  return items.sort((a, b) => a.priority - b.priority);
}

export function buildTodayStats(executions: TradeExecution[]): TodayStats {
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const todayRows = executions.filter(
    (e) =>
      new Date(e.executed_at).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }) ===
      today
  );
  const completed = todayRows.filter((e) => e.status === "completed").length;
  const cancelled = todayRows.filter((e) => e.status === "cancelled").length;
  const pnlValues = todayRows
    .map((e) => e.pnl)
    .filter((v): v is number => v != null);
  const pnl =
    pnlValues.length > 0 ? pnlValues.reduce((a, b) => a + b, 0) : null;
  return { completed, cancelled, pnl };
}

export function useActionQueue() {
  const ltpCtx: LiveOptionLtps = {
    cePremium: useMarketStore((s) => s.cePremium),
    pePremium: useMarketStore((s) => s.pePremium),
    ceInstrumentKey: useMarketStore((s) => s.ceInstrumentKey),
    peInstrumentKey: useMarketStore((s) => s.peInstrumentKey),
    optionLtps: useMarketStore((s) => s.optionLtps),
  };
  const liveStrikes = {
    ceStrike: useMarketStore((s) => s.ceStrike),
    peStrike: useMarketStore((s) => s.peStrike),
  };
  const niftySpot = useMarketStore((s) => s.niftyPrice);
  useMarketStore((s) => s.ltpTickSeq);

  const { data: summary, isLoading } = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: api.getDashboardSummary,
    staleTime: TRADING_STALE_TIME,
    refetchOnWindowFocus: true,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (data?.market_open === false) return 30_000;
      const hasOpen = (data?.executions ?? []).some((e) => e.status === "open");
      if (hasOpen) return 6_000;
      return 12_000;
    },
  });

  const overlay = summary?.overlay ?? undefined;
  const executions = summary?.executions ?? [];
  const positions = summary?.positions ?? [];
  const targetPoints = summary?.target_points ?? overlay?.target_points ?? 10;

  const { data: marketQuery } = useQuery({
    queryKey: ["market"],
    queryFn: api.getMarketOverview,
    enabled:
      !summary?.market?.ce_option?.option_symbol ||
      (summary?.market?.ce_option?.premium ?? 0) <= 0 ||
      (summary?.market?.pe_option?.premium ?? 0) <= 0,
    staleTime: 30000,
    retry: 1,
  });

  const market = summary?.market ?? marketQuery ?? undefined;

  const actions = useMemo(
    () =>
      buildActionItems(
        overlay,
        executions,
        positions,
        market,
        ltpCtx,
        targetPoints,
        liveStrikes,
        niftySpot
      ),
    [overlay, executions, positions, market, ltpCtx, targetPoints, liveStrikes, niftySpot]
  );

  const history = useMemo(
    () => executions.filter(isHistoryTrade),
    [executions]
  );

  const todayStats = useMemo(
    () => summary?.today_stats ?? buildTodayStats(executions),
    [summary?.today_stats, executions]
  );

  const accountDay = summary?.account_day ?? null;

  return {
    actions,
    history,
    todayStats,
    accountDay,
    overlay,
    executions,
    positions,
    market,
    targetPoints,
    tradeTimeframe: summary?.timeframe ?? overlay?.timeframe ?? "3m",
    marketOpen: summary?.market_open ?? true,
    authenticated: summary?.authenticated ?? false,
    isLoading: isLoading && !summary,
    canPlaceOrders:
      (summary?.authenticated ?? false) && (summary?.market_open ?? true),
  };
}
