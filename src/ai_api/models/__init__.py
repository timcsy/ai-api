"""SQLAlchemy ORM models — importing this package registers all tables on Base.metadata."""
from __future__ import annotations

from ai_api.models.access_control import (
    AutoRegisterRule,
    EmailWhitelist,
    RuleType,
    SourceRestriction,
)
from ai_api.models.allocation import Allocation, AllocationOrigin, AllocationStatus
from ai_api.models.anomaly_config import AnomalyConfig
from ai_api.models.auth_audit import ActorType, AuditEventType, AuthAuditLog
from ai_api.models.budget import BudgetConfig, BudgetDay, BudgetTopup, SpendingAlert
from ai_api.models.call_record import CallOutcome, CallRecord
from ai_api.models.credential import Credential
from ai_api.models.credential_allocation import CredentialAllocation
from ai_api.models.device_authorization import DeviceAuthorization, DeviceAuthStatus
from ai_api.models.group import Group, GroupMember, JoinCode, JoinedBy, JoinRule
from ai_api.models.invitation import InvitationToken
from ai_api.models.member import Member, MemberProvider, MemberStatus
from ai_api.models.model_catalog import DefaultAccess, ModelCatalog
from ai_api.models.notification import (
    NotificationConfig,
    NotificationConfigStatus,
    NotificationDedupBucket,
    NotificationOutcome,
    NotificationRecord,
)
from ai_api.models.oauth_authorization import OAuthAuthorization, OAuthAuthStatus
from ai_api.models.oauth_config import OAuthConfig
from ai_api.models.oidc_state import OidcState
from ai_api.models.organization import DEFAULT_ORG_ID, Organization, OrgRule
from ai_api.models.password_attempt import AttemptOutcome, PasswordAttempt
from ai_api.models.pool_config import PoolConfig
from ai_api.models.price_list import PriceList
from ai_api.models.provider_credential import ProviderCredential, ProviderCredentialStatus
from ai_api.models.rebalance_log import RebalanceLog
from ai_api.models.self_service_lock import SelfServiceReclaimLock
from ai_api.models.session import Session, SessionStatus
from ai_api.models.stored_response import StoredResponse

__all__ = [
    "DEFAULT_ORG_ID",
    "ActorType",
    "Allocation",
    "AllocationOrigin",
    "AllocationStatus",
    "AnomalyConfig",
    "AttemptOutcome",
    "AuditEventType",
    "AuthAuditLog",
    "AutoRegisterRule",
    "BudgetConfig",
    "BudgetDay",
    "BudgetTopup",
    "CallOutcome",
    "CallRecord",
    "Credential",
    "CredentialAllocation",
    "DefaultAccess",
    "DeviceAuthStatus",
    "DeviceAuthorization",
    "EmailWhitelist",
    "Group",
    "GroupMember",
    "InvitationToken",
    "JoinCode",
    "JoinRule",
    "JoinedBy",
    "Member",
    "MemberProvider",
    "MemberStatus",
    "ModelCatalog",
    "NotificationConfig",
    "NotificationConfigStatus",
    "NotificationDedupBucket",
    "NotificationOutcome",
    "NotificationRecord",
    "OAuthAuthStatus",
    "OAuthAuthorization",
    "OAuthConfig",
    "OidcState",
    "OrgRule",
    "Organization",
    "PasswordAttempt",
    "PoolConfig",
    "PriceList",
    "ProviderCredential",
    "ProviderCredentialStatus",
    "RebalanceLog",
    "RuleType",
    "SelfServiceReclaimLock",
    "Session",
    "SessionStatus",
    "SourceRestriction",
    "SpendingAlert",
    "StoredResponse",
]
