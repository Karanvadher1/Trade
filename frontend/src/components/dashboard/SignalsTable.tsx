import { useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { api } from "@/api/client";
import { formatCurrency } from "@/lib/utils";

export function SignalsTable() {
  const { data: signals = [] } = useQuery({
    queryKey: ["signals"],
    queryFn: () => api.getSignals(false),
    refetchInterval: 10000,
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Triggered Signals</CardTitle>
      </CardHeader>
      <CardContent>
        {signals.length === 0 ? (
          <p className="text-sm text-muted-foreground">No signals yet</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="text-left py-2">Time</th>
                  <th className="text-left py-2">Dir</th>
                  <th className="text-left py-2">Option</th>
                  <th className="text-right py-2">Premium</th>
                  <th className="text-right py-2">Strength</th>
                  <th className="text-left py-2">Status</th>
                  <th className="text-left py-2">Action</th>
                </tr>
              </thead>
              <tbody>
                {signals.map((s) => (
                  <tr key={s.id} className="border-b border-border/50">
                    <td className="py-2 text-xs">{new Date(s.triggered_at).toLocaleTimeString("en-IN")}</td>
                    <td className="py-2">
                      <Badge variant={s.direction === "CE" ? "success" : "destructive"}>{s.direction}</Badge>
                    </td>
                    <td className="py-2 font-mono text-xs">{s.option_symbol}</td>
                    <td className="py-2 text-right">{formatCurrency(s.option_premium)}</td>
                    <td className="py-2 text-right">{s.signal_strength?.toFixed(1) ?? "—"}</td>
                    <td className="py-2"><Badge variant="outline">{s.status}</Badge></td>
                    <td className="py-2 text-xs">{s.user_action || "—"}</td>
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
