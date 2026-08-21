import type { ReactNode } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

/** Fixed height — panels must not grow when list content increases. */
export const DASHBOARD_PANEL_H = "h-[320px] lg:h-[360px]";

export const dashboardPanelLoadingClass =
  "flex-1 min-h-0 flex items-center justify-center text-xs text-muted-foreground";

export const dashboardPanelEmptyClass =
  "flex-1 min-h-0 flex flex-col items-center justify-center gap-1.5 text-center text-muted-foreground";

/** Scrollable list body — fills remaining panel height, then scrolls. */
export const dashboardPanelScrollClass =
  "flex-1 min-h-0 overflow-y-auto overflow-x-hidden overscroll-y-contain divide-y divide-border/50";

/** Wrap list + optional footer notice so height stays fixed. */
export function DashboardPanelListBody({
  notice,
  children,
}: {
  notice?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-1 min-h-0 flex-col overflow-hidden">
      {notice}
      <div className={dashboardPanelScrollClass}>{children}</div>
    </div>
  );
}

interface Props {
  title: string;
  count?: number;
  actions?: ReactNode;
  className?: string;
  bodyClassName?: string;
  id?: string;
  children: ReactNode;
}

export function DashboardPanel({
  title,
  count,
  actions,
  className,
  bodyClassName,
  id,
  children,
}: Props) {
  return (
    <Card
      id={id}
      className={cn(
        "flex flex-col overflow-hidden shadow-none border-border/60",
        DASHBOARD_PANEL_H,
        className
      )}
    >
      <CardHeader className="py-1.5 px-2.5 flex-row items-center justify-between space-y-0 shrink-0">
        <CardTitle className="text-xs font-semibold text-muted-foreground uppercase tracking-wide flex items-center gap-1.5">
          {title}
          {count != null && count > 0 && (
            <span className="text-[10px] font-normal tabular-nums text-foreground/70">
              {count}
            </span>
          )}
        </CardTitle>
        {actions}
      </CardHeader>
      <CardContent
        className={cn(
          "flex flex-1 min-h-0 flex-col overflow-hidden px-2 pb-2 pt-0",
          bodyClassName
        )}
      >
        {children}
      </CardContent>
    </Card>
  );
}
