/** Background broker sync — keep conservative to avoid Upstox rate limits. */
export const TRADING_POLL_MS = 12_000;
/** Faster poll while orders are open — options fills must not lag. */
export const TRADING_POLL_ACTIVE_MS = 2_000;
export const TRADING_STALE_TIME = 3_000;
