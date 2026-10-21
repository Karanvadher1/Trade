import json
import logging
import os
import re
import uuid
from decimal import Decimal
from typing import Any

from app.config import get_settings
from app.core.exceptions import OrderExecutionError, UpstoxAPIError
from app.infrastructure.upstox.client import UpstoxClient
from app.services.trading_mode import is_paper_trading

logger = logging.getLogger(__name__)

_ORDER_ID_RE = re.compile(r'"order_id"\s*:\s*"([^"]+)"')


def _extract_order_id_from_payload(payload: str | dict | None) -> str | None:
    if payload is None:
        return None
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict) and data.get("order_id"):
            return str(data["order_id"])
        if payload.get("order_id"):
            return str(payload["order_id"])
        return _extract_order_id_from_payload(json.dumps(payload))
    match = _ORDER_ID_RE.search(str(payload))
    return match.group(1) if match else None


class UpstoxOrderService:
    def __init__(self, client: UpstoxClient | None = None) -> None:
        self._settings = get_settings()
        self._client = client or UpstoxClient()
        self._mock_orders: dict[str, dict] = {}

    @staticmethod
    def _ensure_orders_allowed() -> None:
        if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("ALLOW_TEST_ORDERS"):
            raise OrderExecutionError(
                "Order placement is disabled during automated tests"
            )

    def _order_product(self, product: str | None = None) -> str:
        """D = NRML/delivery, I = intraday MIS."""
        return (product or self._settings.default_order_product or "D").upper()

    async def _safe_get(self, path: str, params: dict | None = None) -> dict | None:
        try:
            return await self._client.get(path, params=params)
        except UpstoxAPIError as e:
            logger.warning("Upstox GET %s failed: %s", path, e)
            return None

    async def place_market_order(
        self,
        instrument_key: str,
        quantity: int,
        transaction_type: str = "BUY",
        product: str | None = None,
        *,
        reference_price: float | None = None,
        tag: str | None = None,
    ) -> dict:
        self._ensure_orders_allowed()
        product_code = self._order_product(product)
        order_tag = tag or "trade_alert_system"
        if is_paper_trading():
            result = self._mock_order(
                instrument_key,
                quantity,
                transaction_type,
                fill_price=reference_price,
            )
            result["tag"] = order_tag
            return result

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot place live orders")

        order_data = {
            "quantity": quantity,
            "product": product_code,
            "validity": "DAY",
            "price": 0,
            "tag": order_tag,
            "instrument_token": instrument_key,
            "order_type": "MARKET",
            "transaction_type": transaction_type,
            "disclosed_quantity": 0,
            "trigger_price": 0,
            "is_amo": False,
        }

        placement_warning: str | None = None
        try:
            response = await self._client.post("/order/place", data=order_data)
        except UpstoxAPIError as exc:
            order_id = _extract_order_id_from_payload(str(exc))
            if not order_id:
                raise OrderExecutionError(f"Upstox order failed: {exc}") from exc
            placement_warning = str(exc)
            response = {"data": {"order_id": order_id}}

        order_id = response.get("data", {}).get("order_id")
        if not order_id:
            raise OrderExecutionError(f"Order placement failed: {response}")

        result = {
            "order_id": order_id,
            "status": "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "transaction_type": transaction_type,
            "tag": order_tag,
            "raw_response": response,
        }
        if placement_warning:
            result["placement_warning"] = placement_warning
        return result

    async def place_sl_order(
        self,
        instrument_key: str,
        quantity: int,
        trigger_price: Decimal | float,
        limit_price: Decimal | float | None = None,
        product: str | None = None,
        *,
        tag: str | None = None,
    ) -> dict:
        """Stop-loss sell — triggers when LTP falls to trigger_price."""
        self._ensure_orders_allowed()
        product_code = self._order_product(product)
        trigger = float(trigger_price)
        limit = float(limit_price if limit_price is not None else trigger_price)
        order_tag = tag or "trade_alert_system"

        if is_paper_trading():
            result = self._mock_sl_order(instrument_key, quantity, trigger, limit)
            result["tag"] = order_tag
            return result

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot place live orders")

        order_data = {
            "quantity": quantity,
            "product": product_code,
            "validity": "DAY",
            "price": limit,
            "tag": order_tag,
            "instrument_token": instrument_key,
            "order_type": "SL",
            "transaction_type": "SELL",
            "disclosed_quantity": 0,
            "trigger_price": trigger,
            "is_amo": False,
        }

        response = await self._client.post("/order/place", data=order_data)
        order_id = response.get("data", {}).get("order_id")
        if not order_id:
            raise OrderExecutionError(f"SL order placement failed: {response}")

        return {
            "order_id": order_id,
            "status": "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": limit,
            "trigger_price": trigger,
            "order_type": "SL_SELL",
            "transaction_type": "SELL",
            "phase": "sell_pending",
            "raw_response": response,
        }

    async def place_limit_order(
        self,
        instrument_key: str,
        quantity: int,
        price: Decimal | float,
        transaction_type: str = "BUY",
        product: str | None = None,
        *,
        tag: str | None = None,
    ) -> dict:
        """Regular LIMIT order — can be modified or cancelled while pending."""
        self._ensure_orders_allowed()
        product_code = self._order_product(product)
        limit_price = float(price)
        tx = transaction_type.upper()
        order_tag = tag or "trade_alert_system"

        if is_paper_trading():
            result = self._mock_limit_order(instrument_key, quantity, limit_price, tx)
            result["tag"] = order_tag
            return result

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot place live orders")

        order_data = {
            "quantity": quantity,
            "product": product_code,
            "validity": "DAY",
            "price": limit_price,
            "tag": order_tag,
            "instrument_token": instrument_key,
            "order_type": "LIMIT",
            "transaction_type": tx,
            "disclosed_quantity": 0,
            "trigger_price": 0,
            "is_amo": False,
        }

        placement_warning: str | None = None
        try:
            response = await self._client.post("/order/place", data=order_data)
        except UpstoxAPIError as exc:
            order_id = _extract_order_id_from_payload(str(exc))
            if not order_id:
                raise OrderExecutionError(f"Upstox order failed: {exc}") from exc
            placement_warning = str(exc)
            response = {"data": {"order_id": order_id}}

        order_id = response.get("data", {}).get("order_id")
        if not order_id:
            raise OrderExecutionError(f"Limit order placement failed: {response}")

        phase = "awaiting_sell" if tx == "BUY" else "sell_pending"
        result = {
            "order_id": order_id,
            "status": "awaiting_sell" if tx == "BUY" else "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": limit_price,
            "entry_price": limit_price if tx == "BUY" else None,
            "target_price": limit_price if tx == "SELL" else None,
            "order_type": f"LIMIT_{tx}",
            "transaction_type": tx,
            "phase": phase,
            "tag": order_tag,
            "raw_response": response,
        }
        if placement_warning:
            result["placement_warning"] = placement_warning
        return result

    async def modify_order_to_market(
        self,
        order_id: str,
        quantity: int,
        *,
        fill_price: float | None = None,
    ) -> dict:
        """Convert a pending limit order to market via Upstox modify API."""
        if is_paper_trading():
            logger.info("Paper convert order %s to MARKET qty=%d", order_id, quantity)
            snapshot = self._mock_orders.get(order_id)
            if snapshot:
                snapshot = dict(snapshot)
                snapshot["order_type"] = "MARKET"
                snapshot["price"] = 0
                snapshot["quantity"] = quantity
                snapshot["pending_quantity"] = quantity
                self._mock_orders[order_id] = snapshot
                if fill_price is not None and fill_price > 0:
                    self.fill_paper_mock_order(order_id, fill_price)
            return {
                "order_id": order_id,
                "status": "pending",
                "quantity": quantity,
                "price": 0,
                "order_type": "MARKET",
                "sandbox": True,
            }

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot modify orders")

        order_data = {
            "order_id": order_id,
            "order_type": "MARKET",
            "quantity": quantity,
            "validity": "DAY",
            "price": 0,
            "disclosed_quantity": 0,
            "trigger_price": 0,
        }

        response = await self._client.put("/order/modify", data=order_data)
        new_id = response.get("data", {}).get("order_id") or order_id
        return {
            "order_id": new_id,
            "status": "pending",
            "quantity": quantity,
            "price": 0,
            "order_type": "MARKET",
            "raw_response": response,
        }

    async def modify_limit_order(
        self,
        order_id: str,
        quantity: int,
        price: float,
    ) -> dict:
        return await self.modify_order(
            order_id,
            quantity=quantity,
            price=price,
            order_type="LIMIT",
            trigger_price=0,
        )

    async def modify_sl_order(
        self,
        order_id: str,
        quantity: int,
        trigger_price: float,
        limit_price: float | None = None,
    ) -> dict:
        """Modify a pending stop-loss order (trigger + limit)."""
        limit = float(limit_price if limit_price is not None else trigger_price)
        return await self.modify_order(
            order_id,
            quantity=quantity,
            price=limit,
            order_type="SL",
            trigger_price=float(trigger_price),
        )

    async def modify_order(
        self,
        order_id: str,
        *,
        quantity: int,
        price: float,
        order_type: str = "LIMIT",
        trigger_price: float = 0,
    ) -> dict:
        order_type_u = (order_type or "LIMIT").upper()
        if is_paper_trading():
            logger.info(
                "Paper modify order %s type=%s qty=%d price=%.2f trigger=%.2f",
                order_id,
                order_type_u,
                quantity,
                price,
                trigger_price,
            )
            snapshot = self._mock_orders.get(order_id)
            if snapshot:
                snapshot = dict(snapshot)
                snapshot["price"] = price
                snapshot["quantity"] = quantity
                snapshot["pending_quantity"] = quantity
                snapshot["order_type"] = order_type_u
                if order_type_u == "SL":
                    snapshot["trigger_price"] = trigger_price
                self._mock_orders[order_id] = snapshot
            return {
                "order_id": order_id,
                "status": "pending",
                "quantity": quantity,
                "price": price,
                "trigger_price": trigger_price if order_type_u == "SL" else None,
                "order_type": order_type_u,
                "sandbox": True,
            }

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot modify orders")

        order_data = {
            "order_id": order_id,
            "order_type": order_type_u,
            "quantity": quantity,
            "validity": "DAY",
            "price": price,
            "disclosed_quantity": 0,
            "trigger_price": trigger_price if order_type_u == "SL" else 0,
        }

        response = await self._client.put("/order/modify", data=order_data)
        new_id = response.get("data", {}).get("order_id") or order_id
        return {
            "order_id": new_id,
            "status": "pending",
            "quantity": quantity,
            "price": price,
            "trigger_price": trigger_price if order_type_u == "SL" else None,
            "order_type": order_type_u,
            "raw_response": response,
        }

    async def cancel_order(self, order_id: str) -> dict:
        if is_paper_trading():
            logger.info("Paper cancel order %s", order_id)
            snapshot = self._mock_orders.get(order_id)
            if snapshot:
                cancelled = dict(snapshot)
                cancelled["status"] = "cancelled"
                cancelled["pending_quantity"] = 0
                self._mock_orders[order_id] = cancelled
            return {"order_id": order_id, "status": "cancelled", "sandbox": True}

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot cancel orders")

        response = await self._client.delete(f"/order/cancel?order_id={order_id}")
        return {
            "order_id": order_id,
            "status": "cancelled",
            "raw_response": response,
        }

    async def place_gtt_buy_order(
        self,
        instrument_key: str,
        quantity: int,
        entry_price: Decimal | float,
        product: str | None = None,
    ) -> dict:
        """GTT buy-only: ENTRY leg at entry price; sell is placed separately after fill."""
        self._ensure_orders_allowed()
        product_code = self._order_product(product)
        entry = float(entry_price)

        if is_paper_trading():
            return self._mock_gtt_buy(instrument_key, quantity, entry)

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot place live orders")

        order_data = {
            "type": "SINGLE",
            "quantity": quantity,
            "instrument_token": instrument_key,
            "product": product_code,
            "transaction_type": "BUY",
            "rules": [
                {
                    "strategy": "ENTRY",
                    "trigger_type": "IMMEDIATE",
                    "trigger_price": entry,
                }
            ],
        }

        response = await self._client.post("/v3/order/gtt/place", data=order_data)
        gtt_order_id = response.get("data", {}).get("gtt_order_id")
        if not gtt_order_id:
            raise OrderExecutionError(f"GTT buy placement failed: {response}")

        return {
            "order_id": gtt_order_id,
            "gtt_order_id": gtt_order_id,
            "buy_gtt_order_id": gtt_order_id,
            "status": "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "entry_price": entry,
            "order_type": "GTT_BUY",
            "transaction_type": "BUY",
            "phase": "buy_pending",
            "raw_response": response,
        }

    async def place_gtt_sell_order(
        self,
        instrument_key: str,
        quantity: int,
        target_price: Decimal | float,
        product: str | None = None,
    ) -> dict:
        """GTT sell at user target — placed after buy fill."""
        self._ensure_orders_allowed()
        product_code = self._order_product(product)
        target = float(target_price)

        if is_paper_trading():
            return self._mock_gtt_sell(instrument_key, quantity, target)

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot place live orders")

        order_data = {
            "type": "SINGLE",
            "quantity": quantity,
            "instrument_token": instrument_key,
            "product": product_code,
            "transaction_type": "SELL",
            "rules": [
                {
                    "strategy": "ENTRY",
                    "trigger_type": "ABOVE",
                    "trigger_price": target,
                }
            ],
        }

        response = await self._client.post("/v3/order/gtt/place", data=order_data)
        gtt_order_id = response.get("data", {}).get("gtt_order_id")
        if not gtt_order_id:
            raise OrderExecutionError(f"GTT sell placement failed: {response}")

        return {
            "order_id": gtt_order_id,
            "gtt_order_id": gtt_order_id,
            "sell_gtt_order_id": gtt_order_id,
            "status": "active",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "target_price": target,
            "order_type": "GTT_SELL",
            "transaction_type": "SELL",
            "phase": "sell_pending",
            "raw_response": response,
        }

    async def place_gtt_bracket_order(
        self,
        instrument_key: str,
        quantity: int,
        entry_price: Decimal | float,
        target_price: Decimal | float,
        product: str | None = None,
    ) -> dict:
        self._ensure_orders_allowed()
        product_code = self._order_product(product)
        entry = float(entry_price)
        target = float(target_price)

        if is_paper_trading():
            return self._mock_gtt_order(instrument_key, quantity, entry, target)

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot place live orders")

        order_data = {
            "type": "MULTIPLE",
            "quantity": quantity,
            "instrument_token": instrument_key,
            "product": product_code,
            "rules": [
                {
                    "strategy": "ENTRY",
                    "trigger_type": "IMMEDIATE",
                    "trigger_price": entry,
                },
                {
                    "strategy": "TARGET",
                    "trigger_type": "IMMEDIATE",
                    "trigger_price": target,
                },
            ],
        }

        response = await self._client.post("/v3/order/gtt/place", data=order_data)
        gtt_order_id = response.get("data", {}).get("gtt_order_id")
        if not gtt_order_id:
            raise OrderExecutionError(f"GTT placement failed: {response}")

        return {
            "order_id": gtt_order_id,
            "gtt_order_id": gtt_order_id,
            "status": "active",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "entry_price": entry,
            "target_price": target,
            "order_type": "GTT",
            "transaction_type": "BUY",
            "raw_response": response,
        }

    async def get_gtt_orders(self, gtt_order_id: str | None = None) -> list[dict]:
        """List active GTT orders; optionally filter by gtt_order_id."""
        if is_paper_trading() or not self._client._access_token:
            return []

        params = {"gtt_order_id": gtt_order_id} if gtt_order_id else None
        response = await self._safe_get("/v3/order/gtt", params=params)
        if not response:
            return []
        return list(response.get("data") or [])

    async def get_gtt_order_details(self, gtt_order_id: str) -> dict | None:
        rows = await self.get_gtt_orders(gtt_order_id)
        if not rows:
            return None
        for row in rows:
            if row.get("gtt_order_id") == gtt_order_id:
                return row
        return rows[0]

    async def resolve_gtt_order(
        self,
        gtt_order_id: str,
        *,
        instrument_key: str | None = None,
    ) -> dict | None:
        """Find GTT by id; fall back to scanning all active GTT orders."""
        gtt = await self.get_gtt_order_details(gtt_order_id)
        if gtt:
            return gtt

        for row in await self.get_gtt_orders():
            if row.get("gtt_order_id") == gtt_order_id:
                return row
            if instrument_key and row.get("instrument_token") == instrument_key:
                return row
        return None

    async def get_order_details(self, order_id: str) -> dict | None:
        if is_paper_trading() or "MOCK" in str(order_id).upper():
            return self._mock_orders.get(order_id)
        if not self._client._access_token:
            return None

        response = await self._safe_get("/order/details", params={"order_id": order_id})
        if not response:
            return None
        return response.get("data")

    async def get_order_history(self, order_id: str) -> list[dict]:
        if is_paper_trading() or not self._client._access_token:
            return []

        response = await self._safe_get("/order/history", params={"order_id": order_id})
        if not response:
            return []
        return list(response.get("data") or [])

    async def get_order_book(self) -> list[dict]:
        """Today's orders from Upstox (latest status per order)."""
        if is_paper_trading() or not self._client._access_token:
            return []

        from app.infrastructure.upstox.rate_limit import should_fetch_order_book

        if not should_fetch_order_book():
            return []

        response = await self._safe_get("/order/retrieve-all")
        if not response:
            return []
        data = response.get("data")
        if isinstance(data, list):
            return data
        return []

    async def get_funds_and_margin(self, segment: str | None = None) -> dict | None:
        """Equity/commodity funds and margin from Upstox."""
        if is_paper_trading() or not self._client._access_token:
            return None

        params = {"segment": segment} if segment else None
        response = await self._safe_get("/user/get-funds-and-margin", params=params)
        if not response:
            return None
        data = response.get("data")
        return data if isinstance(data, dict) else None

    async def get_short_term_positions(self) -> list[dict]:
        """Open intraday / short-term positions at broker."""
        if is_paper_trading() or not self._client._access_token:
            return []

        from app.infrastructure.upstox.rate_limit import should_fetch_broker_positions

        if not should_fetch_broker_positions():
            return []

        response = await self._safe_get("/portfolio/short-term-positions")
        if not response:
            return []
        return list(response.get("data") or [])

    async def exit_all_positions(
        self,
        *,
        segment: str | None = None,
        tag: str | None = None,
    ) -> dict:
        """Square off all open broker positions via Upstox exit-positions API."""
        self._ensure_orders_allowed()

        if is_paper_trading():
            logger.info("Paper exit all positions (segment=%s tag=%s)", segment, tag)
            return {
                "status": "success",
                "data": {"order_ids": []},
                "summary": {"total": 0, "success": 0, "error": 0},
                "sandbox": True,
            }

        if not self._client._access_token:
            raise OrderExecutionError("Upstox not authenticated — cannot exit positions")

        params: dict[str, str] = {}
        if segment:
            params["segment"] = segment
        if tag:
            params["tag"] = tag

        response = await self._client.post(
            "/order/positions/exit",
            data=None,
            params=params or None,
        )
        return dict(response or {})

    async def latest_order_snapshot(
        self,
        order_id: str,
        *,
        order_book: dict[str, dict] | None = None,
    ) -> dict | None:
        """Prefer order details; fall back to history, then today's order book."""
        details = await self.get_order_details(order_id)
        if details:
            return details

        history = await self.get_order_history(order_id)
        if history:
            return history[-1]

        if order_book is not None:
            return order_book.get(order_id)

        for row in await self.get_order_book():
            if row.get("order_id") == order_id:
                return row
        return None

    async def enrich_gtt_with_child_orders(self, gtt_order: dict) -> dict:
        """Attach live child-order snapshots to GTT rules that have order_id."""
        rules = list(gtt_order.get("rules") or [])
        enriched_rules: list[dict] = []
        for rule in rules:
            rule_copy = dict(rule)
            child_id = rule_copy.get("order_id")
            if child_id:
                snapshot = await self.latest_order_snapshot(child_id)
                if snapshot:
                    rule_copy["child_order"] = snapshot
            enriched_rules.append(rule_copy)
        result = dict(gtt_order)
        result["rules"] = enriched_rules
        return result

    async def fetch_execution_snapshot(
        self,
        gtt_order_id: str,
        *,
        instrument_key: str | None = None,
        entry_order_id: str | None = None,
        target_order_id: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Resolve broker state for a placed GTT bracket:
        1) Active GTT details (by id or instrument scan)
        2) Child order details/history from GTT rules
        3) Known entry/target order ids from prior sync
        """
        if is_paper_trading() or not self._client._access_token:
            return None

        gtt = await self.resolve_gtt_order(gtt_order_id, instrument_key=instrument_key)
        if gtt:
            enriched = await self.enrich_gtt_with_child_orders(gtt)
            return {"source": "gtt", "gtt": enriched}

        child_ids = [oid for oid in (entry_order_id, target_order_id) if oid]
        child_snapshots: dict[str, dict] = {}
        for child_id in child_ids:
            snapshot = await self.latest_order_snapshot(child_id)
            if snapshot:
                child_snapshots[child_id] = snapshot

        if child_snapshots:
            return {"source": "child_orders", "child_orders": child_snapshots}

        return None

    def fill_paper_mock_order(self, order_id: str, fill_price: float) -> None:
        """Mark a paper mock order as fully filled at the given price."""
        snapshot = self._mock_orders.get(order_id)
        if not snapshot:
            return
        qty = int(snapshot.get("quantity") or 0)
        filled = dict(snapshot)
        filled["status"] = "complete"
        filled["filled_quantity"] = qty
        filled["pending_quantity"] = 0
        filled["average_price"] = float(fill_price)
        self._mock_orders[order_id] = filled

    def _mock_sl_order(
        self,
        instrument_key: str,
        quantity: int,
        trigger_price: float,
        limit_price: float,
    ) -> dict:
        order_id = f"SL-MOCK-{uuid.uuid4().hex[:8].upper()}"
        logger.info(
            "Paper SL SELL: %s x%d trigger %.2f limit %.2f",
            instrument_key,
            quantity,
            trigger_price,
            limit_price,
        )
        snapshot = {
            "order_id": order_id,
            "status": "open",
            "instrument_key": instrument_key,
            "instrument_token": instrument_key,
            "quantity": quantity,
            "filled_quantity": 0,
            "pending_quantity": quantity,
            "price": limit_price,
            "trigger_price": trigger_price,
            "average_price": 0,
            "order_type": "SL",
            "transaction_type": "SELL",
        }
        self._mock_orders[order_id] = snapshot
        return {
            "order_id": order_id,
            "status": "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": limit_price,
            "trigger_price": trigger_price,
            "target_price": limit_price,
            "order_type": "SL_SELL",
            "transaction_type": "SELL",
            "phase": "sell_pending",
            "paper_trading": True,
            "sandbox": True,
            "broker_status": "placed",
        }

    def _mock_limit_order(
        self,
        instrument_key: str,
        quantity: int,
        price: float,
        transaction_type: str,
    ) -> dict:
        order_id = f"LIMIT-MOCK-{uuid.uuid4().hex[:8].upper()}"
        tx = transaction_type.upper()
        phase = "awaiting_sell" if tx == "BUY" else "sell_pending"
        logger.info(
            "Paper LIMIT %s: %s x%d @ %.2f",
            tx,
            instrument_key,
            quantity,
            price,
        )
        snapshot = {
            "order_id": order_id,
            "status": "open",
            "instrument_key": instrument_key,
            "instrument_token": instrument_key,
            "quantity": quantity,
            "filled_quantity": 0,
            "pending_quantity": quantity,
            "price": price,
            "average_price": 0,
            "order_type": f"LIMIT_{tx}",
            "transaction_type": tx,
        }
        self._mock_orders[order_id] = snapshot
        return {
            "order_id": order_id,
            "status": "awaiting_sell" if tx == "BUY" else "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": Decimal(str(price)),
            "entry_price": price if tx == "BUY" else None,
            "target_price": price if tx == "SELL" else None,
            "order_type": f"LIMIT_{tx}",
            "transaction_type": tx,
            "phase": phase,
            "paper_trading": True,
            "sandbox": True,
            "broker_status": "placed",
        }

    def _mock_order(
        self,
        instrument_key: str,
        quantity: int,
        transaction_type: str,
        *,
        fill_price: float | None = None,
    ) -> dict:
        order_id = f"MOCK-{uuid.uuid4().hex[:8].upper()}"
        tx = transaction_type.upper()
        if fill_price is None or fill_price <= 0:
            fill_price = 185.50
        logger.info(
            "Paper MARKET %s: %s x%d @ %.2f",
            tx,
            instrument_key,
            quantity,
            fill_price,
        )
        snapshot = {
            "order_id": order_id,
            "status": "complete",
            "instrument_key": instrument_key,
            "instrument_token": instrument_key,
            "quantity": quantity,
            "filled_quantity": quantity,
            "pending_quantity": 0,
            "price": 0,
            "average_price": fill_price,
            "order_type": "MARKET",
            "transaction_type": tx,
        }
        self._mock_orders[order_id] = snapshot
        return {
            "order_id": order_id,
            "status": "filled",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": float(fill_price),
            "entry_price": float(fill_price) if tx == "BUY" else None,
            "transaction_type": transaction_type,
            "order_type": "MARKET_BUY" if tx == "BUY" else "MARKET_SELL",
            "phase": "awaiting_sell" if tx == "BUY" else "complete",
            "paper_trading": True,
            "sandbox": True,
            "broker_status": "complete",
        }

    def _mock_gtt_buy(
        self,
        instrument_key: str,
        quantity: int,
        entry_price: float,
    ) -> dict:
        gtt_id = f"GTT-BUY-MOCK-{uuid.uuid4().hex[:8].upper()}"
        logger.info(
            "Paper GTT buy: %s x%d entry=%.2f",
            instrument_key,
            quantity,
            entry_price,
        )
        return {
            "order_id": gtt_id,
            "gtt_order_id": gtt_id,
            "buy_gtt_order_id": gtt_id,
            "status": "pending",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": Decimal(str(entry_price)),
            "entry_price": entry_price,
            "order_type": "GTT_BUY",
            "transaction_type": "BUY",
            "phase": "buy_pending",
            "paper_trading": True,
            "sandbox": True,
        }

    def _mock_gtt_sell(
        self,
        instrument_key: str,
        quantity: int,
        target_price: float,
    ) -> dict:
        gtt_id = f"GTT-SELL-MOCK-{uuid.uuid4().hex[:8].upper()}"
        logger.info(
            "Paper GTT sell: %s x%d target=%.2f",
            instrument_key,
            quantity,
            target_price,
        )
        return {
            "order_id": gtt_id,
            "gtt_order_id": gtt_id,
            "sell_gtt_order_id": gtt_id,
            "status": "active",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "target_price": target_price,
            "order_type": "GTT_SELL",
            "transaction_type": "SELL",
            "phase": "sell_pending",
            "paper_trading": True,
            "sandbox": True,
        }

    def _mock_gtt_order(
        self,
        instrument_key: str,
        quantity: int,
        entry_price: float,
        target_price: float,
    ) -> dict:
        gtt_id = f"GTT-MOCK-{uuid.uuid4().hex[:8].upper()}"
        logger.info(
            "Paper GTT bracket: BUY %s x%d entry=%.2f target=%.2f",
            instrument_key,
            quantity,
            entry_price,
            target_price,
        )
        return {
            "order_id": gtt_id,
            "gtt_order_id": gtt_id,
            "status": "active",
            "instrument_key": instrument_key,
            "quantity": quantity,
            "price": Decimal(str(entry_price)),
            "entry_price": entry_price,
            "target_price": target_price,
            "order_type": "GTT",
            "transaction_type": "BUY",
            "paper_trading": True,
            "sandbox": True,
        }
