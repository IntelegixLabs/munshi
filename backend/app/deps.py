"""FastAPI dependencies for authentication and tenancy.

``current_user`` turns the bearer token into a user. ``current_shop`` gives that user's
shop. ``require_owner`` blocks accountants from write routes (requirement 4.8).
A missing, malformed, wrongly signed or expired token gives ``401`` (requirement 4.5).
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Shop, User
from app.repositories.users import get_shop, get_user
from app.security import InvalidTokenError, decode_access_token

# auto_error=False so that a missing header gives 401, the same as a bad token.
_bearer = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise _unauthorized()
    try:
        user_id = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise _unauthorized() from None
    user = get_user(db, user_id)
    if user is None:  # the user was deleted after the token was issued
        raise _unauthorized()
    return user


def current_shop(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> Shop:
    shop = get_shop(db, user.shop_id)
    if shop is None:
        raise _unauthorized()
    return shop


def require_owner(user: User = Depends(current_user)) -> User:
    if user.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can make changes",
        )
    return user
