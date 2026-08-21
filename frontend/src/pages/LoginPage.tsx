import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { CheckCircle, AlertCircle, Link2, LogOut, Shield } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface AuthStatus {
  authenticated: boolean;
  source: string | null;
  email?: string;
  expires_at?: string | null;
  expired?: boolean;
  paper_trading?: boolean;
  sandbox?: boolean;
  login_url?: string;
}

interface AuthConfig {
  client_id: string;
  redirect_uri: string;
  redirect_uri_hint: string;
  portal_url: string;
}

async function fetchAuthStatus(): Promise<AuthStatus> {
  const res = await fetch("/api/v1/auth/status");
  return res.json();
}

function formatExpiry(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function LoginPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [message, setMessage] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const [manualToken, setManualToken] = useState("");
  const [savingToken, setSavingToken] = useState(false);
  const queryClient = useQueryClient();

  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: ["auth-status"] });
  }, [queryClient]);

  const { data: auth, isLoading, isFetching, refetch } = useQuery({
    queryKey: ["auth-status"],
    queryFn: fetchAuthStatus,
    staleTime: 0,
    refetchOnMount: "always",
    refetchOnWindowFocus: true,
  });

  const { data: authConfig } = useQuery({
    queryKey: ["auth-config"],
    queryFn: async (): Promise<AuthConfig> => {
      const res = await fetch("/api/v1/auth/config");
      return res.json();
    },
  });

  useEffect(() => {
    if (searchParams.get("auth") === "success") {
      setMessage("Upstox connected successfully. Tokens saved to database.");
      searchParams.delete("auth");
      setSearchParams(searchParams, { replace: true });
      refetch();
      queryClient.invalidateQueries();
    }
  }, [searchParams, setSearchParams, refetch, queryClient]);

  const handleConnect = () => {
    window.location.href = "/api/v1/auth/upstox";
  };

  const handleSaveToken = async () => {
    if (!manualToken.trim()) return;
    setSavingToken(true);
    try {
      const res = await fetch("/api/v1/auth/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ access_token: manualToken.trim() }),
      });
      if (!res.ok) throw new Error("Failed to save token");
      setMessage("Access token saved to database.");
      setManualToken("");
      await refetch();
      queryClient.invalidateQueries();
    } catch {
      setMessage("Failed to save token.");
    } finally {
      setSavingToken(false);
    }
  };

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await fetch("/api/v1/auth/logout", { method: "POST" });
      setMessage("Disconnected. Tokens removed from database.");
      queryClient.setQueryData(["auth-status"], {
        authenticated: false,
        expired: false,
        source: null,
      });
      await refetch();
      queryClient.invalidateQueries();
    } finally {
      setLoggingOut(false);
    }
  };

  const showConnected = !isLoading && !isFetching && auth?.authenticated;
  const showDisconnected = !isLoading && !isFetching && !auth?.authenticated;

  return (
    <div className="p-6 max-w-lg mx-auto space-y-4">
      <div className="text-center mb-6">
        <Shield className="h-10 w-10 mx-auto text-primary mb-2" />
        <h1 className="text-2xl font-bold">Upstox Login</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Connect once — tokens are stored encrypted in the database
        </p>
      </div>

      {message && (
        <div className="flex items-center gap-2 px-3 py-2 rounded-md bg-success/10 border border-success/20 text-sm text-success">
          <CheckCircle className="h-4 w-4 shrink-0" />
          {message}
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2">
            Connection status
            {auth?.paper_trading && <Badge variant="outline">Paper trading</Badge>}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {(isLoading || isFetching) && (
            <p className="text-sm text-muted-foreground">Checking authentication…</p>
          )}

          {showConnected && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-success">
                <CheckCircle className="h-5 w-5" />
                <span className="font-medium">Connected to Upstox</span>
              </div>
              <dl className="text-sm space-y-1 text-muted-foreground">
                <div className="flex justify-between">
                  <dt>Account</dt>
                  <dd className="text-foreground">{auth.email ?? "—"}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>Token storage</dt>
                  <dd className="text-foreground">{auth.source ?? "database"}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>Expires</dt>
                  <dd className="text-foreground">{formatExpiry(auth.expires_at)}</dd>
                </div>
              </dl>
              <p className="text-xs text-muted-foreground">
                To switch accounts or refresh credentials, reconnect below or paste a new
                token.
              </p>
              <Button className="w-full" variant="secondary" onClick={handleConnect}>
                <Link2 className="h-4 w-4 mr-2" />
                Reconnect with Upstox
              </Button>
              <Button
                variant="outline"
                className="w-full"
                onClick={handleLogout}
                disabled={loggingOut}
              >
                <LogOut className="h-4 w-4 mr-2" />
                {loggingOut ? "Disconnecting…" : "Disconnect Upstox"}
              </Button>
            </div>
          )}

          {showDisconnected && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-warning">
                <AlertCircle className="h-5 w-5" />
                <span className="font-medium">Not connected</span>
              </div>
              <p className="text-sm text-muted-foreground">
                Without a token the chart uses demo candles. Connect Upstox to load real
                market data. Orders stay simulated while paper trading is enabled.
              </p>
              {auth?.expired && (
                <p className="text-sm text-destructive">Your token has expired — please reconnect.</p>
              )}
              <Button className="w-full" onClick={handleConnect}>
                <Link2 className="h-4 w-4 mr-2" />
                Connect with Upstox
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            {showConnected ? "Replace access token" : "Or paste access token"}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs text-muted-foreground">
            If you use Upstox Developer portal → <strong>Generate Token</strong>, paste it
            here. Same as your previous flow — stored encrypted in DB.
          </p>
          <textarea
            className="w-full min-h-[80px] rounded-md border border-border bg-background px-3 py-2 text-xs font-mono"
            placeholder="Paste access token from Upstox Developer Apps…"
            value={manualToken}
            onChange={(e) => setManualToken(e.target.value)}
          />
          <Button
            variant="outline"
            className="w-full"
            onClick={handleSaveToken}
            disabled={savingToken || !manualToken.trim()}
          >
            {savingToken ? "Saving…" : "Save token to database"}
          </Button>
        </CardContent>
      </Card>

      {authConfig && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Upstox app setup</CardTitle>
          </CardHeader>
          <CardContent className="text-xs space-y-2 text-muted-foreground">
            <p>
              In{" "}
              <a
                href={authConfig.portal_url}
                target="_blank"
                rel="noreferrer"
                className="text-primary hover:underline"
              >
                Upstox Developer Apps
              </a>
              , register this <strong className="text-foreground">Redirect URI</strong> exactly:
            </p>
            <code className="block p-2 rounded bg-secondary text-foreground break-all">
              {authConfig.redirect_uri}
            </code>
            <p>
              Client ID must match:{" "}
              <code className="text-foreground">{authConfig.client_id}</code>
            </p>
            <p className="text-warning">{authConfig.redirect_uri_hint}</p>
          </CardContent>
        </Card>
      )}

    </div>
  );
}
