export interface ExitOrdersConfig {
  executionId: string;
  symbol: string;
  direction: string;
  entryPrice: number;
  quantity: number;
  lotSize: number;
  ltp?: number | null;
  defaultTargetPrice?: number;
  defaultStopLossPrice?: number;
}
