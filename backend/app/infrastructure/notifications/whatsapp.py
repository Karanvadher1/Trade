from app.core.interfaces.notifications import AlertPayload, INotificationChannel


class WhatsAppNotificationChannel(INotificationChannel):
    """Placeholder for future WhatsApp Business API integration."""

    channel_name = "whatsapp"

    async def send(self, payload: AlertPayload, recipient: str | None = None) -> bool:
        # Integrate with WhatsApp Business API (e.g., Twilio, Meta Cloud API)
        return False
