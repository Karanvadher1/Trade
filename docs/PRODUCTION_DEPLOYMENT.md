# Production Deployment Guide

## Architecture

```
Internet → Nginx (SSL) → Frontend (static build)
                       → Backend (FastAPI)
                       → PostgreSQL
```

## 1. Server Requirements

- 2 vCPU, 4 GB RAM minimum
- Ubuntu 22.04+ or similar
- Docker & Docker Compose
- Domain with SSL certificate

## 2. Environment Configuration

```bash
cp .env.example .env
```

Production values:

```env
APP_ENV=production
DEBUG=false
UPSTOX_SANDBOX=false
SECRET_KEY=<generate-32-byte-random>
ENCRYPTION_KEY=<generate-fernet-key>
DATABASE_URL=postgresql+asyncpg://trade_user:<strong-password>@postgres:5432/trade_db
CORS_ORIGINS=["https://your-domain.com"]
UPSTOX_API_KEY=<production-key>
UPSTOX_API_SECRET=<production-secret>
TELEGRAM_ENABLED=true
TELEGRAM_BOT_TOKEN=<your-bot-token>
```

## 3. Deploy with Docker Compose

```bash
docker compose up -d --build
docker compose exec backend alembic upgrade head
```

Verify:

```bash
curl https://your-domain.com/api/v1/health
```

## 4. Nginx SSL Configuration

```nginx
server {
    listen 443 ssl http2;
    server_name your-domain.com;

    ssl_certificate /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;

    location / {
        proxy_pass http://localhost:3000;
    }

    location /api/ {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    location /ws/ {
        proxy_pass http://localhost:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 86400;
    }
}
```

## 5. Database Backups

```bash
# Daily backup cron
0 2 * * * docker compose exec -T postgres pg_dump -U trade_user trade_db | gzip > /backups/trade_db_$(date +\%Y\%m\%d).sql.gz
```

## 6. Monitoring

- Health check: `GET /api/v1/health`
- Logs: `docker compose logs -f backend`
- APScheduler jobs run token refresh, setup expiry, daily risk reset

## 7. Security Checklist

- [ ] `DEBUG=false` in production
- [ ] Strong `SECRET_KEY` and `ENCRYPTION_KEY`
- [ ] Upstox tokens encrypted at rest
- [ ] CORS restricted to your domain
- [ ] PostgreSQL not exposed publicly
- [ ] SSL/TLS enabled
- [ ] Rate limiting on order endpoint (configure in reverse proxy)
- [ ] Regular token rotation via scheduler

## 8. Scaling Considerations

| Component | Scale Strategy |
|-----------|---------------|
| Backend | Multiple uvicorn workers behind load balancer |
| WebSocket | Sticky sessions or Redis pub/sub for broadcast |
| Database | Read replicas for historical candle queries |
| Redis | Shared state for cooldown, S/R cache |

## 9. Rollback

```bash
docker compose down
git checkout <previous-tag>
docker compose up -d --build
docker compose exec backend alembic downgrade -1  # if schema changed
```

## 10. WhatsApp Integration (Future)

Placeholder channel `whatsapp` is configured in settings. To integrate:

1. Implement `WhatsAppNotificationChannel` in `backend/app/infrastructure/notifications/`
2. Register in `container.py`
3. Enable via settings `notification_channels`
