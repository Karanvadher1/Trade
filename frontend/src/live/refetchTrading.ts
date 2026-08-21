import type { QueryClient } from "@tanstack/react-query";
import { STRATEGY_QUERY_KEYS, TRADING_QUERY_KEYS } from "@/live/queryKeys";
import type { DashboardSummary, TradeExecution } from "@/types";

/** Refetch orders, positions, dashboard — never touches live price WS store. */
export function refetchTradingData(queryClient: QueryClient): void {
  for (const key of TRADING_QUERY_KEYS) {
    void queryClient.refetchQueries({ queryKey: [key] });
  }
}

/** After paper/live mode toggle — keep PUT response, refresh trading UI. */
export async function refreshAfterTradingModeChange(
  queryClient: QueryClient,
  settings: { paper_trading?: boolean | null }
): Promise<void> {
  const paper = settings.paper_trading !== false;
  queryClient.setQueryData(["auth-status"], (old: Record<string, unknown> | undefined) => ({
    ...(old ?? {}),
    paper_trading: paper,
    sandbox: paper,
  }));
  await Promise.all([
    queryClient.refetchQueries({ queryKey: ["auth-status"] }),
    queryClient.refetchQueries({ queryKey: ["dashboard-summary"] }),
    queryClient.refetchQueries({ queryKey: ["executions"] }),
    queryClient.refetchQueries({ queryKey: ["positions"] }),
    queryClient.refetchQueries({ queryKey: ["chart-trade-overlay"] }),
  ]);
  for (const key of STRATEGY_QUERY_KEYS) {
    void queryClient.invalidateQueries({ queryKey: [key] });
  }
}

/** Strategy overlays only — chart trade lines, setups, signals. */
export function refetchStrategyData(queryClient: QueryClient): void {
  for (const key of STRATEGY_QUERY_KEYS) {
    void queryClient.invalidateQueries({ queryKey: [key] });
  }
  void queryClient.invalidateQueries({ queryKey: ["chart-trade-overlay"] });
}

export type ModifyOrderResult = {
  execution_id: string;
  price: number;
  quantity: number;
  trigger_price?: number | null;
  target_price?: number | null;
  exit_role?: string | null;
  price_type?: string | null;
  order_id?: string | null;
  status_detail?: string | null;
};

function patchExecutionRow(
  row: TradeExecution,
  result: ModifyOrderResult
): TradeExecution {
  if (row.id !== result.execution_id && row.id !== `${result.execution_id}:sell`) {
    return row;
  }

  const isSl =
    result.exit_role === "sl" ||
    result.price_type === "sl" ||
    row.exit_role === "sl" ||
    row.price_type === "sl";

  return {
    ...row,
    price: result.price,
    quantity: result.quantity,
    order_id: result.order_id ?? row.order_id,
    trigger_price: isSl
      ? (result.trigger_price ?? result.price)
      : (result.trigger_price ?? null),
    target_price: result.target_price ?? result.price,
    price_type: result.price_type ?? row.price_type,
    exit_role: result.exit_role ?? row.exit_role,
    status_detail: result.status_detail ?? row.status_detail,
  };
}

/** Immediately patch cached executions so SL/Target numbers update without waiting. */
export function applyModifyOrderToCache(
  queryClient: QueryClient,
  result: ModifyOrderResult
): void {
  queryClient.setQueryData<DashboardSummary>(["dashboard-summary"], (old) => {
    if (!old?.executions) return old;
    return {
      ...old,
      executions: old.executions.map((row) => patchExecutionRow(row, result)),
    };
  });
  queryClient.setQueryData<TradeExecution[]>(["executions"], (old) => {
    if (!old) return old;
    return old.map((row) => patchExecutionRow(row, result));
  });
}

export async function refreshTradingDataAfterOrder(
  queryClient: QueryClient
): Promise<void> {
  await Promise.all(
    TRADING_QUERY_KEYS.map((key) =>
      queryClient.invalidateQueries({ queryKey: [key] })
    )
  );
  await Promise.all(
    TRADING_QUERY_KEYS.map((key) =>
      queryClient.refetchQueries({ queryKey: [key], type: "active" })
    )
  );
}
