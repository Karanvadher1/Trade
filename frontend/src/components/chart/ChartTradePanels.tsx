import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, RefreshCw } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/api/client";
import { applyModifyOrderToCache } from "@/live/refetchTrading";
import { useAppSettings } from "@/hooks/useAppSettings";
import { resolveExecutionLtp } from "@/lib/optionLtp";
import {
  cn,
  formatCurrency,
  formatIstDateTime,
  formatIstTime,
  parseUtcIso,
} from "@/lib/utils";
import { SymbolLtp } from "@/components/ui/SymbolLtp";
import { useMarketStore } from "@/stores/marketStore";
import type { ChartSetupOverlay, ChartSignalOverlay, TradeExecution } from "@/types";

interface Props {
  chartTimeframe: string;
  layout?: "tabs" | "stacked";
}

type TabId = "confirm" | "pending" | "orders";

function isConfirmed(setup: ChartSetupOverlay) {
  return setup.status.toLowerCase() === "confirmed";
}

function setupRecency(setup: ChartSetupOverlay): number {
  const iso = setup.confirmed_at ?? setup.detected_at;
  return iso ? parseUtcIso(iso).getTime() : 0;
}

function breakoutTimeIso(row: {
  setup: ChartSetupOverlay;
  signal?: ChartSignalOverlay;
}): string | null {
  return (
    row.setup.breakout_at ??
    row.signal?.triggered_at ??
    null
  );
}

function confirmRowRecency(row: {
  setup: ChartSetupOverlay;
  signal?: ChartSignalOverlay;
}): number {
  const iso = breakoutTimeIso(row) ?? row.setup.confirmed_at ?? row.setup.detected_at;
  return iso ? parseUtcIso(iso).getTime() : 0;
}

function formatBreakoutTime(row: {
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

function dedupeSetupsByDirection(setups: ChartSetupOverlay[]): ChartSetupOverlay[] {
  const byDir = new Map<string, ChartSetupOverlay>();
  for (const setup of setups) {
    const existing = byDir.get(setup.direction);
    if (!existing || setupRecency(setup) > setupRecency(existing)) {
      byDir.set(setup.direction, setup);
    }
  }
  return Array.from(byDir.values());
}

function dedupeSignalsByDirection(signals: ChartSignalOverlay[]): ChartSignalOverlay[] {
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

function findSignal(
  setup: ChartSetupOverlay,
  signals: ChartSignalOverlay[]
): ChartSignalOverlay | undefined {
  return signals.find(
    (s) =>
      s.direction === setup.direction &&
      s.timeframe === setup.timeframe &&
      ["ACTIVE", "active", "EXECUTED", "executed"].includes(s.status)
  );
}

function isPendingTrade(e: TradeExecution): boolean {
  return e.status === "open";
}

function hasPlacedBuy(executions: TradeExecution[], direction: string): boolean {
  return executions.some(
    (e) =>
      e.direction === direction &&
      e.order_type === "buy" &&
      e.status !== "cancelled"
  );
}

/** Map list row id to API execution id (handles legacy ``{uuid}:sell`` rows). */
function apiExecutionId(e: TradeExecution): string {
  if (e.id.endsWith(":sell")) {
    return e.parent_execution_id ?? e.id.replace(/:sell$/, "");
  }
  return e.id;
}

function needsSellPlacement(e: TradeExecution): boolean {
  if (e.parent_execution_id || e.order_type !== "buy") return false;
  return e.can_place_sell === true;
}

function sellTargetExecutionId(e: TradeExecution): string {
  return e.parent_execution_id ?? e.id;
}

function defaultSellTarget(entry: number, targetPoints: number): number {
  const step = Math.max(targetPoints, 1);
  return Number((entry + step).toFixed(2));
}

function resolveSellPriceInput(
  edits: Record<string, string>,
  id: string,
  entry: number,
  targetPoints: number,
  existingTarget?: number | null
): string {
  const raw = edits[id];
  if (raw !== undefined && raw.trim() !== "") return raw;
  if (existingTarget != null && existingTarget > 0) {
    return existingTarget.toFixed(2);
  }
  const def = defaultSellTarget(entry, targetPoints);
  return def > 0 ? def.toFixed(2) : "";
}

function validateSellPrice(target: number): string | null {
  if (!Number.isFinite(target) || target <= 0) {
    return "Enter a valid price above zero";
  }
  return null;
}

function pendingLeg(e: TradeExecution): "buy" | "sell" {
  return e.order_type === "sell" ? "sell" : "buy";
}

function statusLabel(status: string): string {
  if (status === "open") return "Open";
  if (status === "completed") return "Completed";
  if (status === "cancelled") return "Cancelled";
  return status;
}

function statusVariant(
  status: string
): "success" | "destructive" | "warning" | "outline" {
  if (status === "completed") return "success";
  if (status === "open") return "warning";
  if (status === "cancelled") return "destructive";
  return "outline";
}

function orderTypeLabel(orderType: string): string {
  return orderType === "sell" ? "Sell" : "Buy";
}

function priceTypeLabel(priceType: string): string {
  return priceType === "market" ? "Market" : "Limit";
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "px-4 py-2.5 text-sm font-medium border-b-2 transition-colors -mb-px",
        active
          ? "border-primary text-primary"
          : "border-transparent text-muted-foreground hover:text-foreground hover:border-border"
      )}
    >
      {children}
    </button>
  );
}

export function ChartTradePanels({ chartTimeframe, layout = "tabs" }: Props) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabId>("confirm");
  const [orderingKey, setOrderingKey] = useState<string | null>(null);
  const [lots, setLots] = useState(1);
  const [orderMessage, setOrderMessage] = useState<string | null>(null);
  const [confirmRow, setConfirmRow] = useState<{
    key: string;
    setup: ChartSetupOverlay;
    signal?: ChartSignalOverlay;
  } | null>(null);

  const { data: overlay, isLoading: overlayLoading, isError: overlayError } = useQuery({
    queryKey: ["chart-trade-overlay"],
    queryFn: api.getChartOverlay,
    refetchInterval: 15000,
    retry: 1,
  });

  const tickSource = useMarketStore((s) => s.tickSource);
  const liveCePremium = useMarketStore((s) => s.cePremium);
  const livePePremium = useMarketStore((s) => s.pePremium);
  const setOptionPremiums = useMarketStore((s) => s.setOptionPremiums);
  const mergeOptionLtps = useMarketStore((s) => s.mergeOptionLtps);

  const { data: market } = useQuery({
    queryKey: ["market"],
    queryFn: api.getMarketOverview,
    refetchInterval: tickSource === "websocket" ? 60000 : 20000,
    retry: 1,
  });

  useEffect(() => {
    if (!market) return;
    if (tickSource === "websocket" && (liveCePremium != null || livePePremium != null)) {
      return;
    }
    setOptionPremiums(market.ce_option.premium, market.pe_option.premium, {
      ceInstrumentKey: market.ce_option.instrument_key,
      peInstrumentKey: market.pe_option.instrument_key,
    });
    mergeOptionLtps({
      [market.ce_option.instrument_key.replace(/:/g, "|")]:
        market.ce_option.premium,
      [market.pe_option.instrument_key.replace(/:/g, "|")]:
        market.pe_option.premium,
    });
  }, [
    market,
    tickSource,
    liveCePremium,
    livePePremium,
    setOptionPremiums,
    mergeOptionLtps,
  ]);

  const { data: settings } = useAppSettings();

  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: api.getHealth,
    refetchInterval: 60000,
  });

  const { data: authStatus } = useQuery({
    queryKey: ["auth-status"],
    queryFn: async () => {
      const res = await fetch("/api/v1/auth/status");
      if (!res.ok) return { authenticated: false };
      return res.json() as Promise<{ authenticated: boolean; sandbox?: boolean }>;
    },
    refetchInterval: 30000,
  });

  useEffect(() => {
    if (settings?.default_lots && settings.default_lots > 0) {
      setLots(settings.default_lots);
    }
  }, [settings?.default_lots]);

  const niftyLotSize =
    settings?.nifty_lot_size ??
    market?.ce_option.lot_size ??
    market?.pe_option.lot_size ??
    65;

  const tradeSetupSeq = useMarketStore((s) => s.tradeSetupSeq);
  const tradeSignalSeq = useMarketStore((s) => s.tradeSignalSeq);

  useEffect(() => {
    if (tradeSetupSeq > 0 || tradeSignalSeq > 0) {
      void queryClient.invalidateQueries({ queryKey: ["chart-trade-overlay"] });
    }
  }, [tradeSetupSeq, tradeSignalSeq, queryClient]);

  const {
    data: executions = [],
    isLoading: ordersLoading,
    refetch: refetchOrders,
    isFetching: ordersFetching,
  } = useQuery({
    queryKey: ["executions"],
    queryFn: () => api.getExecutions(false),
    refetchInterval: (query) => {
      const rows = query.state.data as TradeExecution[] | undefined;
      return rows?.some((e) => e.status === "open") ? 8000 : 20_000;
    },
    retry: 1,
  });

  const syncOrdersMutation = useMutation({
    mutationFn: api.syncOrders,
    onSuccess: () => void refetchOrders(),
  });

  const tradeTf = overlay?.timeframe ?? chartTimeframe;

  const confirmedSetups = useMemo(
    () =>
      dedupeSetupsByDirection(
        (overlay?.setups ?? []).filter(
          (s) => s.symbol === "NIFTY" && isConfirmed(s) && s.timeframe === tradeTf
        )
      ),
    [overlay?.setups, tradeTf]
  );

  const activeSignals = useMemo(
    () =>
      dedupeSignalsByDirection(
        (overlay?.signals ?? []).filter(
          (s) => s.timeframe === tradeTf && (s.status === "ACTIVE" || s.status === "active")
        )
      ),
    [overlay?.signals, tradeTf]
  );

  const rows = useMemo(() => {
    const list: {
      key: string;
      setup: ChartSetupOverlay;
      signal?: ChartSignalOverlay;
    }[] = [];

    for (const setup of confirmedSetups) {
      const key = `${setup.direction}-${setup.timeframe}-${setup.id}`;
      list.push({ key, setup, signal: findSignal(setup, overlay?.signals ?? []) });
    }

    for (const signal of activeSignals) {
      if (list.some((r) => r.setup.direction === signal.direction)) continue;
      const key = `signal-${signal.id}`;
      const pseudoSetup: ChartSetupOverlay = {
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
      };
      list.push({ key, setup: pseudoSetup, signal });
    }

    return list.sort((a, b) => confirmRowRecency(b) - confirmRowRecency(a));
  }, [confirmedSetups, activeSignals, overlay?.signals]);

  const latestConfirmRowKey = useMemo(() => {
    if (rows.length === 0) return null;
    return rows[0].key;
  }, [rows]);

  const placeOrderMutation = useMutation({
    mutationFn: async ({
      key,
      signal,
      setup,
    }: {
      key: string;
      signal?: ChartSignalOverlay;
      setup: ChartSetupOverlay;
    }) => {
      setOrderingKey(key);
      setOrderMessage(null);
      if (signal) {
        return api.executeOrder(signal.id, { lots });
      }
      return api.executeBreakoutOrder({
        direction: setup.direction,
        timeframe: setup.timeframe,
        setup_high: setup.setup_high,
        setup_low: setup.setup_low,
        breakout_price: setup.breakout_price,
        setup_id: setup.id,
        lots,
      });
    },
    onSuccess: async (result) => {
      setConfirmRow(null);
      const placed = `${orderTypeLabel(result.order_type)} ${priceTypeLabel(result.price_type ?? "market")} order placed: ${result.order_id}${result.sandbox ? " (sandbox)" : ""}`;
      if (result.order_type === "buy" && result.status === "completed") {
        setOrderMessage(
          `${placed} — set your sell target in the Completed tab`
        );
        setActiveTab("orders");
      } else if (result.status === "failed") {
        setOrderMessage(
          `${placed} — broker rejected (see Failed on dashboard Orders)`
        );
        setActiveTab("orders");
      } else if (result.status === "open") {
        setOrderMessage(`${placed} — tracking fill in Pending tab`);
        setActiveTab("pending");
      } else {
        setOrderMessage(placed);
        setActiveTab("orders");
      }
      await api.syncOrders();
      await refetchOrders();
      void queryClient.invalidateQueries({ queryKey: ["chart-trade-overlay"] });
    },
    onError: async (err: Error) => {
      setOrderMessage(err.message || "Order failed");
      try {
        await api.syncOrders();
      } catch {
        // Show checkpointed/failed row if the server saved one
      }
      await refetchOrders();
      void queryClient.invalidateQueries({ queryKey: ["chart-trade-overlay"] });
    },
    onSettled: () => setOrderingKey(null),
  });

  const previewOption = (direction: string) => {
    if (!market) return null;
    return direction === "CE" ? market.ce_option : market.pe_option;
  };

  const isExecuted = (direction: string) => hasPlacedBuy(executions, direction);

  const canPlaceOrders = (authStatus?.authenticated ?? false) && (health?.market_open ?? true);

  const confirmBlock = (
    <ConfirmTradeTab
      overlayError={overlayError}
      overlayLoading={overlayLoading}
      rows={rows}
      latestRowKey={latestConfirmRowKey}
      tradeTf={tradeTf}
      previewOption={previewOption}
      orderingKey={orderingKey}
      placeOrderPending={placeOrderMutation.isPending}
      onPlaceOrder={(key, signal, setup) => setConfirmRow({ key, setup, signal })}
      isExecuted={isExecuted}
      orderMessage={orderMessage}
      lots={lots}
      lotSize={niftyLotSize}
      canPlaceOrders={canPlaceOrders}
      marketOpen={health?.market_open ?? true}
      authenticated={authStatus?.authenticated ?? false}
    />
  );

  const pendingExecutions = useMemo(
    () => executions.filter(isPendingTrade),
    [executions]
  );

  useEffect(() => {
    if (activeTab === "pending" && pendingExecutions.length > 0) {
      void syncOrdersMutation.mutateAsync();
    }
  }, [activeTab]); // eslint-disable-line react-hooks/exhaustive-deps -- sync once when opening Pending tab

  const historyExecutions = useMemo(
    () => executions.filter((e) => !isPendingTrade(e)),
    [executions]
  );

  const pendingBlock = (
    <PendingOrdersTab
      executions={pendingExecutions}
      loading={ordersLoading}
      syncing={syncOrdersMutation.isPending || ordersFetching}
      targetPoints={overlay?.target_points ?? 10}
      onUpdated={() => void refetchOrders()}
    />
  );

  const ordersBlock = (
    <OrdersTab
      executions={historyExecutions}
      loading={ordersLoading}
      syncing={syncOrdersMutation.isPending || ordersFetching}
      targetPoints={overlay?.target_points ?? 10}
      onUpdated={() => void refetchOrders()}
    />
  );

  const qtyControl = (
    <div className="flex items-center gap-3 text-xs text-muted-foreground">
      <span>
        Calc TF: <span className="text-foreground font-medium">{tradeTf}</span>
      </span>
      <label className="flex items-center gap-1.5">
        Lots
        <input
          type="number"
          min={1}
          max={100}
          value={lots}
          onChange={(e) => setLots(Math.max(1, Number(e.target.value) || 1))}
          className="w-16 h-8 rounded-md border border-border bg-background px-2 text-foreground text-sm"
        />
        <span className="text-muted-foreground">
          = {lots * niftyLotSize} units
        </span>
      </label>
    </div>
  );

  const confirmDialog = confirmRow ? (
    <Dialog open={!!confirmRow} onClose={() => setConfirmRow(null)}>
      <DialogTitle>Confirm market buy</DialogTitle>
      <div className="space-y-2 text-sm mt-2">
        <p>
          <span className="text-muted-foreground">Option:</span>{" "}
          <span className="font-mono">
            {confirmRow.signal?.option_symbol ??
              previewOption(confirmRow.setup.direction)?.option_symbol ??
              "—"}
          </span>
        </p>
        <p>
          <span className="text-muted-foreground">Order:</span> Market buy ·{" "}
          {lots} lot{lots === 1 ? "" : "s"} ({lots * niftyLotSize} units)
        </p>
        <p className="text-xs text-muted-foreground">
          Fill price is at current market — not guaranteed to match entry reference.
        </p>
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={() => setConfirmRow(null)}>
          Cancel
        </Button>
        <Button
          variant="default"
          disabled={placeOrderMutation.isPending}
          onClick={() =>
            placeOrderMutation.mutate({
              key: confirmRow.key,
              signal: confirmRow.signal,
              setup: confirmRow.setup,
            })
          }
        >
          {placeOrderMutation.isPending ? "Placing…" : "Place order"}
        </Button>
      </DialogFooter>
    </Dialog>
  ) : null;

  if (layout === "stacked") {
    return (
      <>
      <div className="space-y-4">
        <Card>
          <CardHeader className="pb-3">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
              <CardTitle className="text-base">
                Confirm Trade
                {rows.length > 0 && (
                  <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
                    {rows.length}
                  </Badge>
                )}
              </CardTitle>
              {qtyControl}
            </div>
          </CardHeader>
          <CardContent>{confirmBlock}</CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="text-base">
                Pending Orders
                {pendingExecutions.length > 0 && (
                  <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
                    {pendingExecutions.length}
                  </Badge>
                )}
              </CardTitle>
              <SyncButton
                disabled={syncOrdersMutation.isPending || ordersFetching}
                spinning={syncOrdersMutation.isPending || ordersFetching}
                onClick={() => syncOrdersMutation.mutate()}
              />
            </div>
          </CardHeader>
          <CardContent>{pendingBlock}</CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="text-base">
                Completed
                {historyExecutions.length > 0 && (
                  <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
                    {historyExecutions.length}
                  </Badge>
                )}
              </CardTitle>
              <SyncButton
                disabled={syncOrdersMutation.isPending || ordersFetching}
                spinning={syncOrdersMutation.isPending || ordersFetching}
                onClick={() => syncOrdersMutation.mutate()}
              />
            </div>
          </CardHeader>
          <CardContent>{ordersBlock}</CardContent>
        </Card>
      </div>
      {confirmDialog}
      </>
    );
  }

  return (
    <>
    <Card>
      <CardHeader className="pb-0 space-y-0">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center border-b border-border w-full sm:w-auto">
            <TabButton active={activeTab === "confirm"} onClick={() => setActiveTab("confirm")}>
              Confirm Trade
              {rows.length > 0 && (
                <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
                  {rows.length}
                </Badge>
              )}
            </TabButton>
            <TabButton active={activeTab === "pending"} onClick={() => setActiveTab("pending")}>
              Pending
              {pendingExecutions.length > 0 && (
                <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
                  {pendingExecutions.length}
                </Badge>
              )}
            </TabButton>
            <TabButton active={activeTab === "orders"} onClick={() => setActiveTab("orders")}>
              Completed
              {historyExecutions.length > 0 && (
                <Badge variant="outline" className="ml-2 text-[10px] px-1.5 py-0">
                  {historyExecutions.length}
                </Badge>
              )}
            </TabButton>
          </div>

          {(activeTab === "pending" || activeTab === "orders") && (
            <SyncButton
              className="h-8 text-xs shrink-0 mb-2 sm:mb-0"
              disabled={syncOrdersMutation.isPending || ordersFetching}
              spinning={syncOrdersMutation.isPending || ordersFetching}
              onClick={() => syncOrdersMutation.mutate()}
            />
          )}

          {activeTab === "confirm" && <div className="pb-2 sm:pb-0">{qtyControl}</div>}
        </div>
      </CardHeader>

      <CardContent className="pt-4">
        {activeTab === "confirm" && confirmBlock}
        {activeTab === "pending" && pendingBlock}
        {activeTab === "orders" && ordersBlock}
      </CardContent>
    </Card>
    {confirmDialog}
    </>
  );
}

function ConfirmTradeTab({
  overlayError,
  overlayLoading,
  rows,
  latestRowKey,
  tradeTf,
  previewOption,
  orderingKey,
  placeOrderPending,
  onPlaceOrder,
  isExecuted,
  orderMessage,
  lots,
  lotSize,
  canPlaceOrders,
  marketOpen,
  authenticated,
}: {
  overlayError: boolean;
  overlayLoading: boolean;
  rows: { key: string; setup: ChartSetupOverlay; signal?: ChartSignalOverlay }[];
  latestRowKey: string | null;
  tradeTf: string;
  previewOption: (direction: string) => {
    option_symbol: string;
    premium: number;
    strike_price: number;
    lot_size?: number;
  } | null;
  orderingKey: string | null;
  placeOrderPending: boolean;
  onPlaceOrder: (
    key: string,
    signal: ChartSignalOverlay | undefined,
    setup: ChartSetupOverlay
  ) => void;
  isExecuted: (direction: string) => boolean;
  orderMessage: string | null;
  lots: number;
  lotSize: number;
  canPlaceOrders: boolean;
  marketOpen: boolean;
  authenticated: boolean;
}) {
  if (overlayError) {
    return (
      <p className="text-sm text-red-400 py-6 text-center">
        Could not load confirmed trades. Chart is unaffected.
      </p>
    );
  }

  if (overlayLoading) {
    return <p className="text-sm text-muted-foreground py-6 text-center">Loading…</p>;
  }

  if (rows.length === 0) {
    return (
      <div className="py-10 text-center text-muted-foreground">
        <ClipboardList className="h-8 w-8 mx-auto mb-2 opacity-40" />
        <p className="text-sm">No confirmed breakouts for {tradeTf}.</p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {!authenticated && (
        <p className="text-xs text-amber-600 dark:text-amber-400 px-1">
          Connect Upstox from Login before placing orders.
        </p>
      )}
      {authenticated && !marketOpen && (
        <p className="text-xs text-muted-foreground px-1">Market is closed — orders disabled.</p>
      )}

      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-muted/40 text-muted-foreground text-xs uppercase tracking-wide">
              <th className="text-left py-2.5 px-3 font-medium">Option</th>
              <th className="text-left py-2.5 px-3 font-medium">Breakout</th>
              <th className="text-right py-2.5 px-3 font-medium">Ref / LTP</th>
              <th className="text-right py-2.5 px-3 font-medium">Order</th>
              <th className="text-center py-2.5 px-3 font-medium w-28">Action</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ key, setup, signal }) => {
              const option = signal
                ? { option_symbol: signal.option_symbol, premium: signal.entry_price }
                : previewOption(setup.direction);
              const entry = signal?.entry_price ?? option?.premium ?? 0;
              const livePremium =
                previewOption(setup.direction)?.premium ?? option?.premium ?? entry;
              const executed = isExecuted(setup.direction);
              const isLatest = key === latestRowKey;
              const canPlaceBuy = isLatest && !executed && canPlaceOrders;
              const busy = orderingKey === key;
              const breakoutTime = formatBreakoutTime({ setup, signal });
              const rowLotSize = previewOption(setup.direction)?.lot_size ?? lotSize;

              return (
                <tr
                  key={key}
                  className={cn(
                    "border-t border-border/60 transition-colors",
                    isLatest ? "hover:bg-muted/20" : "opacity-50"
                  )}
                >
                  <td
                    className="py-3 px-3 font-mono text-xs max-w-[200px] truncate"
                    title={option?.option_symbol}
                  >
                    <div>{option?.option_symbol ?? "—"}</div>
                    <div className="text-[10px] text-muted-foreground mt-0.5">
                      {setup.direction} · {tradeTf}
                    </div>
                  </td>
                  <td
                    className="py-3 px-3 text-xs font-mono tabular-nums text-muted-foreground"
                    title={breakoutTime.title ? `${breakoutTime.title} IST` : ""}
                  >
                    {breakoutTime.label}
                    <span className="text-[10px] ml-1 opacity-70">IST</span>
                  </td>
                  <td className="py-3 px-3 text-right">
                    <SymbolLtp
                      symbol={option?.option_symbol}
                      ltp={livePremium}
                      className="justify-end font-medium"
                    />
                    <div className="text-[10px] text-muted-foreground mt-0.5">
                      ref {formatCurrency(entry)}
                    </div>
                  </td>
                  <td className="py-3 px-3 text-right text-xs">
                    <Badge variant="outline" className="text-[10px] mb-1">
                      Market buy
                    </Badge>
                    <div className="text-muted-foreground tabular-nums">
                      {lots} × {rowLotSize} = {lots * rowLotSize} units
                    </div>
                  </td>
                  <td className="py-3 px-3 text-center">
                    {executed ? (
                      <Badge variant="success" className="text-[10px]">
                        Buy placed
                      </Badge>
                    ) : canPlaceBuy ? (
                      <Button
                        size="sm"
                        variant="default"
                        className="h-8 text-xs px-3"
                        disabled={busy || placeOrderPending}
                        onClick={() => onPlaceOrder(key, signal, setup)}
                      >
                        {busy ? "…" : "Buy"}
                      </Button>
                    ) : (
                      <Badge variant="outline" className="text-[10px] text-muted-foreground">
                        {executed ? "Done" : isLatest ? "Unavailable" : "Superseded"}
                      </Badge>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {orderMessage && (
        <p
          className={cn(
            "text-xs px-1",
            orderMessage.toLowerCase().includes("placed") ? "text-green-500" : "text-red-400"
          )}
        >
          {orderMessage}
        </p>
      )}
    </div>
  );
}

function SyncButton({
  disabled,
  spinning,
  onClick,
  className,
}: {
  disabled: boolean;
  spinning: boolean;
  onClick: () => void;
  className?: string;
}) {
  return (
    <Button
      variant="outline"
      size="sm"
      className={cn("h-8 text-xs shrink-0", className)}
      disabled={disabled}
      onClick={onClick}
    >
      <RefreshCw className={cn("h-3.5 w-3.5 mr-1.5", spinning && "animate-spin")} />
      Refresh status
    </Button>
  );
}

function useLiveLtpContext() {
  const cePremium = useMarketStore((s) => s.cePremium);
  const pePremium = useMarketStore((s) => s.pePremium);
  const ceInstrumentKey = useMarketStore((s) => s.ceInstrumentKey);
  const peInstrumentKey = useMarketStore((s) => s.peInstrumentKey);
  const optionLtps = useMarketStore((s) => s.optionLtps);
  useMarketStore((s) => s.ltpTickSeq);
  return { cePremium, pePremium, ceInstrumentKey, peInstrumentKey, optionLtps };
}

function PendingOrdersTab({
  executions,
  loading,
  syncing,
  targetPoints,
  onUpdated,
}: {
  executions: TradeExecution[];
  loading: boolean;
  syncing?: boolean;
  targetPoints: number;
  onUpdated: () => void;
}) {
  const queryClient = useQueryClient();
  const ltpCtx = useLiveLtpContext();
  const [priceEdits, setPriceEdits] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const modifyMutation = useMutation({
    mutationFn: ({
      execution,
      leg,
      price,
    }: {
      execution: TradeExecution;
      leg: "buy" | "sell";
      price: number;
    }) => api.modifyOrder(apiExecutionId(execution), leg, price),
    onSuccess: async (result) => {
      setMessage("Order updated");
      applyModifyOrderToCache(queryClient, result);
      try {
        await api.syncOrders();
      } catch {
        // ignore
      }
      onUpdated();
    },
    onError: (err: Error) => setMessage(err.message || "Modify failed"),
    onSettled: () => setBusyId(null),
  });

  const cancelMutation = useMutation({
    mutationFn: ({
      execution,
      leg,
    }: {
      execution: TradeExecution;
      leg: "buy" | "sell";
    }) => api.cancelOrder(apiExecutionId(execution), leg),
    onSuccess: async (result) => {
      setMessage(
        result.leg === "sell"
          ? "Sell cancelled — set a new target when ready"
          : "Buy order cancelled"
      );
      await api.syncOrders();
      onUpdated();
    },
    onError: (err: Error) => setMessage(err.message || "Cancel failed"),
    onSettled: () => setBusyId(null),
  });

  if (loading && executions.length === 0) {
    return (
      <p className="text-sm text-muted-foreground py-6 text-center">
        {syncing ? "Syncing order status…" : "Loading…"}
      </p>
    );
  }

  if (executions.length === 0) {
    return (
      <div className="py-10 text-center text-muted-foreground">
        <ClipboardList className="h-8 w-8 mx-auto mb-2 opacity-40" />
        <p className="text-sm">No pending orders.</p>
        <p className="text-xs mt-1">
          Limit orders fill when market price reaches your limit. Buys with an order ID move to
          Completed — only open sell limits stay here.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-muted/40 text-muted-foreground text-xs uppercase tracking-wide">
              <th className="text-left py-2.5 px-3 font-medium">Option</th>
              <th className="text-center py-2.5 px-3 font-medium">Order</th>
              <th className="text-center py-2.5 px-3 font-medium">Price</th>
              <th className="text-left py-2.5 px-3 font-medium">Order ID</th>
              <th className="text-right py-2.5 px-3 font-medium">Qty</th>
              <th className="text-right py-2.5 px-3 font-medium">Limit</th>
              <th className="text-right py-2.5 px-3 font-medium">LTP</th>
              <th className="text-center py-2.5 px-3 font-medium">Status</th>
              <th className="text-center py-2.5 px-3 font-medium w-40">Action</th>
            </tr>
          </thead>
          <tbody>
            {executions.map((e) => {
              const liveLtp = resolveExecutionLtp(e, ltpCtx, undefined);
              const leg = pendingLeg(e);
              const entry = e.entry_price ?? e.price ?? 0;
              const defaultPrice =
                leg === "sell"
                  ? e.target_price ?? entry + targetPoints
                  : entry;
              const priceInput =
                priceEdits[e.id] ??
                String(defaultPrice > 0 ? Number(defaultPrice).toFixed(2) : "");

              return (
                <tr
                  key={e.id}
                  className="border-t border-border/60 hover:bg-muted/20 transition-colors"
                >
                  <td
                    className="py-3 px-3 font-mono text-xs max-w-[180px] truncate"
                    title={e.option_symbol ?? e.instrument_key}
                  >
                    {e.option_symbol ?? e.instrument_key}
                  </td>
                  <td className="py-3 px-3 text-center">
                    <Badge variant="outline" className="text-[10px]">
                      {orderTypeLabel(e.order_type)}
                    </Badge>
                  </td>
                  <td className="py-3 px-3 text-center">
                    <Badge variant="outline" className="text-[10px]">
                      {priceTypeLabel(e.price_type)}
                    </Badge>
                  </td>
                  <td className="py-3 px-3 font-mono text-[10px] text-muted-foreground max-w-[100px] truncate" title={e.order_id ?? ""}>
                    {e.order_id ?? "—"}
                  </td>
                  <td className="py-3 px-3 text-right">{e.quantity}</td>
                  <td className="py-3 px-3 text-right">
                    {e.price_type === "market" ? (
                      <span className="text-muted-foreground text-xs">Market</span>
                    ) : (
                      <input
                        type="number"
                        step="0.05"
                        min={0}
                        value={priceInput}
                        onChange={(ev) =>
                          setPriceEdits((s) => ({ ...s, [e.id]: ev.target.value }))
                        }
                        className="w-20 h-8 rounded-md border border-border bg-background px-2 text-xs text-right ml-auto block"
                      />
                    )}
                  </td>
                  <td className="py-3 px-3 text-right text-xs font-mono tabular-nums">
                    <SymbolLtp
                      symbol={e.option_symbol ?? e.instrument_key}
                      ltp={liveLtp}
                      className="justify-end text-xs"
                    />
                  </td>
                  <td className="py-3 px-3 text-center">
                    <Badge variant={statusVariant(e.status)} className="text-[10px]">
                      {statusLabel(e.status)}
                    </Badge>
                    {leg === "sell" &&
                      liveLtp != null &&
                      e.price != null &&
                      liveLtp < e.price && (
                        <p className="text-[10px] text-muted-foreground mt-1 max-w-[120px] mx-auto">
                          Waiting for LTP ≥ {formatCurrency(e.price)}
                        </p>
                      )}
                    {leg === "buy" &&
                      liveLtp != null &&
                      e.price != null &&
                      liveLtp > e.price && (
                        <p className="text-[10px] text-muted-foreground mt-1 max-w-[120px] mx-auto">
                          Waiting for LTP ≤ {formatCurrency(e.price)}
                        </p>
                      )}
                  </td>
                  <td className="py-3 px-3 text-center">
                    <div className="flex items-center justify-end gap-1">
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-8 text-[10px] px-2"
                          disabled={busyId === e.id}
                          onClick={() => {
                            const price = Number(priceInput);
                            if (!Number.isFinite(price) || price <= 0) {
                              setMessage("Enter a valid limit price above zero");
                              return;
                            }
                            if (leg === "sell") {
                              const err = validateSellPrice(price);
                              if (err) {
                                setMessage(err);
                                return;
                              }
                            }
                            setBusyId(e.id);
                            setMessage(null);
                            modifyMutation.mutate({ execution: e, leg, price });
                          }}
                        >
                          {busyId === e.id ? "…" : "Modify"}
                        </Button>
                        <Button
                          size="sm"
                          variant="destructive"
                          className="h-8 text-[10px] px-2"
                          disabled={busyId === e.id}
                          onClick={() => {
                            setBusyId(e.id);
                            setMessage(null);
                            cancelMutation.mutate({ execution: e, leg });
                          }}
                        >
                          {busyId === e.id ? "…" : "Cancel"}
                        </Button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {message && (
        <p
          className={cn(
            "text-xs px-1",
            message.includes("failed") ||
              message.includes("must") ||
              message.includes("Enter") ||
              message.includes("Cancel failed")
              ? "text-red-400"
              : "text-green-500"
          )}
        >
          {message}
        </p>
      )}
    </div>
  );
}

function OrdersTab({
  executions,
  loading,
  syncing,
  targetPoints,
  onUpdated,
}: {
  executions: TradeExecution[];
  loading: boolean;
  syncing?: boolean;
  targetPoints: number;
  onUpdated: () => void;
}) {
  const ltpCtx = useLiveLtpContext();
  const [priceEdits, setPriceEdits] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const sellMutation = useMutation({
    mutationFn: ({ id, target }: { id: string; target: number }) =>
      api.placeSellOrder(id, { targetPrice: target, priceType: "limit" }),
    onSuccess: async (result) => {
      if (result.status === "completed") {
        setMessage(
          result.order_id
            ? `Sell filled · ${result.order_id}`
            : "Sell order completed"
        );
      } else {
        setMessage(
          result.order_id
            ? `Sell placed · ${result.order_id} — open in Pending until limit is hit`
            : "Sell order placed — see Pending tab"
        );
      }
      await api.syncOrders();
      onUpdated();
    },
    onError: (err: Error) => setMessage(err.message || "Sell failed"),
    onSettled: () => setBusyId(null),
  });

  if (loading && executions.length === 0) {
    return (
      <p className="text-sm text-muted-foreground py-6 text-center">
        {syncing ? "Syncing…" : "Loading orders…"}
      </p>
    );
  }

  if (executions.length === 0) {
    return (
      <div className="py-10 text-center text-muted-foreground">
        <ClipboardList className="h-8 w-8 mx-auto mb-2 opacity-40" />
        <p className="text-sm">No completed buy orders yet.</p>
        <p className="text-xs mt-1">Completed buys appear here with a Sell action.</p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-muted/40 text-muted-foreground text-xs uppercase tracking-wide">
              <th className="text-left py-2.5 px-3 font-medium">Option</th>
              <th className="text-center py-2.5 px-3 font-medium">Order</th>
              <th className="text-left py-2.5 px-3 font-medium">Order ID</th>
              <th className="text-right py-2.5 px-3 font-medium">Qty</th>
              <th className="text-right py-2.5 px-3 font-medium">Price</th>
              <th className="text-right py-2.5 px-3 font-medium">LTP</th>
              <th className="text-center py-2.5 px-3 font-medium">Status</th>
              <th className="text-center py-2.5 px-3 font-medium w-44">Action</th>
            </tr>
          </thead>
          <tbody>
            {executions.map((e) => {
              const liveLtp = resolveExecutionLtp(e, ltpCtx, undefined);
              const entry = e.entry_price ?? e.price ?? 0;
              const placeSell = needsSellPlacement(e);
              const sellExecId = sellTargetExecutionId(e);
              const priceInput = resolveSellPriceInput(
                priceEdits,
                e.id,
                entry,
                targetPoints,
                e.target_price
              );

              return (
                <tr
                  key={e.id}
                  className="border-t border-border/60 hover:bg-muted/20 transition-colors"
                >
                  <td
                    className="py-3 px-3 font-mono text-xs max-w-[180px] truncate"
                    title={e.option_symbol ?? e.instrument_key}
                  >
                    {e.option_symbol ?? e.instrument_key}
                  </td>
                  <td className="py-3 px-3 text-center">
                    <Badge variant="outline" className="text-[10px]">
                      {orderTypeLabel(e.order_type)}
                    </Badge>
                  </td>
                  <td
                    className="py-3 px-3 font-mono text-[10px] text-muted-foreground max-w-[110px] truncate"
                    title={e.order_id ?? ""}
                  >
                    {e.order_id ?? "—"}
                  </td>
                  <td className="py-3 px-3 text-right">{e.quantity}</td>
                  <td className="py-3 px-3 text-right font-medium">
                    {formatCurrency(
                      e.order_type === "sell"
                        ? (e.target_price ?? e.price ?? entry)
                        : entry
                    )}
                  </td>
                  <td className="py-3 px-3 text-right text-xs font-mono tabular-nums">
                    <SymbolLtp
                      symbol={e.option_symbol ?? e.instrument_key}
                      ltp={liveLtp}
                      className="justify-end text-xs"
                    />
                  </td>
                  <td className="py-3 px-3 text-center">
                    <Badge variant={statusVariant(e.status)} className="text-[10px]">
                      {statusLabel(e.status)}
                    </Badge>
                    {e.target_price != null && !placeSell && (
                      <p className="text-[10px] text-muted-foreground mt-0.5">
                        Target {formatCurrency(e.target_price)}
                      </p>
                    )}
                  </td>
                  <td className="py-3 px-3 text-center">
                    {placeSell ? (
                      <div className="flex items-center justify-end gap-1">
                        <input
                          type="number"
                          step="0.05"
                          min={0}
                          value={priceInput}
                          onChange={(ev) =>
                            setPriceEdits((s) => ({ ...s, [e.id]: ev.target.value }))
                          }
                          className="w-16 h-8 rounded-md border border-border bg-background px-1.5 text-xs text-right"
                          title="Sell limit price"
                        />
                        <Button
                          type="button"
                          size="sm"
                          className="h-8 text-[10px] px-2"
                          disabled={busyId === e.id || sellMutation.isPending}
                          onClick={() => {
                            const target = Number(priceInput);
                            const err = validateSellPrice(target);
                            if (err) {
                              setMessage(err);
                              return;
                            }
                            setBusyId(e.id);
                            setMessage(null);
                            sellMutation.mutate({ id: sellExecId, target });
                          }}
                        >
                          {busyId === e.id ? "…" : "Sell"}
                        </Button>
                      </div>
                    ) : (
                      <span className="text-[10px] text-muted-foreground">
                        {e.pnl != null ? formatCurrency(e.pnl) : "—"}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {message && (
        <p
          className={cn(
            "text-xs px-1",
            message.includes("failed") ||
              message.includes("must be") ||
              message.includes("Enter a valid")
              ? "text-red-400"
              : "text-green-500"
          )}
        >
          {message}
        </p>
      )}
    </div>
  );
}
