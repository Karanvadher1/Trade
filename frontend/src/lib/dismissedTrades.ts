/** Persist dismissed available-trade keys so they stay off the list after refresh.

 * Identity is the setup *instance*: direction + timeframe + levels + breakout time.
 * Same chain at a later breakout can show again; the same instance cannot.
 */

const STORAGE_KEY = "trade-dismissed-available-v2";

type Listener = () => void;

let dismissed = new Set<string>();
const listeners = new Set<Listener>();

function load(): Set<string> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return new Set();
    return new Set(
      parsed.filter(
        (x): x is string =>
          typeof x === "string" &&
          x.length > 0 &&
          !x.startsWith("dir:")
      )
    );
  } catch {
    return new Set();
  }
}

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify([...dismissed]));
  } catch {
    // ignore quota / private mode
  }
}

function emit() {
  for (const l of listeners) l();
}

dismissed = load();

export function getDismissedTradeIds(): Set<string> {
  return dismissed;
}

/** Truncate ISO timestamps to the minute so slight API drift does not revive a card. */
export function normalizeBreakoutMinute(iso?: string | null): string | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) {
    const m = iso.match(/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})/);
    return m ? m[1] : null;
  }
  // Prefer the clock fields from the string when present so naive UTC API
  // timestamps ("…T04:27:00") are not shifted by the browser timezone.
  const m = iso.match(/^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2})/);
  if (m) return m[1].replace(" ", "T");
  return new Date(ms).toISOString().slice(0, 16);
}

function normalizeLevel(n?: number | null): string | null {
  if (n == null || !Number.isFinite(n)) return null;
  return n.toFixed(2);
}

/** Stable keys for one available-trade setup instance. */
export function availableTradeInstanceKeys(input: {
  direction?: string | null;
  timeframe?: string | null;
  optionSymbol?: string | null;
  breakoutAt?: string | null;
  setupHigh?: number | null;
  setupLow?: number | null;
}): string[] {
  const minute = normalizeBreakoutMinute(input.breakoutAt);
  if (!minute) return [];
  const keys: string[] = [];
  const dir = (input.direction ?? "").trim().toUpperCase();
  const tf = (input.timeframe ?? "").trim().toLowerCase();
  const sym = (input.optionSymbol ?? "").trim().toUpperCase();
  const high = normalizeLevel(input.setupHigh);
  const low = normalizeLevel(input.setupLow);
  if (dir && tf) keys.push(`inst:${dir}|${tf}|${minute}`);
  if (dir && tf && high && low) {
    keys.push(`lvls:${dir}|${tf}|${high}|${low}|${minute}`);
  }
  if (sym) keys.push(`occ:${sym}|${minute}`);
  return keys;
}

function breakoutFromItem(item: {
  signal?: { triggered_at?: string } | null;
  setup?: {
    breakout_at?: string | null;
    confirmed_at?: string | null;
    detected_at?: string;
    setup_high?: number;
    setup_low?: number;
  } | null;
  breakoutAt?: string | null;
}): string | null {
  return (
    item.breakoutAt ??
    item.setup?.breakout_at ??
    item.signal?.triggered_at ??
    item.setup?.confirmed_at ??
    item.setup?.detected_at ??
    null
  );
}

/** Dismiss every stable key for this available-trade card. */
export function dismissAvailableTradeKeys(keys: {
  itemId?: string | null;
  signalId?: string | null;
  setupId?: string | null;
  direction?: string | null;
  timeframe?: string | null;
  optionSymbol?: string | null;
  breakoutAt?: string | null;
  setupHigh?: number | null;
  setupLow?: number | null;
}) {
  const next = new Set(dismissed);
  let changed = false;
  const add = (k: string | null | undefined) => {
    if (!k || next.has(k)) return;
    next.add(k);
    changed = true;
  };
  add(keys.itemId ?? null);
  if (keys.signalId) add(`signal-${keys.signalId}`);
  if (keys.setupId) add(`setup-${keys.setupId}`);
  for (const k of availableTradeInstanceKeys(keys)) add(k);
  if (!changed) return;
  dismissed = next;
  persist();
  emit();
}

export function isAvailableTradeDismissed(item: {
  id: string;
  signalId?: string;
  setup?: {
    id?: string;
    breakout_at?: string | null;
    confirmed_at?: string | null;
    detected_at?: string;
    setup_high?: number;
    setup_low?: number;
  } | null;
  signal?: { triggered_at?: string; option_symbol?: string } | null;
  direction: string;
  timeframe: string;
  optionSymbol?: string;
  breakoutAt?: string | null;
}): boolean {
  if (dismissed.has(item.id)) return true;
  if (item.signalId && dismissed.has(`signal-${item.signalId}`)) return true;
  if (item.setup?.id && dismissed.has(`setup-${item.setup.id}`)) return true;
  const optionSymbol =
    item.optionSymbol ?? item.signal?.option_symbol ?? null;
  for (const k of availableTradeInstanceKeys({
    direction: item.direction,
    timeframe: item.timeframe,
    optionSymbol,
    breakoutAt: breakoutFromItem(item),
    setupHigh: item.setup?.setup_high,
    setupLow: item.setup?.setup_low,
  })) {
    if (dismissed.has(k)) return true;
  }
  return false;
}

export function subscribeDismissedTrades(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
