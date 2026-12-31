"""AuthAuditLog ORM model — structured audit trail for auth-related events."""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Enum, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ai_api.db import Base


class AuditEventType(enum.StrEnum):
    login_success = "login_success"
    login_failure = "login_failure"
    logout = "logout"
    member_created = "member_created"
    member_disabled = "member_disabled"
    member_enabled = "member_enabled"
    member_deleted = "member_deleted"
    whitelist_added = "whitelist_added"
    whitelist_removed = "whitelist_removed"
    rule_added = "rule_added"
    rule_removed = "rule_removed"
    restriction_added = "restriction_added"
    restriction_removed = "restriction_removed"
    password_changed = "password_changed"
    invitation_issued = "invitation_issued"
    invitation_used = "invitation_used"
    allocation_quarantined = "allocation_quarantined"
    allocation_unquarantined = "allocation_unquarantined"
    anomaly_detector_run = "anomaly_detector_run"
    # Phase 3c
    quota_pool_rebalanced = "quota_pool_rebalanced"
    rebalance_failed = "rebalance_failed"
    pool_exhausted_by_reserved = "pool_exhausted_by_reserved"
    pool_idle = "pool_idle"
    # Phase 3b.2
    member_promoted = "member_promoted"
    member_demoted = "member_demoted"
    # Phase 011 hotfix — self-service token rotation
    allocation_token_rotated = "allocation_token_rotated"
    # Phase 5 — multi-provider + tag access
    provider_credential_created = "provider_credential_created"
    provider_credential_rotated = "provider_credential_rotated"
    provider_credential_disabled = "provider_credential_disabled"
    provider_credential_used_first_time = "provider_credential_used_first_time"
    member_tag_added = "member_tag_added"
    member_tag_removed = "member_tag_removed"
    member_tag_bulk_added = "member_tag_bulk_added"
    # Spec 063: groups and the rules that fill them
    group_created = "group_created"
    group_updated = "group_updated"
    group_deleted = "group_deleted"
    group_members_added = "group_members_added"
    group_members_removed = "group_members_removed"
    join_rule_changed = "join_rule_changed"
    join_code_created = "join_code_created"
    join_code_disabled = "join_code_disabled"
    member_made_permanent = "member_made_permanent"
    member_password_reset = "member_password_reset"
    model_access_policy_updated = "model_access_policy_updated"
    # Phase 6: self-service allocation
    self_service_claimed = "self_service_claimed"
    self_service_reclaim_locked = "self_service_reclaim_locked"
    self_service_unlocked = "self_service_unlocked"
    # Phase 7: price list admin
    price_version_added = "price_version_added"
    # Phase 019: allocation pause/resume (reversible, token-preserving)
    allocation_paused = "allocation_paused"
    allocation_resumed = "allocation_resumed"
    # Phase 33 (046): cost-based monthly quota cap change
    allocation_cost_quota_updated = "allocation_cost_quota_updated"
    # Phase 39 (053): admin edited the quota-pool config (T / floor)
    pool_config_updated = "pool_config_updated"
    # Spec 054: admin edited the anomaly-detector config (switch / pause / thresholds)
    anomaly_config_updated = "anomaly_config_updated"
    # Spec 059: annual budget settings; school-wide state changed (emails admins)
    budget_config_updated = "budget_config_updated"
    budget_state_changed = "budget_state_changed"
    budget_topup = "budget_topup"
    # Phase 13: admin email notifications — event types that trigger admin emails
    responses_upstream_error_burst = "responses_upstream_error_burst"
    provider_credential_auth_failed = "provider_credential_auth_failed"
    # Phase 18: per-device credentials
    credential_added = "credential_added"
    credential_revoked = "credential_revoked"
    # Phase 19: Codex device-flow
    device_authorization_approved = "device_authorization_approved"
    device_authorization_denied = "device_authorization_denied"
    # Phase 20: scoped application credentials
    credential_scope_added = "credential_scope_added"
    credential_scope_removed = "credential_scope_removed"
    # Phase 21: rename
    credential_renamed = "credential_renamed"
    credential_disabled_idle = "credential_disabled_idle"
    credential_idle_reminded = "credential_idle_reminded"
    members_slowed = "members_slowed"
    credential_restored = "credential_restored"
    # Phase 25: responses support (axis ③) — tested / manual override
    responses_tested = "responses_tested"
    responses_support_overridden = "responses_support_overridden"
    # Phase 26: admin "test model" (by kind)
    model_tested = "model_tested"
    # Spec 064
    org_created = "org_created"
    org_updated = "org_updated"
    org_admin_added = "org_admin_added"
    org_admin_removed = "org_admin_removed"
    org_budget_alert = "org_budget_alert"
    org_rule_changed = "org_rule_changed"
    member_moved = "member_moved"
    # Spec 070
    supplier_changed = "supplier_changed"
    supplier_alert = "supplier_alert"
    model_source_changed = "model_source_changed"


class ActorType(enum.StrEnum):
    admin = "admin"
    member = "member"
    system = "system"
    anonymous = "anonymous"


class AuthAuditLog(Base):
    __tablename__ = "auth_audit_log"

    id: Mapped[str] = mapped_column(String(26), primary_key=True)
    event_type: Mapped[AuditEventType] = mapped_column(
        Enum(AuditEventType, native_enum=False, length=64), nullable=False
    )
    # NULL → older than spec 064, or about the platform: only platform admins see it.
    org_id: Mapped[str | None] = mapped_column(String(26), nullable=True)
    actor_type: Mapped[ActorType] = mapped_column(
        Enum(ActorType, native_enum=False, length=16), nullable=False
    )
    actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    redacted_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("idx_audit_actor_time", "actor_type", "actor_id", "created_at"),
        Index("idx_audit_target_time", "target_type", "target_id", "created_at"),
        Index("idx_audit_org_time", "org_id", "created_at"),
        Index("idx_audit_event_time", "event_type", "created_at"),
    )
