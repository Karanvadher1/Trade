from app.core.interfaces.notifications import AlertPayload, INotificationChannel


class BrowserNotificationChannel(INotificationChannel):
    """Browser notifications are delivered via WebSocket to the frontend."""

    channel_name = "browser"

    async def send(self, payload: AlertPayload, recipient: str | None = None) -> bool:
        # Actual delivery happens through WebSocket broadcast in AlertEngine
        return True
