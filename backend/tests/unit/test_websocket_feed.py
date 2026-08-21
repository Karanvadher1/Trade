import json

from app.infrastructure.upstox.websocket_feed import UpstoxWebSocketFeed


def test_subscription_payload_is_utf8_bytes():
    """Upstox V3 ignores text-frame subscriptions; payload must be binary UTF-8 JSON."""
    feed = UpstoxWebSocketFeed(client=None, on_tick=lambda *_: None)  # type: ignore[arg-type]
    feed.set_instruments(["NSE_INDEX|Nifty 50"])

    class FakeWs:
        sent: bytes | str | None = None

        async def send(self, data):
            self.sent = data

    ws = FakeWs()
    import asyncio

    asyncio.run(feed._subscribe(ws))

    assert isinstance(ws.sent, bytes)
    payload = json.loads(ws.sent.decode("utf-8"))
    assert payload["method"] == "sub"
    assert payload["data"]["mode"] in ("ltpc", "full", "full_d30")
    assert "NSE_INDEX|Nifty 50" in payload["data"]["instrumentKeys"]
