import { useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { formatCurrency } from "@/lib/utils";

function statusVariant(
  status: string
): "default" | "destructive" | "outline" {
  if (status === "completed") return "default";
  if (status === "cancelled") return "destructive";
  return "outline";
}

export function ExecutionsTable() {
  const { data: executions = [] } = useQuery({
    queryKey: ["executions"],
    queryFn: () => api.getExecutions(true),
    staleTime: 0,
    gcTime: 0,
    refetchInterval: 2000,
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Executed Trades</CardTitle>
      </CardHeader>
      <CardContent>
        {executions.length === 0 ? (
          <p className="text-sm text-muted-foreground">No executions yet</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="text-left py-2">Time</th>
                  <th className="text-left py-2">Order ID</th>
                  <th className="text-right py-2">Qty</th>
                  <th className="text-right py-2">Price</th>
                  <th className="text-left py-2">Order</th>
                  <th className="text-left py-2">Price type</th>
                  <th className="text-left py-2">Status</th>
                  <th className="text-right py-2">PnL</th>
                </tr>
              </thead>
              <tbody>
                {executions.map((e) => (
                  <tr key={e.id} className="border-b border-border/50">
                    <td className="py-2 text-xs">{new Date(e.executed_at).toLocaleTimeString("en-IN")}</td>
                    <td className="py-2 font-mono text-xs">{e.order_id || "—"}</td>
                    <td className="py-2 text-right">{e.quantity}</td>
                    <td className="py-2 text-right">{e.price ? formatCurrency(e.price) : "—"}</td>
                    <td className="py-2">
                      <Badge variant="outline" className="capitalize">
                        {e.order_type}
                      </Badge>
                    </td>
                    <td className="py-2">
                      <Badge variant="outline" className="capitalize">
                        {e.price_type}
                      </Badge>
                    </td>
                    <td className="py-2">
                      <Badge variant={statusVariant(e.status)} className="capitalize">
                        {e.status}
                      </Badge>
                    </td>
                    <td className="py-2 text-right">{e.pnl != null ? formatCurrency(e.pnl) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
