import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import UserModel


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_email(self, email: str) -> UserModel | None:
        result = await self._session.execute(
            select(UserModel).where(UserModel.email == email)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: uuid.UUID) -> UserModel | None:
        result = await self._session.execute(
            select(UserModel).where(UserModel.id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_active_with_token(self) -> UserModel | None:
        result = await self._session.execute(
            select(UserModel)
            .where(
                UserModel.is_active.is_(True),
                UserModel.access_token_encrypted.isnot(None),
            )
            .order_by(UserModel.updated_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def upsert_user_tokens(
        self,
        email: str,
        access_token_encrypted: str,
        refresh_token_encrypted: str,
        token_expires_at: datetime,
        upstox_user_id: str | None = None,
    ) -> UserModel:
        user = await self.get_by_email(email)
        if user:
            user.access_token_encrypted = access_token_encrypted
            user.refresh_token_encrypted = refresh_token_encrypted
            user.token_expires_at = token_expires_at
            user.upstox_user_id = upstox_user_id or user.upstox_user_id
            user.updated_at = datetime.now(timezone.utc)
        else:
            user = UserModel(
                id=uuid.uuid4(),
                email=email,
                upstox_user_id=upstox_user_id,
                access_token_encrypted=access_token_encrypted,
                refresh_token_encrypted=refresh_token_encrypted,
                token_expires_at=token_expires_at,
                is_active=True,
            )
            self._session.add(user)
        await self._session.flush()
        return user

    async def update_tokens(
        self,
        user: UserModel,
        access_token_encrypted: str,
        refresh_token_encrypted: str,
        token_expires_at: datetime,
    ) -> UserModel:
        user.access_token_encrypted = access_token_encrypted
        user.refresh_token_encrypted = refresh_token_encrypted
        user.token_expires_at = token_expires_at
        user.updated_at = datetime.now(timezone.utc)
        await self._session.flush()
        return user

    async def clear_user_tokens(self, user: UserModel) -> None:
        user.access_token_encrypted = None
        user.refresh_token_encrypted = None
        user.token_expires_at = None
        user.updated_at = datetime.now(timezone.utc)
        await self._session.flush()
