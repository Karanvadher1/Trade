/** Background broker sync — keep conservative to avoid Upstox rate limits. */
export const TRADING_POLL_MS = 15_000;
/** Faster poll only while orders are open at broker. */
export const TRADING_POLL_ACTIVE_MS = 6_000;
export const TRADING_STALE_TIME = 5_000;
