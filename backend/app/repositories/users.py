"""Users and shops.

Users are looked up by username at login, before any shop is known, so this module is
the one place that reads ``users`` without a shop filter. Everything after login goes
through ``current_user`` and ``current_shop`` in ``app.deps``.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Shop, User


def find_user_by_username(session: Session, username: str) -> User | None:
    return session.scalars(select(User).where(User.username == username)).one_or_none()


class UsernameTaken(Exception):
    """Another account already uses this username."""


def create_owner_account(
    session: Session,
    *,
    username: str,
    password_hash: str,
    shop_name: str,
    gstin: str | None,
    language: str,
) -> User:
    """Create a shop and its owner login in one transaction.

    Raises ``UsernameTaken`` when the username exists, including when two signups race
    and the unique index on ``users.username`` rejects the second one.
    """
    if find_user_by_username(session, username) is not None:
        raise UsernameTaken(username)
    shop = Shop(name=shop_name, gstin=gstin, state_code=gstin[:2] if gstin else None)
    session.add(shop)
    session.flush()
    user = User(
        shop_id=shop.id,
        username=username,
        password_hash=password_hash,
        role="owner",
        language=language,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise UsernameTaken(username) from exc
    return user


def get_user(session: Session, user_id: int) -> User | None:
    return session.get(User, user_id)


def get_shop(session: Session, shop_id: int) -> Shop | None:
    return session.get(Shop, shop_id)
