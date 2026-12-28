"""Signup, login, the signed-in user's profile (view and edit), and the language setting."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import current_shop, current_user
from app.models import Shop, User
from app.repositories.users import UsernameTaken, create_owner_account, find_user_by_username
from app.schemas.auth import (
    LanguageUpdate,
    LoginRequest,
    MeOut,
    ProfileUpdate,
    ShopOut,
    SignupRequest,
    TokenResponse,
)
from app.security import (
    burn_password_check,
    create_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

# Longer than any real password. Anything longer is refused before hashing, with the
# same response as a wrong password, so a huge body cannot be used to burn CPU.
MAX_PASSWORD_LENGTH = 1024

_INVALID_LOGIN = "Invalid username or password"


def _invalid_login() -> HTTPException:
    """One response for an unknown user and a wrong password (requirement 4.2)."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=_INVALID_LOGIN,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _me(user: User, shop: Shop) -> MeOut:
    return MeOut(
        username=user.username,
        name=user.username,
        role=user.role,  # type: ignore[arg-type]
        language=user.language,  # type: ignore[arg-type]
        shop=ShopOut(id=shop.id, name=shop.name, gstin=shop.gstin, state_code=shop.state_code),
    )


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    if len(body.password) > MAX_PASSWORD_LENGTH:
        raise _invalid_login()
    user = find_user_by_username(db, body.username)
    if user is None:
        burn_password_check(body.password)  # same work as a real check
        raise _invalid_login()
    if not verify_password(user.password_hash, body.password):
        raise _invalid_login()
    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def signup(body: SignupRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Open signup: create a shop and its owner, and sign the new owner in."""
    try:
        user = create_owner_account(
            db,
            username=body.username,
            password_hash=hash_password(body.password),
            shop_name=body.shop_name,
            gstin=body.gstin,
            language=body.language,
        )
    except UsernameTaken:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Username is already taken"
        ) from None
    return TokenResponse(access_token=create_access_token(user.id))


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), shop: Shop = Depends(current_shop)) -> MeOut:
    return _me(user, shop)


@router.patch("/me", response_model=MeOut)
def update_profile(
    body: ProfileUpdate,
    user: User = Depends(current_user),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
) -> MeOut:
    """Change the username, the password and/or the shop name.

    The username and password belong to the signed-in user and need the current password.
    The shop name belongs to the shop, so only the owner may change it. A wrong current
    password is ``400``, not ``401``, so the app does not mistake it for an expired session.
    """
    if body.shop_name is not None and user.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can change the shop name",
        )

    if body.username is not None or body.password is not None:
        if body.current_password is None or not verify_password(
            user.password_hash, body.current_password
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect",
            )

    if body.username is not None and body.username != user.username:
        holder = find_user_by_username(db, body.username)
        if holder is not None and holder.id != user.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Username is already taken"
            )
        user.username = body.username
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    if body.shop_name is not None:
        shop.name = body.shop_name

    try:
        db.commit()
    except IntegrityError:  # two people took the same username at once
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Username is already taken"
        ) from None
    return _me(user, shop)


@router.patch("/me/language", response_model=MeOut)
def set_language(
    body: LanguageUpdate,
    user: User = Depends(current_user),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
) -> MeOut:
    """Store the user's language (requirement 25.5). Accountants may change their own."""
    user.language = body.language
    db.commit()
    return _me(user, shop)
