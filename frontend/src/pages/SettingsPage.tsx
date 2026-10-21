import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { StableSelect } from "@/components/ui/StableSelect";
import { api } from "@/api/client";
import { useAppSettings } from "@/hooks/useAppSettings";
import { cn } from "@/lib/utils";
import type { AppSettings } from "@/types";

const AUTO_SAVE_MS = 600;

type NumberKey = {
  [K in keyof AppSettings]-?: AppSettings[K] extends number | null | undefined ? K : never;
}[keyof AppSettings];

function savedNumberText(
  settings: AppSettings,
  form: Partial<AppSettings>,
  key: NumberKey
): string {
  const value = (form[key] !== undefined ? form[key] : settings[key]) as
    | number
    | null
    | undefined;
  return value == null || Number.isNaN(value) ? "" : String(value);
}

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { data: settings, isLoading } = useAppSettings();
  const [form, setForm] = useState<Partial<AppSettings>>({});
  /** In-progress text for number inputs so clearing/editing does not snap back. */
  const [numberDrafts, setNumberDrafts] = useState<Partial<Record<NumberKey, string>>>({});
  const [saveState, setSaveState] = useState<"idle" | "pending" | "saved" | "error">("idle");
  const formRef = useRef(form);
  formRef.current = form;

  const saveMutation = useMutation({
    mutationFn: (data: Partial<AppSettings>) => api.updateSettings(data),
    onSuccess: (data) => {
      queryClient.setQueryData(["settings"], data);
      // Drop only keys that match the saved response so mid-edit drafts stay.
      setForm((prev) => {
        const next: Partial<AppSettings> = { ...prev };
        for (const key of Object.keys(prev) as (keyof AppSettings)[]) {
          if (JSON.stringify(prev[key]) === JSON.stringify(data[key])) {
            delete next[key];
          }
        }
        return next;
      });
      setNumberDrafts((prev) => {
        const next = { ...prev };
        for (const key of Object.keys(prev) as NumberKey[]) {
          const saved = data[key];
          const draft = prev[key];
          if (draft === undefined) continue;
          if (draft.trim() === "") continue;
          const n = Number(draft);
          if (Number.isFinite(n) && saved === n) delete next[key];
        }
        return next;
      });
      setSaveState("saved");
    },
    onError: () => setSaveState("error"),
  });

  useEffect(() => {
    if (!settings || Object.keys(form).length === 0) return;
    setSaveState("pending");
    const snapshot = { ...form };
    const timer = window.setTimeout(() => {
      // Skip save if form moved on (effect cleanup handles that); use snapshot.
      saveMutation.mutate({ ...settings, ...snapshot });
    }, AUTO_SAVE_MS);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- save when form changes only
  }, [form]);

  if (isLoading || !settings) {
    return <div className="h-full p-6">Loading settings...</div>;
  }

  const current = { ...settings, ...form };

  const update = (key: keyof AppSettings, value: unknown) => {
    setSaveState("pending");
    setForm((prev) => ({ ...prev, [key]: value as never }));
  };

  const numberValue = (key: NumberKey): string => {
    if (Object.prototype.hasOwnProperty.call(numberDrafts, key)) {
      return numberDrafts[key] ?? "";
    }
    return savedNumberText(settings, form, key);
  };

  const onNumberChange = (key: NumberKey, raw: string) => {
    setNumberDrafts((prev) => ({ ...prev, [key]: raw }));
    const trimmed = raw.trim();
    // Empty / incomplete — keep draft only; do not save or restore yet.
    if (trimmed === "" || trimmed === "-" || trimmed === ".") {
      return;
    }
    const n = Number(trimmed);
    if (!Number.isFinite(n)) return;
    update(key, n);
  };

  const onNumberBlur = (key: NumberKey) => {
    const draft = numberDrafts[key];
    if (draft === undefined) return;
    const trimmed = draft.trim();
    if (trimmed === "" || !Number.isFinite(Number(trimmed))) {
      // Restore displayed value from last saved/form state.
      setNumberDrafts((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      return;
    }
    const n = Number(trimmed);
    if (formRef.current[key] !== n) {
      update(key, n);
    }
    setNumberDrafts((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
  };

  const saveHint =
    saveState === "pending" || saveMutation.isPending
      ? "Saving…"
      : saveState === "saved"
        ? "Saved"
        : saveState === "error"
          ? "Save failed — retry by editing a field"
          : "Changes save automatically";

  const numberInputClass =
    "w-full h-9 mt-1 rounded-md border border-border bg-background px-2 text-sm";
  const selectInputClass =
    "w-full h-9 mt-1 rounded-md border border-border bg-background px-2 text-sm";

  const sectionCard = "flex flex-col min-h-0 overflow-hidden";
  const sectionHeader = "px-4 py-3 shrink-0";
  const sectionBody = "px-4 pb-4 pt-0 flex-1 overflow-auto space-y-3";

  return (
    <div className="h-full min-h-0 flex flex-col p-4 gap-3">
      <div className="flex items-center justify-between gap-4 shrink-0">
        <h1 className="text-xl font-bold">Settings</h1>
        <p className="text-xs text-muted-foreground">{saveHint}</p>
      </div>

      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 lg:grid-rows-2 gap-3">
        {/* Strategy */}
        <Card className={cn(sectionCard, "lg:col-span-3 lg:row-span-1")}>
          <CardHeader className={sectionHeader}>
            <CardTitle className="text-base">Strategy</CardTitle>
          </CardHeader>
          <CardContent className={sectionBody}>
            <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-1 gap-3">
              <div>
                <label className="text-sm text-muted-foreground">Timeframe</label>
                <StableSelect
                  value={current.timeframe}
                  onChange={(v) => update("timeframe", v)}
                  className={selectInputClass}
                >
                  <option value="1m">1 Minute</option>
                  <option value="3m">3 Minute</option>
                  <option value="5m">5 Minute</option>
                </StableSelect>
              </div>
              <div>
                <label className="text-sm text-muted-foreground">CE ITM Depth</label>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={numberValue("ce_itm_depth")}
                  onChange={(e) => onNumberChange("ce_itm_depth", e.target.value)}
                  onBlur={() => onNumberBlur("ce_itm_depth")}
                  className={numberInputClass}
                />
              </div>
              <div>
                <label className="text-sm text-muted-foreground">PE ITM Depth</label>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={numberValue("pe_itm_depth")}
                  onChange={(e) => onNumberChange("pe_itm_depth", e.target.value)}
                  onBlur={() => onNumberBlur("pe_itm_depth")}
                  className={numberInputClass}
                />
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Automation */}
        <Card className={cn(sectionCard, "lg:col-span-3 lg:row-span-1")}>
          <CardHeader className={sectionHeader}>
            <CardTitle className="text-base">Automation</CardTitle>
          </CardHeader>
          <CardContent className={sectionBody}>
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
                  CE/PE buys fire within 3 min after dual confirm closes (1 per
                  breakout). Miss-retry in that window. A later retest after
                  Target/SL is a new trade. Manual buy still works.
                </span>
              </span>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-sm text-muted-foreground">Target Points</label>
                <input
                  type="number"
                  value={numberValue("target_points")}
                  onChange={(e) => onNumberChange("target_points", e.target.value)}
                  onBlur={() => onNumberBlur("target_points")}
                  className={numberInputClass}
                />
                <p className="text-[11px] text-muted-foreground mt-1">
                  Auto target = entry + these points
                </p>
              </div>
              <div>
                <label className="text-sm text-muted-foreground">Stop Loss Points</label>
                <input
                  type="number"
                  value={numberValue("stop_loss_points")}
                  onChange={(e) => onNumberChange("stop_loss_points", e.target.value)}
                  onBlur={() => onNumberBlur("stop_loss_points")}
                  className={numberInputClass}
                />
                <p className="text-[11px] text-muted-foreground mt-1">
                  Auto SL = entry − these points
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Risk — tall right column */}
        <Card className={cn(sectionCard, "lg:col-span-6 lg:row-span-2")}>
          <CardHeader className={sectionHeader}>
            <CardTitle className="text-base">Risk Management</CardTitle>
          </CardHeader>
          <CardContent className={sectionBody}>
            <div className="grid grid-cols-2 xl:grid-cols-3 gap-3">
              <div>
                <label className="text-sm text-muted-foreground">Daily Max Trades</label>
                <input
                  type="number"
                  min={1}
                  value={numberValue("daily_max_trades")}
                  onChange={(e) => onNumberChange("daily_max_trades", e.target.value)}
                  onBlur={() => onNumberBlur("daily_max_trades")}
                  className={numberInputClass}
                />
              </div>
              <div>
                <label className="text-sm text-muted-foreground">Daily Loss Limit (₹)</label>
                <input
                  type="number"
                  min={0}
                  value={numberValue("daily_loss_limit")}
                  onChange={(e) => onNumberChange("daily_loss_limit", e.target.value)}
                  onBlur={() => onNumberBlur("daily_loss_limit")}
                  className={numberInputClass}
                />
              </div>
              <div>
                <label className="text-sm text-muted-foreground">Signal Cooldown (s)</label>
                <input
                  type="number"
                  min={0}
                  value={numberValue("signal_cooldown_seconds")}
                  onChange={(e) =>
                    onNumberChange("signal_cooldown_seconds", e.target.value)
                  }
                  onBlur={() => onNumberBlur("signal_cooldown_seconds")}
                  className={numberInputClass}
                />
              </div>
              <div>
                <label className="text-sm text-muted-foreground">
                  Target side R/S (points)
                </label>
                <input
                  type="number"
                  min={0}
                  step={1}
                  value={numberValue("sr_min_setup_sr_gap_points")}
                  onChange={(e) =>
                    onNumberChange("sr_min_setup_sr_gap_points", e.target.value)
                  }
                  onBlur={() => onNumberBlur("sr_min_setup_sr_gap_points")}
                  className={numberInputClass}
                />
                <p className="text-[11px] text-muted-foreground mt-1">
                  Min gap to target side (CE → resistance, PE → support).
                </p>
              </div>
              <div className="col-span-2 xl:col-span-2">
                <label className="text-sm text-muted-foreground">
                  Setup side R/S (points)
                </label>
                <input
                  type="number"
                  min={0}
                  step={1}
                  value={numberValue("sr_max_favorable_sr_gap_points")}
                  onChange={(e) =>
                    onNumberChange("sr_max_favorable_sr_gap_points", e.target.value)
                  }
                  onBlur={() => onNumberBlur("sr_max_favorable_sr_gap_points")}
                  className={numberInputClass}
                />
                <p className="text-[11px] text-muted-foreground mt-1">
                  Max distance to setup side (CE near support, PE near resistance).
                </p>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Notifications */}
        <Card className={cn(sectionCard, "lg:col-span-3 lg:row-span-1")}>
          <CardHeader className={sectionHeader}>
            <CardTitle className="text-base">Notifications</CardTitle>
          </CardHeader>
          <CardContent className={sectionBody}>
            <div>
              <label className="text-sm text-muted-foreground">Telegram Chat ID</label>
              <input
                type="text"
                value={current.telegram_chat_id ?? ""}
                onChange={(e) => update("telegram_chat_id", e.target.value || null)}
                className={numberInputClass}
              />
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              {["desktop", "browser", "telegram", "whatsapp"].map((ch) => (
                <label key={ch} className="flex items-center gap-2 cursor-pointer">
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
                  <span className="text-sm capitalize">
                    {ch}
                    {ch === "whatsapp" ? " (soon)" : ""}
                  </span>
                </label>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
