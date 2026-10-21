"""User wishlist CRUD for Chart Patterns equities."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.upstox_token import ensure_upstox_token
from app.infrastructure.database.session import get_db_session
from app.services.wishlist.service import WishlistService

router = APIRouter(prefix="/wishlists", tags=["wishlists"])


class CreateWishlistBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class RenameWishlistBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class AddStockBody(BaseModel):
    equity_id: uuid.UUID


async def _svc(session: AsyncSession) -> tuple[WishlistService, object]:
    svc = WishlistService(session)
    try:
        user = await svc.resolve_user()
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return svc, user


@router.get("")
async def list_wishlists(
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    return {"data": await svc.list_wishlists(user)}


@router.post("")
async def create_wishlist(
    body: CreateWishlistBody,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    try:
        row = await svc.create(user, body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await session.commit()
    return row


@router.put("/{wishlist_id}")
async def rename_wishlist(
    wishlist_id: uuid.UUID,
    body: RenameWishlistBody,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    try:
        row = await svc.rename(user, wishlist_id, body.name)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await session.commit()
    return row


@router.delete("/{wishlist_id}")
async def delete_wishlist(
    wishlist_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    try:
        await svc.delete_wishlist(user, wishlist_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return {"status": "ok"}


@router.get("/{wishlist_id}/stocks")
async def list_wishlist_stocks(
    wishlist_id: str,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    if wishlist_id == "all":
        stocks = await svc.list_stocks(user, None, all_lists=True)
        return {"data": stocks, "wishlist_id": "all"}
    try:
        wid = uuid.UUID(wishlist_id)
        stocks = await svc.list_stocks(user, wid)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid wishlist id") from exc
    return {"data": stocks, "wishlist_id": wishlist_id}


@router.post("/{wishlist_id}/stocks")
async def add_wishlist_stock(
    wishlist_id: uuid.UUID,
    body: AddStockBody,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    try:
        row = await svc.add_stock(user, wishlist_id, body.equity_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return row


@router.delete("/{wishlist_id}/stocks/{equity_id}")
async def remove_wishlist_stock(
    wishlist_id: uuid.UUID,
    equity_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
):
    svc, user = await _svc(session)
    try:
        await svc.remove_stock(user, wishlist_id, equity_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return {"status": "ok"}
