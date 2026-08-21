import { BrowserRouter, Routes, Route, NavLink, Navigate } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { LayoutDashboard, Settings, BarChart3 } from "lucide-react";
import { Dashboard } from "@/pages/Dashboard";
import { SettingsPage } from "@/pages/SettingsPage";
import { ChartPage } from "@/pages/ChartPage";
import { LoginPage } from "@/pages/LoginPage";
import { AuthStatus } from "@/components/dashboard/AuthStatus";
import { TradingModeToggle } from "@/components/dashboard/TradingModeToggle";
import { RequireAuth } from "@/components/RequireAuth";
import { ThemeToggle } from "@/components/ThemeToggle";
import { LiveProviders } from "@/live/LiveProviders";
import { cn } from "@/lib/utils";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 5_000,
      gcTime: 5 * 60_000,
      refetchOnWindowFocus: true,
      refetchOnReconnect: true,
    },
  },
});

function Layout({ children }: { children: React.ReactNode }) {
  const navItems = [
    { to: "/", icon: LayoutDashboard, label: "Dashboard" },
    { to: "/chart", icon: BarChart3, label: "Chart" },
    { to: "/settings", icon: Settings, label: "Settings" },
  ];

  return (
    <div className="min-h-screen flex">
      <aside className="w-56 border-r border-border bg-card p-4 flex flex-col shrink-0">
        <div className="mb-8">
          <h2 className="font-bold text-lg">Trade Alert</h2>
          <p className="text-xs text-muted-foreground">NIFTY Options</p>
        </div>
        <nav className="space-y-1 flex-1">
          {navItems.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2 px-3 py-2 rounded-md text-sm transition-colors",
                  isActive ? "bg-primary/20 text-primary" : "text-muted-foreground hover:bg-secondary"
                )
              }
            >
              <Icon className="h-4 w-4" />
              {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-12 shrink-0 border-b border-border bg-card/80 backdrop-blur-sm px-4 flex items-center justify-between gap-2">
          <TradingModeToggle />
          <div className="flex items-center gap-2">
            <ThemeToggle compact />
            <AuthStatus />
          </div>
        </header>
        <main className="flex-1 overflow-auto">{children}</main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <LiveProviders>
        <Layout>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              path="/"
              element={
                <RequireAuth>
                  <Dashboard />
                </RequireAuth>
              }
            />
            <Route
              path="/settings"
              element={
                <RequireAuth>
                  <SettingsPage />
                </RequireAuth>
              }
            />
            <Route
              path="/chart"
              element={
                <RequireAuth>
                  <ChartPage />
                </RequireAuth>
              }
            />
            <Route path="*" element={<Navigate to="/login" replace />} />
          </Routes>
        </Layout>
        </LiveProviders>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
