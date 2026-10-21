import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { CheckCircle, AlertCircle, LogIn } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { useAppSettings } from "@/hooks/useAppSettings";

interface AuthStatus {
  authenticated: boolean;
  source: string | null;
  sandbox: boolean;
  paper_trading?: boolean;
  email?: string;
  expired?: boolean;
  api_access_blocked?: boolean;
  api_access_message?: string | null;
}

async function fetchAuthStatus(): Promise<AuthStatus> {
  const res = await fetch("/api/v1/auth/status");
  return res.json();
}

export function AuthStatus() {
  const { data: settings } = useAppSettings();
  const { data: auth } = useQuery({
    queryKey: ["auth-status"],
    queryFn: fetchAuthStatus,
    staleTime: 30_000,
    refetchInterval: 60_000,
  });

  if (!auth) return null;

  const isPaper =
    settings?.paper_trading !== false ||
    auth.paper_trading === true ||
    auth.sandbox === true;

  if (auth.authenticated) {
    if (auth.api_access_blocked && !isPaper) {
      return (
        <Link
          to="/login"
          className="flex items-center gap-2 h-8 px-3 rounded-md border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/15 transition-colors text-sm max-w-[14rem]"
          title={auth.api_access_message ?? "Upstox static IP not configured"}
        >
          <AlertCircle className="h-4 w-4 text-amber-500 shrink-0" />
          <span className="text-amber-600 dark:text-amber-400 font-medium truncate">
            IP blocked
          </span>
        </Link>
      );
    }

    return (
      <Link
        to="/login"
        className="flex items-center gap-2 h-8 px-3 rounded-md border border-success/30 bg-success/10 hover:bg-success/15 transition-colors text-sm"
        title="Manage Upstox connection"
      >
        <CheckCircle className="h-4 w-4 text-success shrink-0" />
        <span className="text-success font-medium hidden sm:inline">Connected</span>
        {(isPaper) ? (
          <Badge variant="outline" className="text-[10px] px-1.5 py-0 h-5 hidden md:inline-flex">
            Paper
          </Badge>
        ) : (
          <Badge
            variant="outline"
            className="text-[10px] px-1.5 py-0 h-5 hidden md:inline-flex border-primary/40 text-primary"
          >
            Live
          </Badge>
        )}
      </Link>
    );
  }

  return (
    <Link
      to="/login"
      className="inline-flex items-center justify-center gap-1.5 h-8 px-3 rounded-md text-sm font-medium bg-primary text-primary-foreground hover:bg-primary/90 transition-colors"
    >
      {auth.expired ? (
        <AlertCircle className="h-4 w-4" />
      ) : (
        <LogIn className="h-4 w-4" />
      )}
      {auth.expired ? "Reconnect" : "Login"}
    </Link>
  );
}
