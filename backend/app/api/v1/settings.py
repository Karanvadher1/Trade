import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import SettingsResponse, SettingsUpdate
from app.config import get_settings
from app.infrastructure.database.models import UserModel
from app.infrastructure.database.repositories.settings_repository import SettingsRepository
from app.infrastructure.database.repositories.user_repository import UserRepository
from app.infrastructure.database.session import get_db_session
from app.services.app_settings import (
    apply_settings_response,
    default_settings_response,
    get_effective_settings,
    merge_settings_update,
    persisted_settings_fields,
    settings_response_from_row,
)

router = APIRouter(prefix="/settings", tags=["settings"])

# Backward compatibility for modules that import _runtime_settings directly.
_runtime_settings = get_effective_settings()


def _sync_runtime_alias() -> None:
    global _runtime_settings
    _runtime_settings = get_effective_settings()


async def _resolve_user(session: AsyncSession) -> UserModel | None:
    user_repo = UserRepository(session)
    user = await user_repo.get_active_with_token()
    if user:
        return user
    app_settings = get_settings()
    return await user_repo.get_by_email(app_settings.default_user_email)


async def _ensure_user(session: AsyncSession) -> UserModel:
    user = await _resolve_user(session)
    if user:
        return user
    app_settings = get_settings()
    user = UserModel(
        id=uuid.uuid4(),
        email=app_settings.default_user_email,
        is_active=True,
    )
    session.add(user)
    await session.flush()
    return user


async def load_persisted_settings(session: AsyncSession) -> SettingsResponse:
    try:
        user = await _resolve_user(session)
        if not user:
            return get_effective_settings()
        row = await SettingsRepository(session).get_for_user(user.id)
        if not row:
            return get_effective_settings()
        response = settings_response_from_row(row, get_effective_settings())
        apply_settings_response(response)
        _sync_runtime_alias()
        return response
    except Exception as exc:
        import logging

        logging.getLogger(__name__).warning(
            "Could not load persisted settings — using defaults: %s", exc
        )
        return get_effective_settings()


@router.get("", response_model=SettingsResponse)
async def get_settings_endpoint(session: AsyncSession = Depends(get_db_session)):
    """Return in-memory settings; hydrate from DB once per process if never loaded."""
    if not getattr(get_settings_endpoint, "_db_hydrated", False):
        await load_persisted_settings(session)
        get_settings_endpoint._db_hydrated = True  # type: ignore[attr-defined]
    _sync_runtime_alias()
    return get_effective_settings()


@router.put("", response_model=SettingsResponse)
async def update_settings(
    update: SettingsUpdate,
    session: AsyncSession = Depends(get_db_session),
):
    await load_persisted_settings(session)
    response = merge_settings_update(update)
    user = await _ensure_user(session)
    repo = SettingsRepository(session)
    row = await repo.get_or_create(
        user.id,
        **persisted_settings_fields(default_settings_response()),
    )
    await repo.apply_response(row, persisted_settings_fields(response))
    await session.commit()
    apply_settings_response(response)
    _sync_runtime_alias()
    return response
