import { useEffect, useRef } from "react";
import { lookupOptionLtp, useMarketStore } from "@/stores/marketStore";
import { formatNumber } from "@/lib/utils";
import { formatSymbolLtp } from "@/lib/instrumentKey";

/**
 * Imperative LTP paint — React re-renders here used to shift the timeframe
 * &lt;select&gt; and close its native popup on every tick.
 */
export function ChartSpotQuotes() {
  const niftyRef = useRef<HTMLSpanElement>(null);
  const ceRef = useRef<HTMLSpanElement>(null);
  const peRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const paint = () => {
      const s = useMarketStore.getState();
      const ceLtp =
        lookupOptionLtp(s.ceInstrumentKey ?? "", s.optionLtps) ?? s.cePremium;
      const peLtp =
        lookupOptionLtp(s.peInstrumentKey ?? "", s.optionLtps) ?? s.pePremium;

      if (niftyRef.current) {
        niftyRef.current.textContent =
          s.niftyPrice > 0 ? `NIFTY ${formatNumber(s.niftyPrice)}` : "NIFTY";
      }
      if (ceRef.current) {
        const parts = formatSymbolLtp(s.ceSymbol ?? "CE", ceLtp);
        ceRef.current.textContent = parts.combined;
        ceRef.current.title = parts.combined;
      }
      if (peRef.current) {
        const parts = formatSymbolLtp(s.peSymbol ?? "PE", peLtp);
        peRef.current.textContent = parts.combined;
        peRef.current.title = parts.combined;
      }
    };

    paint();
    return useMarketStore.subscribe(paint);
  }, []);

  return (
    <>
      <span
        ref={niftyRef}
        className="font-semibold text-sm text-foreground tabular-nums min-w-[7.5rem]"
      >
        NIFTY
      </span>
      <span
        ref={ceRef}
        className="text-xs text-green-500 font-medium tabular-nums min-w-[9rem] max-w-[40%] truncate"
      />
      <span
        ref={peRef}
        className="text-xs text-red-400 font-medium tabular-nums min-w-[9rem] max-w-[40%] truncate"
      />
    </>
  );
}
