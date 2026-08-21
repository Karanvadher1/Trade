import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/api/client";
import { useAppSettings } from "@/hooks/useAppSettings";
import type { AppSettings } from "@/types";

const FILTER_LABELS: Record<string, string> = {
  vwap: "VWAP Filter",
  ema: "EMA Trend Filter",
  volume: "Volume Filter",
  atr: "ATR Filter",
  breadth: "Market Breadth Filter",
  vix: "India VIX Filter",
  sr_distance: "S/R Distance Filter",
};

const AUTO_SAVE_MS = 600;

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { data: settings, isLoading } = useAppSettings();
  const [form, setForm] = useState<Partial<AppSettings>>({});
  const [saveState, setSaveState] = useState<"idle" | "pending" | "saved" | "error">("idle");

  const saveMutation = useMutation({
    mutationFn: (data: Partial<AppSettings>) => api.updateSettings(data),
    onSuccess: (data) => {
      queryClient.setQueryData(["settings"], data);
      setForm({});
      setSaveState("saved");
    },
    onError: () => setSaveState("error"),
  });

  useEffect(() => {
    if (!settings || Object.keys(form).length === 0) return;
    setSaveState("pending");
    const timer = window.setTimeout(() => {
      saveMutation.mutate({ ...settings, ...form });
    }, AUTO_SAVE_MS);
    return () => window.clearTimeout(timer);
  }, [form, settings]);

  if (isLoading || !settings) return <div className="p-6">Loading settings...</div>;

  const current = { ...settings, ...form };

  const update = (key: keyof AppSettings, value: unknown) => {
    setSaveState("pending");
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const toggleFilter = (key: string) => {
    const enabled = current.filters_enabled ?? {};
    const filters = { ...enabled, [key]: !enabled[key] };
    update("filters_enabled", filters);
  };

  const saveHint =
    saveState === "pending" || saveMutation.isPending
      ? "Saving…"
      : saveState === "saved"
        ? "Saved"
        : saveState === "error"
          ? "Save failed — retry by editing a field"
          : "Changes save automatically";

  return (
    <div className="p-6 max-w-3xl mx-auto space-y-6">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-bold">Settings</h1>
        <p className="text-xs text-muted-foreground">{saveHint}</p>
      </div>

      <Card>
        <CardHeader><CardTitle>Strategy</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="text-sm text-muted-foreground">Timeframe</label>
              <select
                value={current.timeframe}
                onChange={(e) => update("timeframe", e.target.value)}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background"
              >
                <option value="1m">1 Minute</option>
                <option value="3m">3 Minute</option>
                <option value="5m">5 Minute</option>
              </select>
            </div>
            <div>
              <label className="text-sm text-muted-foreground">CE ITM Depth</label>
              <input
                type="number" min={1} max={10}
                value={current.ce_itm_depth}
                onChange={(e) => update("ce_itm_depth", Number(e.target.value))}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background"
              />
            </div>
            <div>
              <label className="text-sm text-muted-foreground">PE ITM Depth</label>
              <input
                type="number" min={1} max={10}
                value={current.pe_itm_depth}
                onChange={(e) => update("pe_itm_depth", Number(e.target.value))}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background"
              />
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Automation</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              className="mt-1 rounded"
              checked={current.auto_execute_trades !== false}
              onChange={(e) => update("auto_execute_trades", e.target.checked)}
            />
            <span>
              <span className="text-sm font-medium block">Auto-execute trades</span>
              <span className="text-xs text-muted-foreground">
                When on: approved setup signals buy automatically (1 trade per setup),
                then place Target and SL from the points below. You can still buy,
                modify, or cancel manually anytime.
              </span>
            </span>
          </label>
          <p className="text-xs text-muted-foreground">
            Target / Stop loss points below are used for automatic exits after a
            buy fill. Change them here, or adjust individual pending orders from
            the Orders panel.
          </p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Risk Management</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="text-sm text-muted-foreground">Daily Max Trades</label>
              <input type="number" min={1} value={current.daily_max_trades}
                onChange={(e) => update("daily_max_trades", Number(e.target.value))}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background" />
            </div>
            <div>
              <label className="text-sm text-muted-foreground">Daily Loss Limit (₹)</label>
              <input type="number" min={0} value={current.daily_loss_limit}
                onChange={(e) => update("daily_loss_limit", Number(e.target.value))}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background" />
            </div>
            <div>
              <label className="text-sm text-muted-foreground">Signal Cooldown (seconds)</label>
              <input type="number" min={0} value={current.signal_cooldown_seconds}
                onChange={(e) => update("signal_cooldown_seconds", Number(e.target.value))}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background" />
            </div>
            <div>
              <label className="text-sm text-muted-foreground">Target Points</label>
              <input type="number" value={current.target_points ?? ""}
                onChange={(e) => update("target_points", e.target.value ? Number(e.target.value) : null)}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background" />
              <p className="text-[11px] text-muted-foreground mt-1">
                Auto target = entry + these points
              </p>
            </div>
            <div>
              <label className="text-sm text-muted-foreground">Stop Loss Points</label>
              <input type="number" value={current.stop_loss_points ?? ""}
                onChange={(e) => update("stop_loss_points", e.target.value ? Number(e.target.value) : null)}
                className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background" />
              <p className="text-[11px] text-muted-foreground mt-1">
                Auto SL = entry − these points
              </p>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>AI Filters (Plugin Modules)</CardTitle></CardHeader>
        <CardContent>
          <div className="space-y-2">
            {Object.entries(FILTER_LABELS).map(([key, label]) => (
              <label key={key} className="flex items-center gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={current.filters_enabled?.[key] ?? false}
                  onChange={() => toggleFilter(key)}
                  className="rounded"
                />
                <span className="text-sm">{label}</span>
              </label>
            ))}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Notifications</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <div>
            <label className="text-sm text-muted-foreground">Telegram Chat ID</label>
            <input type="text" value={current.telegram_chat_id ?? ""}
              onChange={(e) => update("telegram_chat_id", e.target.value || null)}
              className="w-full mt-1 px-3 py-2 rounded-md border border-border bg-background" />
          </div>
          <div className="space-y-2">
            {["desktop", "browser", "telegram", "whatsapp"].map((ch) => (
              <label key={ch} className="flex items-center gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={(current.notification_channels ?? []).includes(ch)}
                  onChange={() => {
                    const existing = current.notification_channels ?? [];
                    const channels = existing.includes(ch)
                      ? existing.filter((c) => c !== ch)
                      : [...existing, ch];
                    update("notification_channels", channels);
                  }}
                  className="rounded"
                  disabled={ch === "whatsapp"}
                />
                <span className="text-sm capitalize">{ch}{ch === "whatsapp" ? " (coming soon)" : ""}</span>
              </label>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
