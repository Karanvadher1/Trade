from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.interfaces.repositories import IAuditLogRepository, INotificationRepository
from app.infrastructure.database.models import AuditLogModel, NotificationModel


class AuditLogRepository(IAuditLogRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def log(
        self,
        action: str,
        entity_type: str,
        entity_id: str,
        details: dict,
        user_id: UUID | None = None,
    ) -> None:
        self._session.add(
            AuditLogModel(
                user_id=user_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                details=details,
            )
        )
        await self._session.flush()


class NotificationRepository(INotificationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(
        self,
        user_id: UUID | None,
        signal_id: UUID | None,
        channel: str,
        title: str,
        body: str,
        status: str,
        metadata: dict | None = None,
    ) -> None:
        from datetime import datetime

        self._session.add(
            NotificationModel(
                user_id=user_id,
                signal_id=signal_id,
                channel=channel,
                title=title,
                body=body,
                status=status,
                sent_at=datetime.utcnow() if status == "sent" else None,
                metadata_=metadata,
            )
        )
        await self._session.flush()
