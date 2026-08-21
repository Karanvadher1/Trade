# NIFTY Options Trade Alert System — Architecture

## 1. Executive Summary

A production-ready, modular trading alert platform that monitors NIFTY 50 and ITM options via Upstox APIs, detects 3-candle reversal breakout setups, generates actionable alerts, and executes orders **only after explicit user confirmation**.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              CLIENT LAYER                                   │
│  React + TypeScript + TailwindCSS + ShadCN UI                               │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────────────┐  │
│  │Dashboard │ │ Alerts   │ │ Settings │ │ Charts   │ │ BUY NOW / IGNORE │  │
│  └────┬─────┘ └────┬─────┘ └────┬─────┘ └────┬─────┘ └────────┬─────────┘  │
└───────┼────────────┼────────────┼────────────┼──────────────────┼────────────┘
        │            │            │            │                  │
        ▼            ▼            ▼            ▼                  ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           API GATEWAY (FastAPI)                             │
│  REST: /api/v1/*          WebSocket: /ws/market, /ws/alerts, /ws/logs       │
│  Auth middleware │ Rate limiting │ CORS │ Dependency Injection container    │
└─────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         APPLICATION SERVICES                                │
│  ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────────────────┐   │
│  │ Market Monitor  │ │ Strategy Engine │ │ Alert Engine                │   │
│  │ Service         │ │ (CE/PE setups)  │ │ (popup, notify, cooldown)   │   │
│  └────────┬────────┘ └────────┬────────┘ └──────────────┬──────────────┘   │
│  ┌────────┴────────┐ ┌────────┴────────┐ ┌──────────────┴──────────────┐   │
│  │ Option Selector │ │ S/R Engine      │ │ Order Execution Service     │   │
│  │ Service         │ │ (swing levels)  │ │ (user-confirmed only)       │   │
│  └─────────────────┘ └─────────────────┘ └─────────────────────────────┘   │
│  ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────────────────┐   │
│  │ Risk Manager    │ │ Notification    │ │ Filter Plugin Registry      │   │
│  │ Service         │ │ Service         │ │ (future AI filters)         │   │
│  └─────────────────┘ └─────────────────┘ └─────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         DOMAIN / CORE LAYER                                 │
│  Entities: Candle, OptionCandle, TradeSetup, TradeSignal, TradeExecution    │
│  Value Objects: Timeframe, StrikeSelection, SupportResistanceLevel           │
│  Strategy Interfaces: ISetupDetector, IConfirmationChecker, IFilterPlugin  │
│  Events: SetupDetected, SignalTriggered, OrderExecuted, RiskLimitBreached   │
└─────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                      INFRASTRUCTURE LAYER                                   │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────────┐  │
│  │ Upstox API   │ │ PostgreSQL   │ │ Redis        │ │ APScheduler      │  │
│  │ Client       │ │ (SQLAlchemy) │ │ (cache/pub)  │ │ (jobs, cleanup)  │  │
│  └──────────────┘ └──────────────┘ └──────────────┘ └──────────────────┘  │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐                        │
│  │ Telegram Bot │ │ Web Push     │ │ Audit Logger │                        │
│  └──────────────┘ └──────────────┘ └──────────────┘                        │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Design Principles

| Principle | Implementation |
|-----------|----------------|
| Clean Architecture | Domain logic isolated from FastAPI, Upstox, DB |
| Repository Pattern | `ICandleRepository`, `ITradeSignalRepository`, etc. |
| Dependency Injection | FastAPI `Depends()` + `Container` for service wiring |
| Async-first | `asyncio`, `asyncpg`, `httpx`, WebSocket streams |
| Plugin Architecture | `IFilterPlugin` registry for future AI filters |
| Configuration-driven | All strategy params in DB `settings` + `.env` |
| Event-driven alerts | Domain events → Alert Engine → multi-channel notify |

---

## 3. Project Structure

```
Trade/
├── docker-compose.yml
├── .env.example
├── README.md
├── docs/
│   ├── ARCHITECTURE.md          # This document
│   ├── LOCAL_DEVELOPMENT.md
│   └── PRODUCTION_DEPLOYMENT.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── container.py              # DI container
│   │   ├── api/
│   │   │   ├── v1/
│   │   │   │   ├── router.py
│   │   │   │   ├── market.py
│   │   │   │   ├── signals.py
│   │   │   │   ├── orders.py
│   │   │   │   ├── settings.py
│   │   │   │   └── support_resistance.py
│   │   │   └── websocket/
│   │   │       ├── market_ws.py
│   │   │       └── alerts_ws.py
│   │   ├── core/
│   │   │   ├── domain/
│   │   │   │   ├── entities/
│   │   │   │   ├── value_objects/
│   │   │   │   ├── events/
│   │   │   │   └── enums.py
│   │   │   ├── interfaces/
│   │   │   │   ├── repositories.py
│   │   │   │   ├── strategy.py
│   │   │   │   ├── filters.py
│   │   │   │   └── notifications.py
│   │   │   └── exceptions.py
│   │   ├── infrastructure/
│   │   │   ├── database/
│   │   │   │   ├── models.py
│   │   │   │   ├── session.py
│   │   │   │   └── repositories/
│   │   │   ├── upstox/
│   │   │   │   ├── client.py
│   │   │   │   ├── auth.py
│   │   │   │   ├── market_data.py
│   │   │   │   └── orders.py
│   │   │   ├── redis/
│   │   │   │   └── cache.py
│   │   │   └── notifications/
│   │   │       ├── telegram.py
│   │   │       ├── browser.py
│   │   │       └── desktop.py
│   │   ├── services/
│   │   │   ├── market_monitor.py
│   │   │   ├── option_selector.py
│   │   │   ├── strategy_engine.py
│   │   │   ├── support_resistance.py
│   │   │   ├── alert_engine.py
│   │   │   ├── order_execution.py
│   │   │   ├── risk_manager.py
│   │   │   └── filter_registry.py
│   │   ├── strategy/
│   │   │   ├── base.py
│   │   │   ├── ce_strategy.py
│   │   │   ├── pe_strategy.py
│   │   │   ├── candle_analyzer.py
│   │   │   └── signal_scorer.py
│   │   ├── filters/                  # Future plugin modules
│   │   │   ├── base.py
│   │   │   ├── vwap_filter.py        # Design stub
│   │   │   ├── ema_filter.py
│   │   │   ├── volume_filter.py
│   │   │   ├── atr_filter.py
│   │   │   ├── breadth_filter.py
│   │   │   ├── vix_filter.py
│   │   │   └── sr_distance_filter.py
│   │   └── scheduler/
│   │       └── jobs.py
│   └── tests/
│       ├── unit/
│       └── integration/
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── vite.config.ts
    ├── tailwind.config.js
    └── src/
        ├── App.tsx
        ├── main.tsx
        ├── api/
        ├── hooks/
        ├── components/
        │   ├── ui/                   # ShadCN
        │   ├── dashboard/
        │   ├── alerts/
        │   ├── settings/
        │   └── charts/
        ├── pages/
        ├── stores/
        └── types/
```

---

## 4. Database Schema

### 4.1 Entity Relationship Diagram

```
users ─────────────┬──────── settings (1:1 per user)
                   │
                   ├──────── trade_executions
                   ├──────── notifications
                   └──────── audit_logs

candles (NIFTY)          option_candles (CE/PE)
     │                          │
     └──── trade_setups ────────┘
                │
                ▼
          trade_signals ────── trade_executions
                │
                ▼
          notifications
```

### 4.2 Table Definitions

#### `users`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| email | VARCHAR(255) UNIQUE | |
| upstox_user_id | VARCHAR(100) | |
| access_token_encrypted | TEXT | Fernet encrypted |
| refresh_token_encrypted | TEXT | |
| token_expires_at | TIMESTAMPTZ | |
| is_active | BOOLEAN | |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `settings`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| user_id | UUID FK → users | UNIQUE |
| timeframe | ENUM('1m','3m','5m') | Default: 3m |
| ce_itm_depth | INTEGER | Default: 1 |
| pe_itm_depth | INTEGER | Default: 1 |
| daily_max_trades | INTEGER | Default: 5 |
| daily_loss_limit | DECIMAL | INR |
| signal_cooldown_seconds | INTEGER | Default: 300 |
| market_open_time | TIME | 09:15 IST |
| market_close_time | TIME | 15:30 IST |
| target_points | DECIMAL | |
| stop_loss_points | DECIMAL | |
| filters_enabled | JSONB | `{"vwap": false, "ema": false, ...}` |
| telegram_chat_id | VARCHAR(100) | |
| notification_channels | JSONB | `["desktop","browser","telegram"]` |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `candles` (NIFTY underlying)
| Column | Type | Notes |
|--------|------|-------|
| id | BIGSERIAL PK | |
| symbol | VARCHAR(20) | NIFTY |
| timeframe | VARCHAR(5) | 1m, 3m, 5m |
| timestamp | TIMESTAMPTZ | Candle open time |
| open | DECIMAL(12,2) | |
| high | DECIMAL(12,2) | |
| low | DECIMAL(12,2) | |
| close | DECIMAL(12,2) | |
| volume | BIGINT | |
| UNIQUE | (symbol, timeframe, timestamp) | |

#### `option_candles`
| Column | Type | Notes |
|--------|------|-------|
| id | BIGSERIAL PK | |
| instrument_key | VARCHAR(50) | Upstox key |
| option_symbol | VARCHAR(50) | e.g. NIFTY25JUN25050CE |
| option_type | ENUM('CE','PE') | |
| strike_price | DECIMAL(12,2) | |
| timeframe | VARCHAR(5) | |
| timestamp | TIMESTAMPTZ | |
| open/high/low/close | DECIMAL(12,2) | |
| volume | BIGINT | |
| oi | BIGINT | Open interest |
| UNIQUE | (instrument_key, timeframe, timestamp) | |

#### `trade_setups`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| direction | ENUM('CE','PE') | |
| asset_type | ENUM('NIFTY','OPTION') | |
| symbol | VARCHAR(50) | |
| instrument_key | VARCHAR(50) | NULL for NIFTY |
| timeframe | VARCHAR(5) | |
| setup_high | DECIMAL(12,2) | |
| setup_low | DECIMAL(12,2) | |
| candle_count | INTEGER | ≥ 3 |
| status | ENUM | pending, confirmed, expired, invalidated |
| detected_at | TIMESTAMPTZ | |
| confirmed_at | TIMESTAMPTZ | NULL |
| expires_at | TIMESTAMPTZ | |

#### `trade_signals`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| direction | ENUM('CE','PE') | |
| timeframe | VARCHAR(5) | |
| nifty_value | DECIMAL(12,2) | At signal time |
| option_symbol | VARCHAR(50) | |
| instrument_key | VARCHAR(50) | |
| option_premium | DECIMAL(12,2) | |
| entry_price | DECIMAL(12,2) | |
| nearest_support | DECIMAL(12,2) | |
| nearest_resistance | DECIMAL(12,2) | |
| signal_strength | DECIMAL(5,2) | 0-100 |
| nifty_setup_id | UUID FK | |
| option_setup_id | UUID FK | |
| status | ENUM | active, ignored, executed, expired |
| triggered_at | TIMESTAMPTZ | |
| user_action | VARCHAR(20) | NULL until acted |
| user_action_at | TIMESTAMPTZ | |

#### `trade_executions`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| signal_id | UUID FK → trade_signals | |
| user_id | UUID FK → users | |
| order_id | VARCHAR(100) | Upstox order ID |
| instrument_key | VARCHAR(50) | |
| quantity | INTEGER | |
| order_type | VARCHAR(20) | MARKET |
| price | DECIMAL(12,2) | Fill price |
| status | ENUM | pending, filled, rejected, cancelled |
| executed_at | TIMESTAMPTZ | |
| pnl | DECIMAL(12,2) | Placeholder |
| metadata | JSONB | Raw Upstox response |

#### `notifications`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| user_id | UUID FK | |
| signal_id | UUID FK | NULL |
| channel | ENUM | desktop, browser, telegram, whatsapp |
| title | VARCHAR(255) | |
| body | TEXT | |
| status | ENUM | sent, failed, pending |
| sent_at | TIMESTAMPTZ | |
| metadata | JSONB | |

#### `audit_logs`
| Column | Type | Notes |
|--------|------|-------|
| id | BIGSERIAL PK | |
| user_id | UUID FK | NULL |
| action | VARCHAR(100) | |
| entity_type | VARCHAR(50) | |
| entity_id | VARCHAR(100) | |
| details | JSONB | |
| ip_address | INET | |
| created_at | TIMESTAMPTZ | |

#### `support_resistance_levels` (computed, cached)
| Column | Type | Notes |
|--------|------|-------|
| id | BIGSERIAL PK | |
| symbol | VARCHAR(20) | NIFTY |
| level_type | ENUM | strong_support, weak_support, strong_resistance, weak_resistance |
| price | DECIMAL(12,2) | |
| touch_count | INTEGER | |
| volume_score | DECIMAL(5,2) | |
| computed_at | TIMESTAMPTZ | |

---

## 5. Strategy Engine Design

### 5.1 State Machine per Direction

```
                    ┌─────────────┐
                    │   IDLE      │
                    └──────┬──────┘
                           │ 3+ consecutive red (CE) / green (PE)
                           ▼
                    ┌─────────────┐
                    │ SETUP       │  store setup_high, setup_low
                    │ DETECTED    │
                    └──────┬──────┘
                           │ underlying breakout
                           ▼
                    ┌─────────────┐
                    │ UNDERLYING  │  NIFTY confirmed, wait for option
                    │ CONFIRMED   │
                    └──────┬──────┘
                           │ option setup + breakout
                           ▼
                    ┌─────────────┐
                    │ SIGNAL      │  → Alert Engine
                    │ TRIGGERED   │
                    └─────────────┘
```

### 5.2 CE Strategy Flow

```python
# Pseudocode — CandleAnalyzer
def detect_setup(candles: list[Candle], direction: CE) -> Setup | None:
    consecutive_red = count_consecutive(candles, lambda c: c.close < c.open)
    if consecutive_red >= 3:
        subset = candles[-consecutive_red:]
        return Setup(
            setup_high=max(c.high for c in subset),
            setup_low=min(c.low for c in subset),
        )

def check_confirmation(candle: Candle, setup: Setup, direction: CE) -> bool:
    return candle.close > setup.setup_high  # CE breakout
```

**CE requires BOTH:**
1. NIFTY closes above NIFTY setup_high (after NIFTY red setup)
2. ITM CE has its own 3+ red setup, then closes above CE setup_high

### 5.3 PE Strategy Flow

Mirror of CE with green candles and `close < setup_low` breakout.

### 5.4 Signal Strength Scorer

| Factor | Weight |
|--------|--------|
| Candle count beyond 3 | 15% |
| Breakout magnitude (% beyond level) | 20% |
| Volume vs 20-period avg | 20% |
| Distance to nearest S/R (favorable) | 15% |
| Option OI change | 15% |
| Time since setup (freshness) | 15% |

Score: 0–100, displayed in alert popup.

---

## 6. Option Selection Logic

```
NIFTY spot = 25100
Strike interval = 50

CE ITM depth = 1 → strike = floor(25100/50)*50 - 50 = 25050 CE
PE ITM depth = 1 → strike = ceil(25100/50)*50 + 50  = 25150 PE  (actually nearest ITM PE above spot)
```

**Algorithm (`OptionSelectorService`):**
1. Fetch NIFTY spot from live feed
2. Get option chain for current weekly expiry
3. For CE: find strikes < spot, sort descending, pick `[depth-1]`
4. For PE: find strikes > spot, sort ascending, pick `[depth-1]`
5. Return `instrument_key`, symbol, premium (LTP)

Recomputed on each monitoring cycle or when spot moves ≥ 1 strike interval.

---

## 7. Support & Resistance Engine

### 7.1 Detection Methods

| Method | Strong | Weak |
|--------|--------|------|
| Swing high/low | 3+ touches, vol > avg | 2 touches |
| Pivot clustering | Within 0.1% band | Single touch |
| Volume nodes | High volume at level | Low volume |

### 7.2 Algorithm

```
1. Load last N candles (configurable, default 200)
2. Find swing highs: high[i] > high[i-1] and high[i] > high[i+1]
3. Find swing lows:  low[i]  < low[i-1]  and low[i]  < low[i+1]
4. Cluster levels within tolerance (0.15% of price)
5. Count touches per cluster
6. Classify: touch_count >= 3 + vol_confirm → strong; else weak
7. Persist to support_resistance_levels, cache in Redis (TTL 60s)
8. Expose via REST + WebSocket for dashboard overlay
```

---

## 8. Alert Engine

### 8.1 Trigger Pipeline

```
SignalTriggered event
    │
    ├─► RiskManager.can_trade()? ──NO──► log + skip
    │         YES
    ├─► Cooldown check (Redis key: last_signal_ts)
    ├─► Run enabled IFilterPlugin chain
    ├─► Compute signal_strength
    ├─► Persist trade_signals row
    ├─► Broadcast WebSocket → frontend popup
    ├─► Desktop notification (server-side trigger)
    ├─► Browser push (WebSocket payload)
    └─► Telegram message (if configured)
```

### 8.2 Alert Payload

```json
{
  "signal_id": "uuid",
  "direction": "CE",
  "timeframe": "3m",
  "nifty_value": 25123.50,
  "option_symbol": "NIFTY25JUN25050CE",
  "option_premium": 185.25,
  "entry_price": 185.25,
  "nearest_support": 25080.00,
  "nearest_resistance": 25150.00,
  "signal_strength": 78.5,
  "triggered_at": "2026-06-05T10:45:00+05:30",
  "actions": ["BUY_NOW", "IGNORE", "VIEW_CHART"]
}
```

---

## 9. Order Execution (User-Confirmed Only)

```
POST /api/v1/orders/execute
Body: { "signal_id": "uuid", "quantity": 1, "confirmed": true }

Flow:
1. Validate signal exists, status=active, not expired
2. Validate user explicitly confirmed (confirmed=true required)
3. RiskManager.validate_order()
4. UpstoxOrderService.place_market_order()
5. Update trade_signals.status = executed
6. Insert trade_executions row
7. Audit log entry
8. WebSocket broadcast execution result
```

**No background auto-buy. No default quantity. Confirmation flag mandatory.**

---

## 10. Upstox Integration

### 10.1 Services

| Service | Upstox API | Purpose |
|---------|------------|---------|
| `UpstoxAuthService` | OAuth2 | Token refresh |
| `UpstoxMarketDataService` | WebSocket V3 + REST | Live ticks, OHLC |
| `UpstoxOrderService` | Order API v2 | Market orders |
| `UpstoxInstrumentService` | Instrument master | Option chain lookup |

### 10.2 Market Data Flow

```
Upstox WebSocket ──► MarketMonitorService
                         │
                         ├─► Aggregate ticks → candles (1m/3m/5m)
                         ├─► Store candles / option_candles
                         ├─► Feed StrategyEngine.on_candle_close()
                         └─► Broadcast via /ws/market
```

### 10.3 Token Management

- Access token stored encrypted (Fernet) in `users` table
- Auto-refresh via APScheduler job every 12 hours
- Sandbox mode via `UPSTOX_SANDBOX=true` env flag

---

## 11. Filter Plugin Architecture (Future AI Filters)

```python
class IFilterPlugin(ABC):
    name: str
    enabled_key: str  # maps to settings.filters_enabled

    @abstractmethod
    async def evaluate(self, context: FilterContext) -> FilterResult:
        """Return passed: bool, score_adjustment: float, reason: str"""

class FilterRegistry:
    def register(self, plugin: IFilterPlugin) -> None: ...
    async def run_chain(self, context) -> ChainResult: ...
```

**Stub implementations** (design only, return `passed=True` when disabled):

| Plugin | Logic (when enabled) |
|--------|------------------------|
| VWAPFilter | CE: price > VWAP; PE: price < VWAP |
| EMATrendFilter | CE: price > EMA20; PE: price < EMA20 |
| VolumeFilter | Breakout candle vol > 1.5× avg |
| ATRFilter | Breakout > 0.5× ATR |
| BreadthFilter | NIFTY advance/decline ratio |
| VIXFilter | VIX below threshold for CE |
| SRDistanceFilter | Entry not within X pts of strong R (CE) |

Enable via `settings.filters_enabled` JSON — no code changes needed.

---

## 12. API Endpoints

### REST `/api/v1`

| Method | Path | Description |
|--------|------|-------------|
| GET | `/market/nifty` | Current NIFTY quote |
| GET | `/market/options` | Current ITM CE/PE |
| GET | `/market/candles` | Historical candles |
| GET | `/setups` | Active + pending setups |
| GET | `/signals` | Triggered signals |
| GET | `/signals/{id}` | Signal detail |
| POST | `/signals/{id}/ignore` | Ignore signal |
| POST | `/orders/execute` | User-confirmed buy |
| GET | `/orders` | Execution history |
| GET | `/support-resistance` | S/R levels |
| GET/PUT | `/settings` | User settings |
| GET | `/logs` | System logs |
| GET | `/health` | Health check |

### WebSocket

| Path | Events |
|------|--------|
| `/ws/market` | `nifty_tick`, `option_tick`, `candle_close`, `sr_update` |
| `/ws/alerts` | `signal_triggered`, `signal_ignored`, `order_executed` |
| `/ws/logs` | `log_entry` |

---

## 13. Frontend Architecture

### 13.1 Pages

| Route | Component | Purpose |
|-------|-----------|---------|
| `/` | Dashboard | Live overview |
| `/alerts` | AlertHistory | Past signals |
| `/settings` | SettingsPage | All config |
| `/chart` | ChartView | NIFTY + option chart |

### 13.2 Dashboard Widgets

- NIFTY live price (WebSocket)
- ITM CE / PE cards with premium
- Active Setups table
- Pending Setups table
- Triggered Signals with action buttons
- Executed Trades table
- S/R levels panel
- System Logs stream
- PnL placeholder card

### 13.3 Alert Popup (Modal)

ShadCN `Dialog` triggered on `signal_triggered` WebSocket event.
Buttons: **BUY NOW** → confirmation dialog → API call; **IGNORE**; **VIEW CHART**.

### 13.4 State Management

- React Query for REST data
- Zustand for WebSocket live state
- Custom hooks: `useMarketWS`, `useAlertsWS`

---

## 14. Risk Management

`RiskManagerService` checks before signal emission and order execution:

| Rule | Source |
|------|--------|
| Daily max trades | `settings.daily_max_trades` |
| Daily loss limit | Sum of `trade_executions.pnl` today |
| Signal cooldown | Redis `signal_cooldown:{user_id}` |
| Market hours | `settings.market_open/close_time` IST |
| Target / SL | Stored on execution for future tracking |

---

## 15. Scheduler Jobs (APScheduler)

| Job | Interval | Action |
|-----|----------|--------|
| `refresh_upstox_token` | 12h | Refresh OAuth token |
| `recompute_sr_levels` | 5m | S/R engine run |
| `expire_stale_setups` | 1m | Mark expired setups |
| `expire_stale_signals` | 1m | Mark old unacted signals |
| `daily_risk_reset` | 00:00 IST | Reset daily counters |
| `cleanup_old_candles` | 1d | Retain 30 days |

---

## 16. Deployment Architecture

```
┌──────────── docker-compose ────────────┐
│  nginx:80                              │
│    ├─ /api → backend:8000              │
│    ├─ /ws  → backend:8000              │
│    └─ /    → frontend:3000             │
│  backend (FastAPI + uvicorn)           │
│  frontend (nginx static / Vite dev)    │
│  postgres:5432                         │
│  redis:6379 (optional)                 │
└────────────────────────────────────────┘
```

---

## 17. Security Considerations

- Upstox tokens encrypted at rest (Fernet + `ENCRYPTION_KEY`)
- Order endpoint requires `confirmed: true` + valid session
- Rate limiting on order endpoint (5/min)
- Audit log for all order attempts
- CORS restricted to frontend origin
- No secrets in repository — `.env.example` only

---

## 18. Testing Strategy

| Layer | Tests |
|-------|-------|
| Unit | CandleAnalyzer, CEStrategy, PEStrategy, OptionSelector, SR engine, SignalScorer |
| Unit | RiskManager rules, FilterRegistry |
| Integration | Repository CRUD, API endpoints |
| Integration | Strategy end-to-end with fixture candles |
| Mock | Upstox client responses |

---

## 19. Configuration Reference

All values externalized — see `.env.example` and `settings` table.

Key env vars: `DATABASE_URL`, `REDIS_URL`, `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI`, `TELEGRAM_BOT_TOKEN`, `ENCRYPTION_KEY`, `UPSTOX_SANDBOX`.

---

## 20. Implementation Phases

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Architecture + DB + core domain | This document |
| 2 | Backend services + Upstox integration | Implementation |
| 3 | Strategy + Alert engines | Implementation |
| 4 | Frontend dashboard + alerts | Implementation |
| 5 | Docker + docs + tests | Implementation |

---

*Document version: 1.0 — Generated for NIFTY Options Trade Alert System*
