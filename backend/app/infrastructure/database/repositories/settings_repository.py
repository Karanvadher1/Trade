import uuid
from datetime import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import SettingsModel


class SettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_for_user(self, user_id: uuid.UUID) -> SettingsModel | None:
        result = await self._session.execute(
            select(SettingsModel).where(SettingsModel.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_or_create(self, user_id: uuid.UUID, **defaults) -> SettingsModel:
        row = await self.get_for_user(user_id)
        if row:
            return row
        normalized = dict(defaults)
        for key in ("market_open_time", "market_close_time"):
            value = normalized.get(key)
            if isinstance(value, str):
                parts = value.split(":")
                normalized[key] = time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
        row = SettingsModel(user_id=user_id, **normalized)
        self._session.add(row)
        await self._session.flush()
        return row

    async def apply_response(self, row: SettingsModel, data: dict) -> SettingsModel:
        for key, value in data.items():
            if not hasattr(row, key):
                continue
            if value is None:
                continue
            if key in ("market_open_time", "market_close_time") and isinstance(value, str):
                parts = value.split(":")
                hour = int(parts[0])
                minute = int(parts[1]) if len(parts) > 1 else 0
                value = time(hour, minute)
            setattr(row, key, value)
        await self._session.flush()
        return row
