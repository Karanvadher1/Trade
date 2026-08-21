# Local Development Guide

## Prerequisites

- Python 3.12+
- Node.js 20+
- PostgreSQL 16
- Upstox API credentials

## 1. Environment Setup

```bash
cp .env.example .env
```

Edit `.env` with your values:

```env
UPSTOX_API_KEY=your-key
UPSTOX_API_SECRET=your-secret
UPSTOX_SANDBOX=true
DATABASE_URL=postgresql+asyncpg://trade_user:trade_pass@localhost:5432/trade_db
```

Generate an encryption key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## 2. Database Setup

```bash
# Start PostgreSQL + API (or postgres only: docker compose up -d postgres)
docker compose up -d

# Run migrations
cd backend
pip install -e ".[dev]"
alembic upgrade head
```

## 3. Backend

```bash
cd backend
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

API docs available at: http://localhost:8000/docs

## 4. Frontend

```bash
cd frontend
npm install
npm run dev
```

Dashboard at: http://localhost:5173

The Vite dev server proxies `/api` and `/ws` to the backend.

## 5. Upstox Authentication

**Option A — Direct tokens (fastest):**

```env
UPSTOX_ACCESS_TOKEN=your-access-token
UPSTOX_REFRESH_TOKEN=your-refresh-token
UPSTOX_SANDBOX=false
ENCRYPTION_KEY=your-fernet-or-any-secret-string
```

**Option B — OAuth flow:**

1. Set `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI` in `.env`
2. Click **Connect Upstox** in the dashboard sidebar, or visit: `http://localhost:8000/api/v1/auth/upstox`
3. Complete OAuth in Upstox — tokens are stored encrypted in the `users` table
4. Check status: `GET /api/v1/auth/status`

For sandbox testing, set `UPSTOX_SANDBOX=true` — mock market data and orders are used.

## 6. Running Tests

```bash
cd backend
pytest tests/ -v --cov=app
```

Unit tests cover:
- Candle analyzer (CE/PE setup detection)
- Option selector (ITM strike calculation)
- Risk manager (daily limits, cooldown)
- Signal scorer
- API health endpoints

## 7. Strategy Testing

Test the strategy engine with fixture candles:

```python
from decimal import Decimal
from datetime import datetime
from app.core.domain.entities.candle import Candle
from app.strategy.candle_analyzer import CandleAnalyzer

analyzer = CandleAnalyzer()
candles = [
    Candle("NIFTY", "3m", datetime.utcnow(), Decimal("100"), Decimal("105"), Decimal("98"), Decimal("95")),
    Candle("NIFTY", "3m", datetime.utcnow(), Decimal("95"), Decimal("98"), Decimal("90"), Decimal("90")),
    Candle("NIFTY", "3m", datetime.utcnow(), Decimal("90"), Decimal("93"), Decimal("85"), Decimal("85")),
]
result = analyzer.detect_red_setup(candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY)
print(result.setup)  # Should detect 3-red setup
```

## 8. Telegram Notifications

1. Create a bot via [@BotFather](https://t.me/BotFather)
2. Set `TELEGRAM_BOT_TOKEN` in `.env`
3. Get your chat ID from [@userinfobot](https://t.me/userinfobot)
4. Set `telegram_chat_id` in Settings page
5. Enable `telegram` in notification channels

## Troubleshooting

| Issue | Solution |
|-------|----------|
| DB connection refused | Ensure PostgreSQL is running on port 5432 |
| CORS errors | Check `CORS_ORIGINS` includes `http://localhost:5173` |
| WebSocket disconnects | Verify backend is running; check proxy config |
| No market data | Set `UPSTOX_SANDBOX=true` for mock data during dev |
