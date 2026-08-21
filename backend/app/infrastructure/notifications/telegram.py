import logging

import httpx

from app.config import get_settings
from app.core.interfaces.notifications import AlertPayload, INotificationChannel

logger = logging.getLogger(__name__)


class TelegramNotificationChannel(INotificationChannel):
    channel_name = "telegram"

    def __init__(self) -> None:
        self._settings = get_settings()

    async def send(self, payload: AlertPayload, recipient: str | None = None) -> bool:
        if not self._settings.telegram_enabled or not self._settings.telegram_bot_token:
            logger.debug("Telegram notifications disabled")
            return False

        if not recipient:
            logger.warning("No Telegram chat ID configured")
            return False

        message = (
            f"🚨 *{payload.direction} Signal* ({payload.timeframe})\n\n"
            f"📊 NIFTY: `{payload.nifty_value:.2f}`\n"
            f"📈 Option: `{payload.option_symbol}`\n"
            f"💰 Premium: `₹{payload.option_premium:.2f}`\n"
            f"🎯 Entry: `₹{payload.entry_price:.2f}`\n"
            f"🛡 Support: `{payload.nearest_support:.2f}`\n"
            f"🚧 Resistance: `{payload.nearest_resistance:.2f}`\n"
            f"💪 Strength: `{payload.signal_strength:.1f}/100`\n"
            f"⏰ {payload.triggered_at}"
        )

        url = f"https://api.telegram.org/bot{self._settings.telegram_bot_token}/sendMessage"
        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                json={"chat_id": recipient, "text": message, "parse_mode": "Markdown"},
            )
            if response.status_code == 200:
                return True
            logger.error("Telegram send failed: %s", response.text)
            return False
