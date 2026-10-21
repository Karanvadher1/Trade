import type {
  ChartSetupOverlay,
  ChartSignalOverlay,
  PositionItem,
  TradeExecution,
  BuyChecklistItem,
} from "@/types";

export type ActionItemType =
  | "signal"
  | "in_position"
  | "pending_order"
  | "broker_position";

export interface ActionItemBase {
  id: string;
  priority: number;
  type: ActionItemType;
  direction: string;
  optionSymbol: string;
  timeframe: string;
}

export interface SignalActionItem extends ActionItemBase {
  type: "signal";
  signalId?: string;
  isSetupOnly?: boolean;
  strikePrice: number | null;
  setup: ChartSetupOverlay;
  signal?: ChartSignalOverlay;
  entryPrice: number;
  currentLtp: number | null;
  breakoutLabel: string;
  breakoutTitle: string;
  buyChecklist?: BuyChecklistItem[];
}

export interface InPositionActionItem extends ActionItemBase {
  type: "in_position";
  execution: TradeExecution;
  executionId: string;
  entryPrice: number;
  currentLtp: number | null;
  quantity: number;
  unrealizedPnl: number | null;
  suggestedTarget: number;
  /** When the long was purchased (buy fill time). */
  purchasedAt: string | null;
}

export interface PendingOrderActionItem extends ActionItemBase {
  type: "pending_order";
  execution: TradeExecution;
  executionId: string;
  leg: "buy" | "sell";
  limitPrice: number | null;
  currentLtp: number | null;
  quantity: number;
}

export interface BrokerPositionActionItem extends ActionItemBase {
  type: "broker_position";
  position: PositionItem;
  executionId: string;
  entryPrice: number | null;
  currentLtp: number | null;
  quantity: number;
  unrealizedPnl: number | null;
  /** When the long was purchased (linked buy fill time when known). */
  purchasedAt: string | null;
}

export type ActionItem =
  | SignalActionItem
  | InPositionActionItem
  | PendingOrderActionItem
  | BrokerPositionActionItem;

export interface TodayStats {
  completed: number;
  cancelled: number;
  pnl: number | null;
}
