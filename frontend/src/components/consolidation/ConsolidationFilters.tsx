import { memo, useCallback, useEffect, useRef, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StableSelect } from "@/components/ui/StableSelect";

export type ConsolidationFilterState = {
  timeframe: string;
  minScore: number | "custom";
  customScore: string;
  capCategory: string;
  capMin: string;
  capMax: string;
  durationPreset: number | "any" | "custom";
  customDuration: string;
  rangeMin: string;
  rangeMax: string;
  minVolume: string;
  pressure: string;
  sortBy: string;
  sortDir: "asc" | "desc";
  perPage: number;
};

type Props = {
  timeframes: string[];
  initial: ConsolidationFilterState;
  onCommit: (state: ConsolidationFilterState) => void;
};

const fieldClass =
  "w-full h-9 rounded-md border border-border bg-background px-2 text-sm text-foreground";

/**
 * Owns filter UI state locally so list/quote polling on the parent never
 * re-renders these selects (native menus close on any owner re-render).
 */
export const ConsolidationFilters = memo(function ConsolidationFilters({
  timeframes,
  initial,
  onCommit,
}: Props) {
  const [local, setLocal] = useState(initial);
  const localRef = useRef(local);
  localRef.current = local;
  const commitTimer = useRef<number | null>(null);

  const commitNow = useCallback(
    (next: ConsolidationFilterState) => {
      setLocal(next);
      localRef.current = next;
      onCommit(next);
    },
    [onCommit]
  );

  const commitTextSoon = useCallback(
    (patch: Partial<ConsolidationFilterState>) => {
      const next = { ...localRef.current, ...patch };
      setLocal(next);
      localRef.current = next;
      if (commitTimer.current != null) window.clearTimeout(commitTimer.current);
      commitTimer.current = window.setTimeout(() => {
        onCommit(localRef.current);
        commitTimer.current = null;
      }, 300);
    },
    [onCommit]
  );

  useEffect(() => {
    return () => {
      if (commitTimer.current != null) window.clearTimeout(commitTimer.current);
    };
  }, []);

  return (
    <Card>
      <CardHeader className="py-3">
        <CardTitle className="text-base">Filters</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-3 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Timeframe</span>
          <StableSelect
            className={fieldClass}
            value={local.timeframe}
            onChange={(v) => commitNow({ ...localRef.current, timeframe: v })}
          >
            {timeframes.map((tf) => (
              <option key={tf} value={tf}>
                {tf}
              </option>
            ))}
          </StableSelect>
        </label>

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Score</span>
          <StableSelect
            className={fieldClass}
            value={local.minScore === "custom" ? "custom" : String(local.minScore)}
            onChange={(v) =>
              commitNow({
                ...localRef.current,
                minScore: v === "custom" ? "custom" : Number(v),
              })
            }
          >
            <option value="70">70+</option>
            <option value="80">80+</option>
            <option value="90">90+</option>
            <option value="custom">Custom</option>
          </StableSelect>
        </label>
        {local.minScore === "custom" && (
          <label className="text-xs space-y-1">
            <span className="text-muted-foreground">Min score</span>
            <input
              className={fieldClass}
              value={local.customScore}
              onChange={(e) => commitTextSoon({ customScore: e.target.value })}
            />
          </label>
        )}

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Market Cap</span>
          <StableSelect
            className={fieldClass}
            value={local.capCategory}
            onChange={(v) => commitNow({ ...localRef.current, capCategory: v })}
          >
            <option value="All">All</option>
            <option value="Large Cap">Large Cap</option>
            <option value="Mid Cap">Mid Cap</option>
            <option value="Small Cap">Small Cap</option>
            <option value="Micro Cap">Micro Cap</option>
            <option value="Unknown">Unknown</option>
          </StableSelect>
        </label>

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Cap min (Cr)</span>
          <input
            className={fieldClass}
            value={local.capMin}
            onChange={(e) => commitTextSoon({ capMin: e.target.value })}
            placeholder="e.g. 500"
          />
        </label>
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Cap max (Cr)</span>
          <input
            className={fieldClass}
            value={local.capMax}
            onChange={(e) => commitTextSoon({ capMax: e.target.value })}
            placeholder="e.g. 20000"
          />
        </label>

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Duration</span>
          <StableSelect
            className={fieldClass}
            value={String(local.durationPreset)}
            onChange={(v) =>
              commitNow({
                ...localRef.current,
                durationPreset: v === "any" || v === "custom" ? v : Number(v),
              })
            }
          >
            <option value="any">Any</option>
            <option value="30">30 minutes+</option>
            <option value="60">1 hour+</option>
            <option value="120">2 hours+</option>
            <option value="240">4 hours+</option>
            <option value="375">1 day+</option>
            <option value="custom">Custom</option>
          </StableSelect>
        </label>
        {local.durationPreset === "custom" && (
          <label className="text-xs space-y-1">
            <span className="text-muted-foreground">Min minutes</span>
            <input
              className={fieldClass}
              value={local.customDuration}
              onChange={(e) => commitTextSoon({ customDuration: e.target.value })}
            />
          </label>
        )}

        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Range % min</span>
          <input
            className={fieldClass}
            value={local.rangeMin}
            onChange={(e) => commitTextSoon({ rangeMin: e.target.value })}
          />
        </label>
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Range % max</span>
          <input
            className={fieldClass}
            value={local.rangeMax}
            onChange={(e) => commitTextSoon({ rangeMax: e.target.value })}
          />
        </label>
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Min avg volume</span>
          <input
            className={fieldClass}
            value={local.minVolume}
            onChange={(e) => commitTextSoon({ minVolume: e.target.value })}
          />
        </label>
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Pressure</span>
          <StableSelect
            className={fieldClass}
            value={local.pressure}
            onChange={(v) => commitNow({ ...localRef.current, pressure: v })}
          >
            <option value="All">All</option>
            <option value="neutral">Neutral</option>
            <option value="bullish_pressure">Bullish pressure</option>
            <option value="bearish_pressure">Bearish pressure</option>
          </StableSelect>
        </label>
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Sort</span>
          <StableSelect
            className={fieldClass}
            value={`${local.sortBy}:${local.sortDir}`}
            onChange={(v) => {
              const [b, d] = v.split(":");
              commitNow({
                ...localRef.current,
                sortBy: b,
                sortDir: (d as "asc" | "desc") || "desc",
              });
            }}
          >
            <option value="score:desc">Score ↓</option>
            <option value="score:asc">Score ↑</option>
            <option value="market_cap:desc">Market Cap ↓</option>
            <option value="current_price:desc">Price ↓</option>
            <option value="range_width_percent:asc">Range % ↑</option>
            <option value="duration_minutes:desc">Duration ↓</option>
            <option value="avg_volume:desc">Volume ↓</option>
            <option value="support_distance:asc">Support distance ↑</option>
            <option value="resistance_distance:asc">Resistance distance ↑</option>
          </StableSelect>
        </label>
        <label className="text-xs space-y-1">
          <span className="text-muted-foreground">Per page</span>
          <StableSelect
            className={fieldClass}
            value={String(local.perPage)}
            onChange={(v) =>
              commitNow({ ...localRef.current, perPage: Number(v) })
            }
          >
            {[20, 50, 100].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </StableSelect>
        </label>
      </CardContent>
    </Card>
  );
});
