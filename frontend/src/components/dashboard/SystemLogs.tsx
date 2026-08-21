import { useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/api/client";

export function SystemLogs() {
  const { data } = useQuery({ queryKey: ["logs"], queryFn: api.getLogs, refetchInterval: 30000 });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">System Logs</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="space-y-1 max-h-40 overflow-y-auto font-mono text-xs">
          {(data?.logs || []).map((log, i) => (
            <div key={i} className="flex gap-2">
              <span className="text-muted-foreground shrink-0">{log.timestamp}</span>
              <span className={log.level === "ERROR" ? "text-destructive" : "text-primary"}>
                [{log.level}]
              </span>
              <span>{log.message}</span>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
