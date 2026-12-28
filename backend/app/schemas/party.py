"""Party (supplier and customer) schemas."""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas.auth import Language

PartyKind = Literal["supplier", "customer"]
Registration = Literal["regular", "composition", "unregistered"]
MsmeClass = Literal["none", "micro", "small", "medium"]
Activity = Literal["trader", "manufacturer", "service"]

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
# Shape only (15 letters and digits). The checksum is the rules engine's job.
def _normalise_gstin(value: Any) -> Any:
    # Runs before the pattern check, so "10qlhfo3278c3zj " is stored as upper case.
    return value.strip().upper() if isinstance(value, str) else value


Gstin = Annotated[
    str, BeforeValidator(_normalise_gstin), StringConstraints(pattern=r"^[0-9A-Z]{15}$")
]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
Days = Annotated[int, Field(ge=0, le=3650)]


class PartyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: PartyKind
    name: Name
    gstin: Gstin | None = None
    phone: Phone | None = None
    registration: Registration = "regular"
    msme_class: MsmeClass = "none"
    activity: Activity = "trader"
    credit_days: Days = 0
    written_agreement: bool = False
    agreed_days: Days | None = None
    language: Language = "en"


class PartyUpdate(BaseModel):
    """Fields to change. Fields left out stay as they are. ``kind`` cannot change."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    gstin: Gstin | None = None
    phone: Phone | None = None
    registration: Registration | None = None
    msme_class: MsmeClass | None = None
    activity: Activity | None = None
    credit_days: Days | None = None
    written_agreement: bool | None = None
    agreed_days: Days | None = None
    language: Language | None = None

    # Columns that accept NULL. For the others, an explicit null is an error.
    _CLEARABLE: ClassVar[frozenset[str]] = frozenset({"gstin", "phone", "agreed_days"})

    @model_validator(mode="after")
    def _no_null_for_required_fields(self) -> "PartyUpdate":
        for field in self.model_fields_set:
            if getattr(self, field) is None and field not in self._CLEARABLE:
                raise ValueError(f"{field} cannot be null")
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class PartyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: PartyKind
    name: str
    gstin: str | None
    phone: str | None
    registration: Registration
    msme_class: MsmeClass
    activity: Activity
    credit_days: int
    written_agreement: bool
    agreed_days: int | None
    language: Language
