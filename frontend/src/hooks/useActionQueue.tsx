import { createContext, useContext, useMemo, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { resolveExecutionLtp, type LiveOptionLtps } from "@/lib/optionLtp";
import {
  buildClosedRoundTrips,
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
  pendingLeg,
  breakoutTimeIso,
} from "@/lib/tradeUtils";
import { normalizeInstrumentKey } from "@/lib/instrumentKey";
import { parseUtcIso } from "@/lib/utils";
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
import { isAvailableTradeDismissed } from "@/lib/dismissedTrades";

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
  // Do NOT dedupe by direction here — a newer incomplete PE must not hide an
  // older dual-ready PE/CE. Match backend latest_dual_ready_setup ordering.
  const confirmedSetups = overlay.setups.filter(
    (s) => s.symbol === "NIFTY" && isConfirmedSetup(s) && s.timeframe === tradeTf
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

function checklistDone(
  checklist: { id: string; done: boolean }[] | undefined,
  id: string
): boolean {
  return checklist?.find((c) => c.id === id)?.done === true;
}

function rowChecklist(row: {
  setup: { buy_checklist?: { id: string; done: boolean }[] };
  signal?: { buy_checklist?: { id: string; done: boolean }[] };
}): { id: string; done: boolean }[] | undefined {
  if (row.signal?.buy_checklist?.length) return row.signal.buy_checklist;
  return row.setup.buy_checklist;
}

/**
 * List Available trade when a NIFTY breakout is confirmed (same bar as chart lines).
 * Incomplete option / system-buy criteria stay visible on the card checklist;
 * Buy remains disabled until every checklist item is done.
 */
function listableBreakoutSetup(row: {
  setup: { buy_checklist?: { id: string; done: boolean }[]; setup_high?: number; setup_low?: number };
  signal?: { buy_checklist?: { id: string; done: boolean }[] };
}): boolean {
  const checklist = rowChecklist(row);
  // Chart lines require confirmed NIFTY — list once that criterion is met (or absent).
  if (
    checklist?.some((c) => c.id === "nifty_breakout") &&
    !checklistDone(checklist, "nifty_breakout")
  ) {
    return false;
  }
  const high = row.setup.setup_high;
  const low = row.setup.setup_low;
  // Reject LTP-stamped placeholders (high == low).
  if (
    high != null &&
    low != null &&
    Number.isFinite(high) &&
    Number.isFinite(low) &&
    Math.abs(high - low) < 5
  ) {
    return false;
  }
  return true;
}

function availableSignalRows(
  overlay: ChartOverlay | undefined,
  executions: TradeExecution[]
) {
  const tradeTf = overlay?.timeframe ?? "3m";
  const confirmRows = buildConfirmRows(overlay);
  const candidates = confirmRows.filter((row) => {
    if (!listableBreakoutSetup(row)) return false;
    if (hasBlockingBuyForSetup(executions, row)) return false;
    if (
      isAvailableTradeDismissed({
        id: `signal-${row.key}`,
        signalId: row.signal?.id,
        setup: row.setup,
        signal: row.signal,
        direction: row.setup.direction,
        timeframe: row.setup.timeframe || tradeTf,
        optionSymbol: row.signal?.option_symbol,
        breakoutAt:
          breakoutTimeIso(row) ??
          row.setup.confirmed_at ??
          row.setup.detected_at,
      })
    ) {
      return false;
    }
    return true;
  });
  // Prefer dual-ready (option confirmed) over a newer NIFTY-only card so the
  // listed trade matches what system buy can execute.
  const dualScore = (row: (typeof candidates)[0]): number => {
    const checklist = rowChecklist(row);
    let score = 0;
    if (checklistDone(checklist, "option_breakout")) score += 2;
    if (checklistDone(checklist, "system_buy_ready")) score += 1;
    return score;
  };
  const sorted = candidates.sort((a, b) => {
    const scoreDiff = dualScore(b) - dualScore(a);
    if (scoreDiff !== 0) return scoreDiff;
    return rowRecency(b) - rowRecency(a);
  });
  return sorted.slice(0, 1);
}

function parseUtc(iso?: string | null): number {
  if (!iso) return 0;
  return parseUtcIso(iso).getTime();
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

  const openExposure = hasOpenTradeExposure(executions, positions);
  const signalRows = !openExposure
    ? availableSignalRows(overlay, executions)
    : [];

  for (const signalRow of signalRows) {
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
      signal?.option_symbol ??
      signalRow.setup.buy_checklist?.find((c) => c.id === "option_breakout" && c.done)
        ?.detail ??
      previewSymbol(signalRow.setup.direction, market);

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
      buyChecklist:
        signal?.buy_checklist?.length
          ? signal.buy_checklist
          : signalRow.setup.buy_checklist,
    } satisfies SignalActionItem);
  }

  for (const e of executions) {
    if (!isOpenLongPosition(e)) continue;
    const execId = e.id.endsWith(":sell") ? (e.parent_execution_id ?? e.id) : e.id;
    if (claimedExecutionIds.has(execId)) continue;
    claimedExecutionIds.add(execId);
    const entry = e.broker_avg_price ?? e.entry_price ?? e.price ?? 0;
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
      purchasedAt: e.executed_at ?? null,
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
          ? (e.trigger_price ?? e.intent_price ?? e.price ?? e.target_price ?? null)
          : (e.intent_price ?? e.target_price ?? e.price ?? e.trigger_price ?? null),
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
    const linkedBuy = executions.find(
      (e) =>
        e.id === pos.execution_id ||
        (e.parent_execution_id == null &&
          e.instrument_key === pos.instrument_key &&
          e.order_type === "buy")
    );
    items.push({
      id: `broker-${normalizeInstrumentKey(pos.instrument_key)}`,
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
      purchasedAt: linkedBuy?.executed_at ?? null,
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
  // Prefer fill-price round-trip PnL — stored execution.pnl can use planned target.
  const tripPnls = buildClosedRoundTrips(executions)
    .map((t) => t.realizedPnl)
    .filter((v): v is number => v != null);
  const pnl =
    tripPnls.length > 0 ? tripPnls.reduce((a, b) => a + b, 0) : null;
  return { completed, cancelled, pnl };
}

export function useActionQueueState() {
  const cePremium = useMarketStore((s) => s.cePremium);
  const pePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  const ceStrike = useMarketStore((s) => s.ceStrike);
  const peStrike = useMarketStore((s) => s.peStrike);
  const niftySpot = useMarketStore((s) => s.niftyPrice);
  useMarketStore((s) => s.ltpTickSeq);

  const { data: summary, isLoading } = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: api.getDashboardSummary,
    staleTime: TRADING_STALE_TIME,
    refetchOnWindowFocus: true,
    retry: 2,
    placeholderData: (previous) => previous,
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
        {
          cePremium,
          pePremium,
          ceInstrumentKey,
          peInstrumentKey,
          optionLtps,
        },
        targetPoints,
        { ceStrike, peStrike },
        niftySpot
      ),
    [
      overlay,
      executions,
      positions,
      market,
      cePremium,
      pePremium,
      ceInstrumentKey,
      peInstrumentKey,
      optionLtps,
      targetPoints,
      ceStrike,
      peStrike,
      niftySpot,
    ]
  );

  const history = useMemo(
    () => executions.filter(isHistoryTrade),
    [executions]
  );

  const todayStats = useMemo(
    () => buildTodayStats(executions),
    [executions]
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

export type ActionQueueValue = ReturnType<typeof useActionQueueState>;

const ActionQueueContext = createContext<ActionQueueValue | null>(null);

export function ActionQueueProvider({ children }: { children: ReactNode }) {
  const value = useActionQueueState();
  return (
    <ActionQueueContext.Provider value={value}>
      {children}
    </ActionQueueContext.Provider>
  );
}

export function useActionQueue(): ActionQueueValue {
  const ctx = useContext(ActionQueueContext);
  if (!ctx) {
    throw new Error("useActionQueue must be used within ActionQueueProvider");
  }
  return ctx;
}
