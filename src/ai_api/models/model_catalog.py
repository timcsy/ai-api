"""ModelCatalog ORM model — Phase 4.

Describes one AI model entry. list-valued fields stored as JSON columns
(Postgres JSONB / SQLite JSON), per research.md §1.
"""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Index,
    Integer,
    String,
    Text,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base


class DefaultAccess(enum.StrEnum):
    open = "open"
    restricted = "restricted"


class ModelCatalog(Base):
    __tablename__ = "model_catalog"

    slug: Mapped[str] = mapped_column(String(128), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    family: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    modality_input: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    modality_output: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    capabilities: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    context_window: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_tier: Mapped[str] = mapped_column(String(8), nullable=False)
    recommended_for: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    example_request: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    official_doc_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    deprecation_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Phase 5: access policy
    default_access: Mapped[DefaultAccess] = mapped_column(
        Enum(DefaultAccess, native_enum=False, length=16),
        nullable=False,
        default=DefaultAccess.open,
    )
    # Group ids (spec 063). The tag columns are only read by the previous version.
    allowed_groups: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    denied_groups: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    # Organisations that may use it (spec 064); None → all. Holds on top of the groups.
    org_ids: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    allowed_tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    denied_tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    # Phase 6: self-service allocation
    self_service_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Unused, like Allocation.quota_tokens_per_month.
    self_service_default_quota: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # Phase 23: LiteLLM registry provenance — {base_model_key, imported_version,
    # field_sources: {field: litellm|borrowed|manual}, snapshot: {field: value}}.
    # Null for hand-entered models (zero regression).
    litellm_sync: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, default=None)
    # Phase: pin this model to ONE provider credential (by id). When set, the proxy
    # routes the model to exactly that credential (e.g. the Azure resource that
    # actually hosts this deployment) instead of round-robining across all active
    # credentials of the same provider — which otherwise 404s (DeploymentNotFound)
    # when multiple Azure resources host different deployments. NULL ⇒ round-robin.
    provider_credential_id: Mapped[str | None] = mapped_column(String(32), nullable=True, default=None)

    # Spec 070: the supplier's model behind this name; written only by
    # `suppliers.set_source`, together with the pin above. NULL → as described above.
    supplier_model_id: Mapped[str | None] = mapped_column(String(26), nullable=True, default=None)
    # When another supplier last changed what this model costs.
    price_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    # Spec 058: "everyday" | "advanced" | NULL (not classified ⇒ advanced). Interpreted
    # only by services.model_roles.
    role: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    is_install_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    __table_args__ = (
        Index("idx_model_catalog_status", "status"),
        Index("idx_model_catalog_provider", "provider"),
    )
