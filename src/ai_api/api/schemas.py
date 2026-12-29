"""Pydantic schemas for admin API request/response."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
    model_validator,
)

from ai_api.models import AllocationStatus

ResourceModelStr = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z0-9_\-./]+$", min_length=1, max_length=128),
]
MemberIdStr = Annotated[str, StringConstraints(min_length=26, max_length=26)]
SubjectStr = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class CreateAllocationRequest(BaseModel):
    member_id: MemberIdStr | None = None
    # NOTE: `subject` is a backward-compat alias from Phase 1 tests. When given,
    # the endpoint auto-creates an external Member. Remove in Phase 7 polish
    # after all tests are migrated.
    subject: SubjectStr | None = None
    resource_model: ResourceModelStr
    note: str | None = Field(default=None, max_length=500)
    # Phase 33 (046): optional monthly USD spend cap. None = no cost cap.
    quota_cost_usd_per_month: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _require_either(self) -> CreateAllocationRequest:
        if self.member_id is None and not self.subject:
            raise ValueError("either member_id or subject must be provided")
        return self


class AllocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    member_id: str
    subject_snapshot: str
    resource_model: str
    display_name: str | None = None  # catalog display name of resource_model, if any
    status: AllocationStatus
    created_at: datetime
    revoked_at: datetime | None
    created_by: str
    note: str | None
    token_prefix: str | None = None  # Phase 18: representative credential prefix
    # Phase 3a
    quota_tokens_per_month: int | None = None
    # Phase 33 (046): monthly USD spend cap (None = no cost cap)
    quota_cost_usd_per_month: Decimal | None = None
    is_service_allocation: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def subject(self) -> str:
        """Phase 1 compat: subject == subject_snapshot."""
        return self.subject_snapshot


class AllocationCreatedOut(AllocationOut):
    token: str


# ---- Phase 18: per-device credentials ----

CredentialNameStr = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class AddCredentialRequest(BaseModel):
    name: CredentialNameStr


class CredentialOut(BaseModel):
    """A per-device credential without plaintext (list/detail view)."""

    id: str
    name: str
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    status: str  # "active" | "revoked"


class CredentialCreatedOut(BaseModel):
    """Returned once on creation — carries the plaintext token."""

    id: str
    name: str
    token: str
    token_prefix: str


# ---- Phase 20: scoped application credentials (M:N) ----


class AllocationRef(BaseModel):
    allocation_id: str
    resource_model: str
    display_name: str | None = None
    status: str


class AppCredentialOut(BaseModel):
    """An application key (member-owned, scoped to a set of allocations); no plaintext."""

    id: str
    name: str
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    status: str  # active | revoked | expired | disabled
    kind: str | None = None  # public_device | own_device | program; None = older key
    expires_at: datetime | None = None
    idle: bool = False  # not used for 90 days
    fixed: bool = False  # a service key: only the models listed below
    allocations: list[AllocationRef]


class AppCredentialCreatedOut(BaseModel):
    """Returned once on create/rotate — carries the plaintext token."""

    id: str
    name: str
    token: str
    token_prefix: str
    allocations: list[AllocationRef]


class CreateAppCredentialRequest(BaseModel):
    name: CredentialNameStr
    allocation_ids: list[str] = Field(default_factory=list)


class ScopePatchRequest(BaseModel):
    # Phase 21: optionally rename the key in the same "edit" call (label only —
    # does not affect token or scope). Empty string is rejected (min_length 1).
    name: CredentialNameStr | None = None
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)


class CallRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    request_id: str
    allocation_id: str | None
    subject: str | None
    model: str | None
    started_at: datetime
    finished_at: datetime
    status_code: int
    outcome: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    # spec 056: per-record cost + non-token metering (None ⇒ unpriced / token unit).
    reasoning_tokens: int | None = None
    cached_tokens: int | None = None
    cost_usd: Decimal | None = None
    quantity: int | None = None
    unit: str | None = None
    error_message: str | None


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
