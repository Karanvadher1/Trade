import { useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { formatNumber } from "@/lib/utils";

export function SetupsTable() {
  const { data: active = [] } = useQuery({ queryKey: ["setups-active"], queryFn: api.getActiveSetups, refetchInterval: 10000 });
  const { data: pending = [] } = useQuery({ queryKey: ["setups-pending"], queryFn: api.getPendingSetups, refetchInterval: 10000 });

  const renderTable = (setups: typeof active, title: string) => (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {setups.length === 0 ? (
          <p className="text-sm text-muted-foreground">No setups</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="text-left py-2">Dir</th>
                  <th className="text-left py-2">Asset</th>
                  <th className="text-left py-2">TF</th>
                  <th className="text-right py-2">High</th>
                  <th className="text-right py-2">Low</th>
                  <th className="text-right py-2">Candles</th>
                  <th className="text-left py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {setups.map((s) => (
                  <tr key={s.id} className="border-b border-border/50">
                    <td className="py-2">
                      <Badge variant={s.direction === "CE" ? "success" : "destructive"}>{s.direction}</Badge>
                    </td>
                    <td className="py-2 font-mono text-xs">{s.symbol}</td>
                    <td className="py-2">{s.timeframe}</td>
                    <td className="py-2 text-right">{formatNumber(s.setup_high)}</td>
                    <td className="py-2 text-right">{formatNumber(s.setup_low)}</td>
                    <td className="py-2 text-right">{s.candle_count}</td>
                    <td className="py-2">
                      <Badge variant="outline">{s.status}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      {renderTable(pending, "Pending Setups")}
      {renderTable(active, "Active Setups")}
    </div>
  );
}
