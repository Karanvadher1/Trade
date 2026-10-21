import type {
  ChartSetupOverlay,
  ChartSignalOverlay,
  TradeExecution,
} from "@/types";
import { formatIstDateTime, formatIstTime, parseUtcIso } from "@/lib/utils";

const IST = "Asia/Kolkata";

function istDateKey(iso: string): string {
  return parseUtcIso(iso).toLocaleDateString("en-CA", { timeZone: IST });
}

function todayIstKey(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: IST });
}

/** Top-level execution row (not a virtual or child sell leg). */
export function isPrimaryExecutionRow(execution: TradeExecution): boolean {
  if (execution.id.endsWith(":sell")) return false;
  if (execution.parent_execution_id) return false;
  return true;
}

export function findCompletedSellLeg(
  buy: TradeExecution,
  all: TradeExecution[]
): TradeExecution | null {
  const buyId = apiExecutionId(buy);
  const match = all.find(
    (row) =>
      row.status === "completed" &&
      row.order_type === "sell" &&
      (row.parent_execution_id === buyId ||
        row.parent_execution_id === buy.id ||
        row.id === `${buyId}:sell`)
  );
  return match ?? null;
}

export function isConfirmedSetup(setup: ChartSetupOverlay): boolean {
  return setup.status.toLowerCase() === "confirmed";
}

function setupRecency(setup: ChartSetupOverlay): number {
  const iso = setup.confirmed_at ?? setup.detected_at;
  return iso ? parseUtcIso(iso).getTime() : 0;
}

export function breakoutTimeIso(row: {
  setup: Pick<ChartSetupOverlay, "breakout_at">;
  signal?: Pick<ChartSignalOverlay, "triggered_at">;
}): string | null {
  return row.setup.breakout_at ?? row.signal?.triggered_at ?? null;
}

export function formatBreakoutTime(row: {
  setup: ChartSetupOverlay;
  signal?: ChartSignalOverlay;
}): { label: string; title: string } {
  const iso = breakoutTimeIso(row);
  if (!iso) return { label: "—", title: "" };
  return {
    label: formatIstTime(iso),
    title: formatIstDateTime(iso),
  };
}

export function dedupeSetupsByDirection(
  setups: ChartSetupOverlay[]
): ChartSetupOverlay[] {
  const byDir = new Map<string, ChartSetupOverlay>();
  for (const setup of setups) {
    const existing = byDir.get(setup.direction);
    if (!existing || setupRecency(setup) > setupRecency(existing)) {
      byDir.set(setup.direction, setup);
    }
  }
  return Array.from(byDir.values());
}

export function dedupeSignalsByDirection(
  signals: ChartSignalOverlay[]
): ChartSignalOverlay[] {
  const byDir = new Map<string, ChartSignalOverlay>();
  for (const signal of signals) {
    const existing = byDir.get(signal.direction);
    const ts = parseUtcIso(signal.triggered_at).getTime();
    const existingTs = existing ? parseUtcIso(existing.triggered_at).getTime() : 0;
    if (!existing || ts > existingTs) {
      byDir.set(signal.direction, signal);
    }
  }
  return Array.from(byDir.values());
}

export function findSignalForSetup(
  setup: ChartSetupOverlay,
  signals: ChartSignalOverlay[]
): ChartSignalOverlay | undefined {
  return signals.find(
    (s) =>
      s.direction === setup.direction &&
      s.timeframe === setup.timeframe &&
      ["ACTIVE", "active"].includes(s.status)
  );
}

/** True when this setup already has a buy (open/pending, or this exact trade id). */
export function hasBlockingBuyForSetup(
  executions: TradeExecution[],
  row: {
    setup: ChartSetupOverlay;
    signal?: ChartSignalOverlay;
  }
): boolean {
  const direction = row.setup.direction;
  const signalId = row.signal?.id;
  const setupId = row.setup.id;

  for (const e of executions) {
    if (e.order_type !== "buy") continue;
    if (e.status === "cancelled" || e.status === "failed") continue;
    if (e.parent_execution_id) continue;

    // Same signal / trade instance → already taken (including after Target/SL).
    if (signalId && e.signal_id === signalId) return true;

    // Same NIFTY setup id already bought (stable across refresh).
    if (
      setupId &&
      e.nifty_setup_id &&
      e.nifty_setup_id === setupId
    ) {
      return true;
    }

    const isActive =
      isOpenLongPosition(e) ||
      isPendingTrade(e) ||
      needsSellPlacement(e);

    // Block new cards while any live position/pending buy is open on this side.
    if (e.direction === direction && isActive) return true;

    // Completed Target/SL for the same breakout minute (direction + confirm time).
    if (
      e.direction === direction &&
      e.nifty_confirmed_at &&
      sameBreakoutMinute(
        e.nifty_confirmed_at,
        breakoutTimeIso(row) ?? row.setup.confirmed_at ?? row.setup.detected_at
      )
    ) {
      return true;
    }
  }

  return false;
}

function sameBreakoutMinute(
  a?: string | null,
  b?: string | null
): boolean {
  if (!a || !b) return false;
  const na = a.replace(" ", "T").slice(0, 16);
  const nb = b.replace(" ", "T").slice(0, 16);
  if (na === nb) return true;
  const ma = Date.parse(a);
  const mb = Date.parse(b);
  if (!Number.isFinite(ma) || !Number.isFinite(mb)) return false;
  return Math.abs(ma - mb) <= 2 * 60_000;
}

export function apiExecutionId(e: TradeExecution): string {
  if (e.id.endsWith(":sell")) {
    return e.parent_execution_id ?? e.id.replace(/:sell$/, "");
  }
  return e.id;
}

export function sellableQuantity(e: TradeExecution): number {
  if (!e.can_place_sell) return 0;
  const remaining = e.remaining_quantity;
  if (remaining != null) return Math.max(0, remaining);
  return e.quantity > 0 ? e.quantity : 0;
}

/** Qty still held on a buy — even when Target/SL are already working. */
export function heldLongQuantity(e: TradeExecution): number {
  if (e.parent_execution_id || e.order_type === "sell") return 0;
  if (e.status === "cancelled" || e.status === "failed") return 0;
  if (e.remaining_quantity != null) return Math.max(0, e.remaining_quantity);
  if (
    e.order_type === "buy" &&
    (e.status === "completed" ||
      e.status === "open" ||
      e.status === "awaiting_sell" ||
      e.status === "sell_pending")
  ) {
    return e.quantity > 0 ? e.quantity : 0;
  }
  return 0;
}

export function isOpenLongPosition(e: TradeExecution): boolean {
  return heldLongQuantity(e) > 0;
}

export function needsSellPlacement(e: TradeExecution): boolean {
  if (e.parent_execution_id || e.order_type !== "buy") return false;
  return e.can_place_sell === true && sellableQuantity(e) > 0;
}

export function defaultSellTarget(entry: number, targetPoints: number): number {
  const step = Math.max(targetPoints, 1);
  return Number((entry + step).toFixed(2));
}

export function defaultStopLoss(entry: number, stopLossPoints: number): number {
  const step = Math.max(stopLossPoints, 1);
  return Number(Math.max(0.05, entry - step).toFixed(2));
}

export function validateSellPrice(target: number): string | null {
  if (!Number.isFinite(target) || target <= 0) {
    return "Enter a valid price above zero";
  }
  return null;
}

export function pendingLeg(e: TradeExecution): "buy" | "sell" {
  return e.order_type === "sell" ? "sell" : "buy";
}

export function isPendingTrade(e: TradeExecution): boolean {
  return e.status === "open";
}

export function isFailedTrade(e: TradeExecution): boolean {
  return e.status === "failed";
}

export function isHistoryTrade(e: TradeExecution): boolean {
  return !isPendingTrade(e);
}

export function orderTypeLabel(orderType: string): string {
  return orderType === "sell" ? "Sell" : "Buy";
}

export function priceTypeLabel(priceType: string): string {
  if (priceType === "market") return "Market";
  if (priceType === "sl") return "Stop loss";
  return "Limit";
}

export function pendingOrderLabel(e: TradeExecution): string {
  if (e.order_type === "buy") return "Buy";
  if (e.exit_role === "sl" || e.price_type === "sl") return "Stop loss";
  if (e.exit_role === "target") return "Target";
  return "Sell";
}

export function statusLabel(status: string): string {
  if (status === "open") return "Open";
  if (status === "completed") return "Completed";
  if (status === "cancelled") return "Cancelled";
  if (status === "failed") return "Failed";
  return status;
}

export interface ClosedRoundTrip {
  buy: TradeExecution;
  sell: TradeExecution | null;
  realizedPnl: number | null;
}

/** Buy filled and sold — full round-trip position. */
export function isClosedRoundTrip(
  execution: TradeExecution,
  all: TradeExecution[]
): boolean {
  if (!isPrimaryExecutionRow(execution)) return false;
  if (execution.can_place_sell) return false;

  const sellLeg = findCompletedSellLeg(execution, all);
  if (execution.pnl != null) return true;
  if (sellLeg != null) return true;

  // Legacy / GTT: single row projects as completed sell when round-trip is done
  return (
    execution.status === "completed" &&
    execution.order_type === "sell" &&
    execution.entry_price != null
  );
}

export function closedRoundTripCloseIso(trip: ClosedRoundTrip): string {
  return trip.sell?.executed_at ?? trip.buy.executed_at;
}

export function isClosedRoundTripToday(trip: ClosedRoundTrip): boolean {
  return istDateKey(closedRoundTripCloseIso(trip)) === todayIstKey();
}

export function closedRoundTripOrigin(trip: ClosedRoundTrip): "system" | "manual" {
  if (trip.buy.trade_origin === "system") return "system";
  return "manual";
}

export function partitionClosedRoundTrips(trips: ClosedRoundTrip[]): {
  system: ClosedRoundTrip[];
  manual: ClosedRoundTrip[];
} {
  const system: ClosedRoundTrip[] = [];
  const manual: ClosedRoundTrip[] = [];
  for (const trip of trips) {
    if (closedRoundTripOrigin(trip) === "system") {
      system.push(trip);
    } else {
      manual.push(trip);
    }
  }
  return { system, manual };
}

/** Buy/sell prices for display on a closed round-trip row. */
export function closedRoundTripPrices(trip: ClosedRoundTrip): {
  buyPrice: number | null;
  sellPrice: number | null;
} {
  const { buy, sell } = trip;
  if (sell) {
    return {
      buyPrice: buy.entry_price ?? buy.price,
      // Never fall back to target_price — that is the limit, not the fill.
      sellPrice: sell.price ?? null,
    };
  }
  if (buy.order_type === "sell") {
    return {
      buyPrice: buy.entry_price ?? null,
      sellPrice: buy.price ?? null,
    };
  }
  return {
    buyPrice: buy.entry_price ?? buy.price,
    sellPrice: null,
  };
}

/**
 * Realized PnL from actual fill prices (source of truth).
 * Stored execution.pnl can be wrong when it was computed from planned target.
 */
export function closedRoundTripRealizedPnl(trip: {
  buy: TradeExecution;
  sell: TradeExecution | null;
}): number | null {
  const { buyPrice, sellPrice } = closedRoundTripPrices({
    ...trip,
    realizedPnl: null,
  });
  const qty = trip.buy.quantity;
  if (buyPrice != null && sellPrice != null && qty) {
    return (sellPrice - buyPrice) * qty;
  }
  return trip.buy.pnl ?? trip.sell?.pnl ?? null;
}

export function buildClosedRoundTrips(executions: TradeExecution[]): ClosedRoundTrip[] {
  return executions
    .filter((e) => isClosedRoundTrip(e, executions))
    .map((buy) => {
      const sell = findCompletedSellLeg(buy, executions);
      const trip = { buy, sell, realizedPnl: null as number | null };
      return {
        buy,
        sell,
        realizedPnl: closedRoundTripRealizedPnl(trip),
      };
    })
    .filter(isClosedRoundTripToday)
    .sort(
      (a, b) =>
        parseUtcIso(closedRoundTripCloseIso(b)).getTime() -
        parseUtcIso(closedRoundTripCloseIso(a)).getTime()
    );
}
