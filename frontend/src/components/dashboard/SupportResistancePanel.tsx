import { useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { formatNumber } from "@/lib/utils";

const levelColors: Record<string, string> = {
  strong_support: "text-success",
  weak_support: "text-success/70",
  strong_resistance: "text-destructive",
  weak_resistance: "text-destructive/70",
};

export function SupportResistancePanel() {
  const { data: levels, isLoading, isError, error } = useQuery({
    queryKey: ["sr-levels"],
    queryFn: api.getSupportResistance,
    refetchInterval: 60000,
  });

  const rows = levels ?? [];
  const supports = rows.filter((l) => l.level_type.includes("support")).reverse();
  const resistances = rows.filter((l) => l.level_type.includes("resistance"));

  const emptyMessage = isLoading
    ? "Loading…"
    : isError
      ? (error as Error).message || "Failed to load levels"
      : "No levels detected yet";

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Support & Resistance</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <h4 className="text-sm font-medium text-success mb-2">Support</h4>
            {supports.length === 0 ? (
              <p className={`text-xs ${isError ? "text-destructive" : "text-muted-foreground"}`}>
                {emptyMessage}
              </p>
            ) : (
              supports.map((l, i) => (
                <div key={i} className="flex justify-between items-center py-1 text-sm">
                  <span className={levelColors[l.level_type]}>{formatNumber(l.price)}</span>
                  <Badge variant="outline" className="text-xs">
                    {l.level_type.replace("_", " ")} ({l.touch_count})
                  </Badge>
                </div>
              ))
            )}
          </div>
          <div>
            <h4 className="text-sm font-medium text-destructive mb-2">Resistance</h4>
            {resistances.length === 0 ? (
              <p className={`text-xs ${isError ? "text-destructive" : "text-muted-foreground"}`}>
                {emptyMessage}
              </p>
            ) : (
              resistances.map((l, i) => (
                <div key={i} className="flex justify-between items-center py-1 text-sm">
                  <span className={levelColors[l.level_type]}>{formatNumber(l.price)}</span>
                  <Badge variant="outline" className="text-xs">
                    {l.level_type.replace("_", " ")} ({l.touch_count})
                  </Badge>
                </div>
              ))
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
