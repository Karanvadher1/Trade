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
  const { data, isLoading, isFetching } = useQuery({
    queryKey: ["auth-status"],
    queryFn: fetchAuthStatus,
    retry: false,
    staleTime: 0,
    refetchOnMount: "always",
  });

  if (isLoading || isFetching) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center text-muted-foreground text-sm">
        Checking authentication…
      </div>
    );
  }

  if (!isAppAccessAllowed(data)) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  return <>{children}</>;
}
