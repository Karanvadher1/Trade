import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AvailableTradesPanel } from "@/components/dashboard/AvailableTradesPanel";
import { ClosedPositionsStrip } from "@/components/dashboard/ClosedPositionsStrip";
import { MarketPriceBar } from "@/components/dashboard/MarketPriceBar";
import { OptionChainPanel } from "@/components/dashboard/OptionChainPanel";
import { OpenPositionsPanel } from "@/components/dashboard/OpenPositionsPanel";
import { OrdersTabsPanel } from "@/components/dashboard/OrdersTabsPanel";
import { PlaceOrderDialog } from "@/components/dashboard/PlaceOrderDialog";
import { SetExitOrdersDialog } from "@/components/dashboard/SetExitOrdersDialog";
import type { PlaceOrderConfig } from "@/components/dashboard/placeOrderTypes";
import type { ExitOrdersConfig } from "@/components/dashboard/exitOrderTypes";
import { AlertToast } from "@/components/alerts/AlertToast";
import {
  ActionQueueProvider,
  useActionQueue,
} from "@/hooks/useActionQueue";
import { useAppSettings } from "@/hooks/useAppSettings";
import { api } from "@/api/client";

function DashboardBody() {
  const [orderConfig, setOrderConfig] = useState<PlaceOrderConfig | null>(null);
  const [exitConfig, setExitConfig] = useState<ExitOrdersConfig | null>(null);
  const { canPlaceOrders } = useActionQueue();

  const { data: settings } = useAppSettings();

  const { data: market } = useQuery({
    queryKey: ["market"],
    queryFn: api.getMarketOverview,
    staleTime: 60000,
  });

  const lotSize =
    settings?.nifty_lot_size ??
    market?.ce_option.lot_size ??
    market?.pe_option.lot_size ??
    65;
  const targetPoints = settings?.target_points ?? 15;
  const stopLossPoints = settings?.stop_loss_points ?? 15;

  return (
    <div className="w-full flex flex-col p-2 gap-2">
      <div className="rounded-lg border border-border/60 bg-card shadow-none overflow-hidden">
        <div className="grid grid-cols-1 md:grid-cols-2 items-stretch">
          <MarketPriceBar className="border-b md:border-b-0 md:border-r border-border/40" />
          <OptionChainPanel
            embedded
            depth={4}
            lotSize={lotSize}
            timeframe={settings?.timeframe ?? "3m"}
            canPlaceOrders={canPlaceOrders}
            onPlaceOrder={setOrderConfig}
          />
        </div>
      </div>

      <div className="grid grid-cols-12 gap-2 items-start">
        <AvailableTradesPanel
          className="col-span-12 lg:col-span-4 min-h-0"
          lotSize={lotSize}
          canPlaceOrders={canPlaceOrders}
          onPlaceOrder={setOrderConfig}
        />

        <OpenPositionsPanel
          className="col-span-12 lg:col-span-4 min-h-0"
          lotSize={lotSize}
          canPlaceOrders={canPlaceOrders}
          targetPoints={targetPoints}
          stopLossPoints={stopLossPoints}
          onPlaceOrder={setOrderConfig}
          onSetExitOrders={setExitConfig}
        />

        <OrdersTabsPanel
          className="col-span-12 lg:col-span-4 min-h-0"
          targetPoints={targetPoints}
          stopLossPoints={stopLossPoints}
          onSetExitOrders={setExitConfig}
        />
      </div>

      <ClosedPositionsStrip />

      <PlaceOrderDialog
        config={orderConfig}
        open={orderConfig != null}
        onClose={() => setOrderConfig(null)}
        canPlaceOrders={canPlaceOrders}
      />

      <SetExitOrdersDialog
        config={exitConfig}
        open={exitConfig != null}
        onClose={() => setExitConfig(null)}
        canPlaceOrders={canPlaceOrders}
      />

      <AlertToast />
    </div>
  );
}

export function Dashboard() {
  return (
    <ActionQueueProvider>
      <DashboardBody />
    </ActionQueueProvider>
  );
}
