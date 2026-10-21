import { useQuery } from "@tanstack/react-query";
import { Navigate, useLocation } from "react-router-dom";

interface AuthStatus {
  authenticated: boolean;
}

async function fetchAuthStatus(): Promise<AuthStatus & { paper_trading?: boolean; sandbox?: boolean }> {
  const res = await fetch("/api/v1/auth/status");
  if (!res.ok) return { authenticated: false };
  return res.json();
}

function isAppAccessAllowed(
  data: (AuthStatus & { paper_trading?: boolean; sandbox?: boolean }) | undefined
): boolean {
  if (!data) return false;
  return Boolean(data.authenticated || data.paper_trading || data.sandbox);
}

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  // select → primitive so background auth refetches don't re-render page children
  // (re-renders close native <select> menus).
  const { data: allowed, isLoading } = useQuery({
    queryKey: ["auth-status"],
    queryFn: fetchAuthStatus,
    retry: false,
    staleTime: 30_000,
    refetchOnMount: "always",
    select: isAppAccessAllowed,
  });

  // Only block on the initial load. Background refetches must NOT unmount children —
  // that destroyed the chart and reset zoom every ~60s (AuthStatus refetchInterval).
  if (isLoading) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center text-muted-foreground text-sm">
        Checking authentication…
      </div>
    );
  }

  if (!allowed) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  return <>{children}</>;
}
