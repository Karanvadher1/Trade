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
  const { symbol: sym, ltp: ltpText } = formatSymbolLtp(symbol, ltp);

  if (symbolOnly) {
    return (
      <span className={cn("truncate tabular-nums", className)} title={sym}>
        {sym}
      </span>
    );
  }

  return (
    <span
      className={cn("inline-flex items-baseline gap-1.5 min-w-0 tabular-nums", className)}
      title={formatSymbolLtp(symbol, ltp).combined}
    >
      <span className={cn("truncate max-w-[10rem] sm:max-w-[14rem]", symbolClassName)}>
        {sym}
      </span>
      <span className={cn("shrink-0 font-medium", ltpClassName)}>{ltpText}</span>
    </span>
  );
}
