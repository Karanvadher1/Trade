import { memo, useCallback, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { StableSelect } from "@/components/ui/StableSelect";
import type { ChartPatternsMeta, MarketCapPreset } from "@/types";

export type PatternFilterState = {
  pattern: string;
  timeframe: string;
  /** Preset key from backend (e.g. any, lt_100, gte_1000). */
  marketCapPreset: string;
};

const FALLBACK_PRESETS: MarketCapPreset[] = [
  { key: "any", label: "Any", op: "any", value_cr: null },
  { key: "lt_1", label: "< ₹1 Cr", op: "lt", value_cr: 1 },
  { key: "lt_10", label: "< ₹10 Cr", op: "lt", value_cr: 10 },
  { key: "lt_50", label: "< ₹50 Cr", op: "lt", value_cr: 50 },
  { key: "lt_100", label: "< ₹100 Cr", op: "lt", value_cr: 100 },
  { key: "lt_500", label: "< ₹500 Cr", op: "lt", value_cr: 500 },
  { key: "lt_1000", label: "< ₹1,000 Cr", op: "lt", value_cr: 1000 },
  { key: "gt_10", label: "> ₹10 Cr", op: "gt", value_cr: 10 },
  { key: "gt_50", label: "> ₹50 Cr", op: "gt", value_cr: 50 },
  { key: "gt_100", label: "> ₹100 Cr", op: "gt", value_cr: 100 },
  { key: "gt_500", label: "> ₹500 Cr", op: "gt", value_cr: 500 },
  { key: "gt_1000", label: "> ₹1,000 Cr", op: "gt", value_cr: 1000 },
  { key: "gt_5000", label: "> ₹5,000 Cr", op: "gt", value_cr: 5000 },
  { key: "gt_20000", label: "> ₹20,000 Cr", op: "gt", value_cr: 20000 },
  { key: "btw_10_100", label: "> ₹10 Cr & < ₹100 Cr", op: "between", min_cr: 10, max_cr: 100 },
  { key: "btw_50_500", label: "> ₹50 Cr & < ₹500 Cr", op: "between", min_cr: 50, max_cr: 500 },
  { key: "btw_100_500", label: "> ₹100 Cr & < ₹500 Cr", op: "between", min_cr: 100, max_cr: 500 },
  { key: "btw_100_1000", label: "> ₹100 Cr & < ₹1,000 Cr", op: "between", min_cr: 100, max_cr: 1000 },
  { key: "btw_500_1000", label: "> ₹500 Cr & < ₹1,000 Cr", op: "between", min_cr: 500, max_cr: 1000 },
  { key: "btw_1000_5000", label: "> ₹1,000 Cr & < ₹5,000 Cr", op: "between", min_cr: 1000, max_cr: 5000 },
  { key: "btw_5000_20000", label: "> ₹5,000 Cr & < ₹20,000 Cr", op: "between", min_cr: 5000, max_cr: 20000 },
  { key: "btw_10000_50000", label: "> ₹10,000 Cr & < ₹50,000 Cr", op: "between", min_cr: 10000, max_cr: 50000 },
];

type Props = {
  meta: ChartPatternsMeta | undefined;
  initial: PatternFilterState;
  onApply: (state: PatternFilterState) => void;
};

const fieldClass =
  "w-full h-9 rounded-md border border-border bg-background px-2 text-sm text-foreground";

export function resolveMarketCapPreset(
  presets: MarketCapPreset[],
  key: string
): MarketCapPreset {
  return presets.find((p) => p.key === key) ?? presets[0] ?? FALLBACK_PRESETS[0];
}

export const PatternFilters = memo(function PatternFilters({ meta, initial, onApply }: Props) {
  const [local, setLocal] = useState(initial);
  const localRef = useRef(local);
  localRef.current = local;

  const patch = useCallback((p: Partial<PatternFilterState>) => {
    const next = { ...localRef.current, ...p };
    setLocal(next);
    localRef.current = next;
  }, []);

  const patterns = meta?.patterns ?? [{ key: "consolidation", name: "Consolidation" }];
  const timeframes = meta?.timeframes ?? ["15m", "1h", "1d"];
  const presets = meta?.market_cap_presets?.length
    ? meta.market_cap_presets
    : FALLBACK_PRESETS;

  return (
    <Card>
      <CardContent className="pt-4 grid gap-3 md:grid-cols-4 items-end">
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Pattern</span>
          <StableSelect
            className={fieldClass}
            value={local.pattern}
            onChange={(v) => patch({ pattern: v })}
          >
            {patterns.map((p) => (
              <option key={p.key} value={p.key}>
                {p.name}
              </option>
            ))}
          </StableSelect>
        </label>

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Timeframe</span>
          <StableSelect
            className={fieldClass}
            value={local.timeframe}
            onChange={(v) => patch({ timeframe: v })}
          >
            {timeframes.map((tf) => (
              <option key={tf} value={tf}>
                {tf}
              </option>
            ))}
          </StableSelect>
        </label>

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Market Cap</span>
          <StableSelect
            className={fieldClass}
            value={local.marketCapPreset}
            onChange={(v) => patch({ marketCapPreset: v })}
          >
            {presets.map((p) => (
              <option key={p.key} value={p.key}>
                {p.label}
              </option>
            ))}
          </StableSelect>
        </label>

        <div className="flex justify-end">
          <Button size="sm" onClick={() => onApply(localRef.current)}>
            Apply
          </Button>
        </div>
      </CardContent>
    </Card>
  );
});
