import { formatSymbolLtp } from "@/lib/instrumentKey";
import { cn } from "@/lib/utils";

interface Props {
  symbol: string | null | undefined;
  ltp: number | null | undefined;
  className?: string;
  symbolClassName?: string;
  ltpClassName?: string;
  /** Hide symbol when already shown elsewhere in the row */
  symbolOnly?: boolean;
}

export function SymbolLtp({
  symbol,
  ltp,
  className,
  symbolClassName,
  ltpClassName,
  symbolOnly = false,
}: Props) {
  const parts = formatSymbolLtp(symbol, ltp);

  if (symbolOnly) {
    return (
      <span className={cn("truncate tabular-nums", className)} title={parts.symbol}>
        {parts.symbol}
      </span>
    );
  }

  return (
    <span
      className={cn("inline-flex items-baseline gap-1.5 min-w-0 tabular-nums", className)}
      title={parts.combined}
    >
      <span className={cn("truncate max-w-[10rem] sm:max-w-[14rem]", symbolClassName)}>
        {parts.symbol}
      </span>
      <span className={cn("shrink-0 font-medium", ltpClassName)}>{parts.ltp}</span>
    </span>
  );
}
