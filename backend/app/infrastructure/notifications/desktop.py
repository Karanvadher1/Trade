from app.core.interfaces.notifications import AlertPayload, INotificationChannel


class DesktopNotificationChannel(INotificationChannel):
    """Desktop notifications triggered server-side; frontend shows native notification."""

    channel_name = "desktop"

    async def send(self, payload: AlertPayload, recipient: str | None = None) -> bool:
        return True
