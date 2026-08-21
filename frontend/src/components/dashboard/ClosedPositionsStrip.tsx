import { useMemo } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useActionQueue } from "@/hooks/useActionQueue";
import {
  buildClosedRoundTrips,
  closedRoundTripCloseIso,
  closedRoundTripPrices,
  partitionClosedRoundTrips,
  type ClosedRoundTrip,
} from "@/lib/tradeUtils";
import { cn, formatCurrency, formatIstTime } from "@/lib/utils";

function ClosedTripRow({ trip }: { trip: ClosedRoundTrip }) {
  const { buy, sell, realizedPnl } = trip;
  const { buyPrice, sellPrice } = closedRoundTripPrices(trip);
  const startTime = formatIstTime(buy.executed_at);
  const endTime = sell ? formatIstTime(sell.executed_at) : null;
  const closeTime = formatIstTime(closedRoundTripCloseIso(trip));

  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 py-2 text-xs min-w-0">
      <span
        className={cn(
          "font-semibold shrink-0",
          buy.direction === "CE" ? "text-green-500" : "text-red-400"
        )}
      >
        {buy.direction}
      </span>
      <span
        className="font-mono truncate min-w-0 flex-1"
        title={buy.option_symbol ?? ""}
      >
        {buy.option_symbol ?? buy.instrument_key}
      </span>
      {buy.sandbox && (
        <span className="text-[10px] text-amber-600 dark:text-amber-400 shrink-0">
          Paper
        </span>
      )}
      {buyPrice != null && sellPrice != null && (
        <span className="text-muted-foreground shrink-0 hidden sm:inline">
          {formatCurrency(buyPrice)} → {formatCurrency(sellPrice)}
        </span>
      )}
      <span className="text-muted-foreground shrink-0">×{buy.quantity}</span>
      <span className="text-muted-foreground shrink-0" title={closeTime}>
        {endTime ? `${startTime}–${endTime}` : startTime}
      </span>
      {realizedPnl != null && (
        <span
          className={cn(
            "font-semibold shrink-0 ml-auto tabular-nums",
            realizedPnl >= 0 ? "text-green-500" : "text-red-400"
          )}
        >
          {realizedPnl >= 0 ? "+" : ""}
          {formatCurrency(realizedPnl)}
        </span>
      )}
    </div>
  );
}

function ClosedSection({
  title,
  trips,
  emptyLabel,
}: {
  title: string;
  trips: ClosedRoundTrip[];
  emptyLabel: string;
}) {
  return (
    <div className="min-w-0 flex flex-col">
      <div className="flex items-center gap-1.5 px-0.5 pb-1">
        <h3 className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h3>
        {trips.length > 0 && (
          <span className="text-[10px] tabular-nums text-foreground/70">
            {trips.length}
          </span>
        )}
      </div>
      {trips.length === 0 ? (
        <p className="text-xs text-muted-foreground py-2 text-center">{emptyLabel}</p>
      ) : (
        <div className="divide-y divide-border/50">
          {trips.map((trip) => (
            <ClosedTripRow key={trip.buy.id} trip={trip} />
          ))}
        </div>
      )}
    </div>
  );
}

export function ClosedPositionsStrip() {
  const { executions } = useActionQueue();

  const { system, manual } = useMemo(() => {
    const closed = buildClosedRoundTrips(executions);
    return partitionClosedRoundTrips(closed);
  }, [executions]);

  const total = system.length + manual.length;

  return (
    <Card className="flex flex-col shadow-none border-border/60">
      <CardHeader className="py-1.5 px-2.5 flex-row items-center space-y-0">
        <CardTitle className="text-xs font-semibold text-muted-foreground uppercase tracking-wide flex items-center gap-1.5">
          Closed positions
          {total > 0 && (
            <span className="text-[10px] font-normal tabular-nums text-foreground/70">
              {total}
            </span>
          )}
          <span className="text-[10px] font-normal normal-case tracking-normal">
            today
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="px-2 pb-2 pt-0">
        {total === 0 ? (
          <p className="text-xs text-muted-foreground py-3 text-center">
            No closed positions today.
          </p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 md:gap-4">
            <ClosedSection
              title="System closed"
              trips={system}
              emptyLabel="No system-closed trades today."
            />
            <ClosedSection
              title="Manual closed"
              trips={manual}
              emptyLabel="No manual-closed trades today."
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
