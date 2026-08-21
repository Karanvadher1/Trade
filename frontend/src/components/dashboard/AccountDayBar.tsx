import { Card, CardContent } from "@/components/ui/card";
import { useActionQueue } from "@/hooks/useActionQueue";
import { cn, formatCurrency } from "@/lib/utils";

function Stat({
  label,
  value,
  positive,
}: {
  label: string;
  value: string;
  positive?: boolean | null;
}) {
  return (
    <div className="flex flex-col gap-0.5 min-w-0 flex-1">
      <span className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
        {label}
      </span>
      <span
        className={cn(
          "text-lg font-semibold tabular-nums truncate",
          positive == null
            ? "text-foreground"
            : positive
              ? "text-green-500"
              : "text-red-400"
        )}
      >
        {value}
      </span>
    </div>
  );
}

export function AccountDayBar() {
  const { accountDay } = useActionQueue();

  const opening =
    accountDay?.opening_equity != null
      ? formatCurrency(accountDay.opening_equity)
      : "—";

  const pnlValue = accountDay?.today_pnl;
  const pnlText =
    pnlValue != null
      ? `${pnlValue >= 0 ? "+" : ""}${formatCurrency(pnlValue)}`
      : "—";

  const pnlPositive = pnlValue == null ? null : pnlValue >= 0;

  return (
    <Card
      className={cn(
        "shadow-none border-primary/25 bg-primary/[0.07]",
        "ring-1 ring-inset ring-primary/15"
      )}
    >
      <CardContent className="p-3">
        <div className="flex items-stretch gap-3 sm:gap-4">
          <div className="flex-1 min-w-0 rounded-md bg-background/40 px-3 py-2 ring-1 ring-inset ring-border/40">
            <Stat label="Opening balance" value={opening} />
          </div>
          <div
            className={cn(
              "flex-1 min-w-0 rounded-md px-3 py-2 ring-1 ring-inset",
              pnlPositive == null
                ? "bg-background/40 ring-border/40"
                : pnlPositive
                  ? "bg-green-500/[0.08] ring-green-500/25"
                  : "bg-red-400/[0.08] ring-red-400/25"
            )}
          >
            <Stat
              label="Today PnL"
              value={pnlText}
              positive={pnlPositive}
            />
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
