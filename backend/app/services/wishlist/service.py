"""Wishlist CRUD — user-owned lists of equity instruments."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.database.models import (
    EquityInstrumentModel,
    UserModel,
    WishlistModel,
    WishlistStockModel,
)
from app.infrastructure.database.repositories.user_repository import UserRepository


class WishlistService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def resolve_user(self) -> UserModel:
        repo = UserRepository(self._session)
        user = await repo.get_active_with_token()
        if user:
            return user
        result = await self._session.execute(
            select(UserModel).where(UserModel.is_active.is_(True)).order_by(UserModel.updated_at.desc()).limit(1)
        )
        user = result.scalar_one_or_none()
        if not user:
            raise PermissionError("No active user — authenticate first")
        return user

    async def list_wishlists(self, user: UserModel) -> list[dict]:
        result = await self._session.execute(
            select(WishlistModel)
            .where(WishlistModel.user_id == user.id)
            .order_by(WishlistModel.sort_order.asc(), WishlistModel.created_at.asc())
        )
        rows = list(result.scalars().all())
        out = []
        for w in rows:
            count = await self._session.execute(
                select(func.count())
                .select_from(WishlistStockModel)
                .where(WishlistStockModel.wishlist_id == w.id)
            )
            out.append(
                {
                    "id": str(w.id),
                    "name": w.name,
                    "sort_order": w.sort_order,
                    "stock_count": int(count.scalar() or 0),
                    "created_at": w.created_at.isoformat() if w.created_at else None,
                    "updated_at": w.updated_at.isoformat() if w.updated_at else None,
                }
            )
        return out

    async def create(self, user: UserModel, name: str) -> dict:
        name = name.strip()
        if not name:
            raise ValueError("Wishlist name is required")
        max_order = await self._session.execute(
            select(func.coalesce(func.max(WishlistModel.sort_order), -1)).where(
                WishlistModel.user_id == user.id
            )
        )
        order = int(max_order.scalar() or -1) + 1
        row = WishlistModel(
            id=uuid.uuid4(),
            user_id=user.id,
            name=name,
            sort_order=order,
        )
        self._session.add(row)
        await self._session.flush()
        return {
            "id": str(row.id),
            "name": row.name,
            "sort_order": row.sort_order,
            "stock_count": 0,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    async def get_owned(self, user: UserModel, wishlist_id: uuid.UUID) -> WishlistModel | None:
        result = await self._session.execute(
            select(WishlistModel).where(
                WishlistModel.id == wishlist_id,
                WishlistModel.user_id == user.id,
            )
        )
        return result.scalar_one_or_none()

    async def rename(self, user: UserModel, wishlist_id: uuid.UUID, name: str) -> dict:
        name = name.strip()
        if not name:
            raise ValueError("Wishlist name is required")
        row = await self.get_owned(user, wishlist_id)
        if not row:
            raise LookupError("Wishlist not found")
        row.name = name
        row.updated_at = datetime.now(timezone.utc)
        await self._session.flush()
        return {"id": str(row.id), "name": row.name}

    async def delete_wishlist(self, user: UserModel, wishlist_id: uuid.UUID) -> None:
        row = await self.get_owned(user, wishlist_id)
        if not row:
            raise LookupError("Wishlist not found")
        await self._session.delete(row)
        await self._session.flush()

    async def list_stocks(
        self,
        user: UserModel,
        wishlist_id: uuid.UUID | None,
        *,
        all_lists: bool = False,
    ) -> list[dict]:
        if all_lists:
            stmt = (
                select(WishlistStockModel)
                .options(
                    selectinload(WishlistStockModel.equity),
                    selectinload(WishlistStockModel.wishlist),
                )
                .join(WishlistModel)
                .where(WishlistModel.user_id == user.id)
                .order_by(WishlistStockModel.sort_order.asc(), WishlistStockModel.created_at.asc())
            )
            result = await self._session.execute(stmt)
            rows = list(result.scalars().all())
            # Deduplicate by equity_id, keep first occurrence
            seen: set[uuid.UUID] = set()
            unique: list[WishlistStockModel] = []
            for r in rows:
                if r.equity_id in seen:
                    continue
                seen.add(r.equity_id)
                unique.append(r)
            return [self._serialize_stock(r, include_wishlist=True) for r in unique]

        if wishlist_id is None:
            return []
        owned = await self.get_owned(user, wishlist_id)
        if not owned:
            raise LookupError("Wishlist not found")
        result = await self._session.execute(
            select(WishlistStockModel)
            .options(selectinload(WishlistStockModel.equity))
            .where(WishlistStockModel.wishlist_id == wishlist_id)
            .order_by(WishlistStockModel.sort_order.asc(), WishlistStockModel.created_at.asc())
        )
        return [self._serialize_stock(r) for r in result.scalars().all()]

    async def add_stock(
        self,
        user: UserModel,
        wishlist_id: uuid.UUID,
        equity_id: uuid.UUID,
    ) -> dict:
        owned = await self.get_owned(user, wishlist_id)
        if not owned:
            raise LookupError("Wishlist not found")
        equity = await self._session.get(EquityInstrumentModel, equity_id)
        if not equity:
            raise LookupError("Stock not found")
        max_order = await self._session.execute(
            select(func.coalesce(func.max(WishlistStockModel.sort_order), -1)).where(
                WishlistStockModel.wishlist_id == wishlist_id
            )
        )
        order = int(max_order.scalar() or -1) + 1
        existing = await self._session.execute(
            select(WishlistStockModel).where(
                WishlistStockModel.wishlist_id == wishlist_id,
                WishlistStockModel.equity_id == equity_id,
            )
        )
        if existing.scalar_one_or_none():
            raise ValueError("Stock already in this wishlist")
        row = WishlistStockModel(
            id=uuid.uuid4(),
            wishlist_id=wishlist_id,
            equity_id=equity_id,
            sort_order=order,
        )
        self._session.add(row)
        await self._session.flush()
        result = await self._session.execute(
            select(WishlistStockModel)
            .options(selectinload(WishlistStockModel.equity))
            .where(WishlistStockModel.id == row.id)
        )
        return self._serialize_stock(result.scalar_one())

    async def remove_stock(
        self,
        user: UserModel,
        wishlist_id: uuid.UUID,
        equity_id: uuid.UUID,
    ) -> None:
        owned = await self.get_owned(user, wishlist_id)
        if not owned:
            raise LookupError("Wishlist not found")
        await self._session.execute(
            delete(WishlistStockModel).where(
                WishlistStockModel.wishlist_id == wishlist_id,
                WishlistStockModel.equity_id == equity_id,
            )
        )
        await self._session.flush()

    async def membership_map(
        self, user: UserModel, equity_ids: list[uuid.UUID]
    ) -> dict[str, list[str]]:
        """equity_id -> list of wishlist ids containing it."""
        if not equity_ids:
            return {}
        result = await self._session.execute(
            select(WishlistStockModel.equity_id, WishlistStockModel.wishlist_id)
            .join(WishlistModel)
            .where(
                WishlistModel.user_id == user.id,
                WishlistStockModel.equity_id.in_(equity_ids),
            )
        )
        out: dict[str, list[str]] = {}
        for eid, wid in result.all():
            key = str(eid)
            out.setdefault(key, []).append(str(wid))
        return out

    @staticmethod
    def _serialize_stock(row: WishlistStockModel, *, include_wishlist: bool = False) -> dict:
        equity = row.equity
        payload = {
            "id": str(row.id),
            "wishlist_id": str(row.wishlist_id),
            "equity_id": str(row.equity_id),
            "symbol": equity.trading_symbol if equity else None,
            "company_name": equity.company_name if equity else None,
            "instrument_key": equity.instrument_key if equity else None,
            "sort_order": row.sort_order,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        if include_wishlist and getattr(row, "wishlist", None):
            payload["wishlist_name"] = row.wishlist.name
        return payload
