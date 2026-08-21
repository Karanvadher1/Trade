import type { ChartSetupOverlay, ChartSignalOverlay } from "@/types";

export type OrderSide = "buy" | "sell";

export type PlaceOrderSource =
  | {
      kind: "signal";
      signalId: string;
      signal?: ChartSignalOverlay;
      setup?: ChartSetupOverlay;
    }
  | {
      kind: "breakout";
      direction: "CE" | "PE";
      niftyLtp: number;
      timeframe: string;
      setupId?: string;
      instrumentKey?: string;
      optionSymbol?: string;
    }
  | {
      kind: "sell";
      executionId: string;
    };

export interface PlaceOrderConfig {
  symbol: string;
  direction: string;
  strike?: number | null;
  ltp?: number | null;
  defaultSide: OrderSide;
  allowedSides: OrderSide[];
  defaultQuantity: number;
  maxQuantity?: number;
  lotSize: number;
  suggestedSellPrice?: number;
  source: PlaceOrderSource;
}
