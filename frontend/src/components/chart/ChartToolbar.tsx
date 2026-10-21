import { memo, useCallback } from "react";
import { Link } from "react-router-dom";
import { Maximize2, Minimize2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { StableSelect } from "@/components/ui/StableSelect";
import { ChartSpotQuotes } from "@/components/chart/ChartSpotQuotes";

const CHART_TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m"] as const;
export type ChartTimeframe = (typeof CHART_TIMEFRAMES)[number];
export { CHART_TIMEFRAMES };

const SELECT_CLASS =
  "h-8 rounded-md border border-border bg-background px-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const TimeframeSelect = memo(function TimeframeSelect({
  timeframe,
  disabled,
  onChange,
}: {
  timeframe: ChartTimeframe;
  disabled: boolean;
  onChange: (tf: ChartTimeframe) => void;
}) {
  return (
    <StableSelect
      value={timeframe}
      disabled={disabled}
      className={SELECT_CLASS}
      aria-label="Chart timeframe"
      onChange={(v) => onChange(v as ChartTimeframe)}
    >
      {CHART_TIMEFRAMES.map((tf) => (
        <option key={tf} value={tf}>
          {tf}
        </option>
      ))}
    </StableSelect>
  );
});

type Props = {
  timeframe: ChartTimeframe;
  onTimeframeChange: (tf: ChartTimeframe) => void;
  selectDisabled: boolean;
  showMockBadge: boolean;
  isFullscreen: boolean;
  onToggleFullscreen: () => void;
};

/** Toolbar chrome — spot quotes live separately so LTP ticks never touch the select. */
export const ChartToolbar = memo(function ChartToolbar({
  timeframe,
  onTimeframeChange,
  selectDisabled,
  showMockBadge,
  isFullscreen,
  onToggleFullscreen,
}: Props) {
  const onSelect = useCallback(
    (tf: ChartTimeframe) => onTimeframeChange(tf),
    [onTimeframeChange]
  );

  return (
    <div
      className={`flex items-center justify-between gap-3 shrink-0 border-b border-border ${
        isFullscreen ? "px-3 py-2" : "px-4 py-2"
      }`}
    >
      <div className="flex items-center gap-2 flex-wrap min-w-0">
        <ChartSpotQuotes />
        <TimeframeSelect
          timeframe={timeframe}
          disabled={selectDisabled}
          onChange={onSelect}
        />
        {showMockBadge && (
          <Link to="/login">
            <Badge variant="warning" className="cursor-pointer hover:opacity-90">
              No token — connect Upstox
            </Badge>
          </Link>
        )}
      </div>
      <Button
        variant="outline"
        size="sm"
        className="shrink-0"
        onClick={onToggleFullscreen}
        title={isFullscreen ? "Exit fullscreen" : "Fullscreen"}
      >
        {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
      </Button>
    </div>
  );
});
