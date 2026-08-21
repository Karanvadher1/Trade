# NIFTY Options Trade Alert System

Production-ready trading alert platform that monitors NIFTY 50 and ITM options via Upstox APIs, detects 3-candle reversal breakout setups, and executes orders **only after explicit user confirmation**.

## Features

- **Live Monitoring** — NIFTY + ITM CE/PE options (1m, 3m, 5m timeframes)
- **3-Candle Reversal Strategy** — CE (red setup + breakout) / PE (green setup + breakout)
- **Support & Resistance Engine** — Swing highs/lows with touch clustering
- **Trade Alerts** — Desktop, browser, and Telegram notifications
- **User-Confirmed Orders** — BUY NOW requires explicit confirmation
- **Risk Management** — Daily limits, cooldown, market hours
- **Plugin Filters** — VWAP, EMA, Volume, ATR, VIX, S/R distance (extensible)
- **Real-time Dashboard** — WebSocket-powered live updates

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the complete system design.

## Quick Start

```bash
# 1. Configure environment
cp .env.example .env
# Add your Upstox credentials (see below)

# 2. Start database + API
docker compose up -d

# 3. Start frontend (separate terminal)
cd frontend && npm install && npm run dev

# 4. Access
# Dashboard: http://localhost:5173
# API docs:  http://localhost:8000/docs
```

### Upstox Setup

Add to `.env` (fastest — paste tokens directly):

```env
UPSTOX_API_KEY=your-key
UPSTOX_API_SECRET=your-secret
UPSTOX_ACCESS_TOKEN=your-access-token
UPSTOX_REFRESH_TOKEN=your-refresh-token
UPSTOX_SANDBOX=false
ENCRYPTION_KEY=any-secret-string-for-token-encryption
```

Or click **Connect Upstox** in the dashboard to complete OAuth.

## Local Development

See [docs/LOCAL_DEVELOPMENT.md](docs/LOCAL_DEVELOPMENT.md).

## Production Deployment

See [docs/PRODUCTION_DEPLOYMENT.md](docs/PRODUCTION_DEPLOYMENT.md).

## Project Structure

```
Trade/
├── backend/          # FastAPI + SQLAlchemy + Strategy Engine
├── frontend/         # React + TypeScript + TailwindCSS
├── docs/             # Architecture & deployment guides
├── docker-compose.yml  # Postgres + backend only
└── .env.example
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/health` | Health check |
| GET | `/api/v1/market/nifty` | NIFTY quote |
| GET | `/api/v1/market/options` | ITM CE/PE overview |
| GET | `/api/v1/setups/active` | Active setups |
| GET | `/api/v1/signals` | Triggered signals |
| POST | `/api/v1/orders/execute` | User-confirmed buy |
| GET/PUT | `/api/v1/settings` | Configuration |
| WS | `/ws/alerts` | Real-time alert stream |
| WS | `/ws/market` | Real-time market data |

## Running Tests

```bash
cd backend
pip install -e ".[dev]"
pytest tests/ -v
```

## License

Private — for personal trading use only.
# Trade
