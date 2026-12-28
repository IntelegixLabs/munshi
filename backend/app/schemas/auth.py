"""Login and profile schemas."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.rules.gstin import is_valid as gstin_is_valid

Language = Literal["en", "hi"]


class LoginRequest(BaseModel):
    """Credentials. Any text is accepted here, so a bad value gives the same ``401`` as a
    wrong password and the response never says which part was wrong (requirement 4.2)."""

    username: str
    password: str


MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
USERNAME_PATTERN = r"^[a-z0-9][a-z0-9_.-]{2,63}$"


class SignupRequest(BaseModel):
    """Open signup: creates one shop and its owner login.

    The username is lowercased so ``Lakshmi`` and ``lakshmi`` cannot be two accounts. The
    GSTIN is optional (not every shop is registered). When given it must pass the
    checksum, and the shop's state code is taken from its first two digits.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    shop_name: str = Field(min_length=1, max_length=200)
    gstin: str | None = None
    language: Language = "en"

    @field_validator("username")
    @classmethod
    def _username(cls, value: str) -> str:
        value = value.lower()
        if re.fullmatch(USERNAME_PATTERN, value) is None:
            raise ValueError("Username must be 3 to 64 characters: a-z, 0-9, _ . -")
        return value

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        value = value.upper()
        if not gstin_is_valid(value):
            raise ValueError("GSTIN is not valid")
        return value


class ProfileUpdate(BaseModel):
    """Edit the signed-in user's own login and the shop name (``PATCH /auth/me``).

    Every field is optional but at least one must be sent. Changing the username or the
    password also needs ``current_password``, so a stolen session token alone cannot take
    over the account. The username follows the same rules as signup.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    username: str | None = None
    shop_name: str | None = Field(default=None, min_length=1, max_length=200)
    password: str | None = Field(
        default=None, min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH
    )
    current_password: str | None = Field(default=None, max_length=MAX_PASSWORD_LENGTH)

    @field_validator("username")
    @classmethod
    def _username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.lower()
        if re.fullmatch(USERNAME_PATTERN, value) is None:
            raise ValueError("Username must be 3 to 64 characters: a-z, 0-9, _ . -")
        return value

    @model_validator(mode="after")
    def _needs_something_and_proof(self) -> ProfileUpdate:
        if self.username is None and self.shop_name is None and self.password is None:
            raise ValueError("Nothing to change")
        if (self.username is not None or self.password is not None) and not self.current_password:
            raise ValueError("current_password is required to change the username or password")
        return self


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class LanguageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Language


class ShopOut(BaseModel):
    id: int
    name: str
    gstin: str | None
    state_code: str | None


class MeOut(BaseModel):
    username: str
    # Users have no separate display name yet, so ``name`` repeats the username.
    name: str
    role: Literal["owner", "accountant"]
    language: Language
    shop: ShopOut
