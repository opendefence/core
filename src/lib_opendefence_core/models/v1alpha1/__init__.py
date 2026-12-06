"""platform.opendefence.fi/v1alpha1 resources."""

from lib_opendefence_core.models.v1alpha1.common import (
    API_VERSION,
    READY_CONDITION,
    REFERENCES_RESOLVED_CONDITION,
    ObjectRef,
    PlatformStatus,
    ResolvedRef,
)
from lib_opendefence_core.models.v1alpha1.group import Group, GroupSpec, GroupStatus
from lib_opendefence_core.models.v1alpha1.integration import (
    HEALTHY_CONDITION,
    PORTS_READY_CONDITION,
    Integration,
    IntegrationRole,
    IntegrationSpec,
    IntegrationStatus,
)
from lib_opendefence_core.models.v1alpha1.invite import Invite, InviteSpec, InviteStatus
from lib_opendefence_core.models.v1alpha1.role import Role, RoleSpec, RoleStatus
from lib_opendefence_core.models.v1alpha1.sync import (
    INTEGRATIONS_SYNCED_CONDITION,
    SYNCED_CONDITION,
    GroupSync,
    GroupSyncSpec,
    RoleSync,
    RoleSyncSpec,
    SyncObservation,
    SyncState,
    SyncStatus,
    UserSync,
    UserSyncSpec,
    sync_state,
)
from lib_opendefence_core.models.v1alpha1.user import (
    ACCEPTED_CREDENTIALS_ANNOTATION,
    CERTIFICATE_READY_CONDITION,
    User,
    UserSpec,
    UserStatus,
)

__all__ = [
    "ACCEPTED_CREDENTIALS_ANNOTATION",
    "API_VERSION",
    "CERTIFICATE_READY_CONDITION",
    "HEALTHY_CONDITION",
    "INTEGRATIONS_SYNCED_CONDITION",
    "PORTS_READY_CONDITION",
    "READY_CONDITION",
    "REFERENCES_RESOLVED_CONDITION",
    "SYNCED_CONDITION",
    "Group",
    "GroupSpec",
    "GroupStatus",
    "GroupSync",
    "GroupSyncSpec",
    "Integration",
    "IntegrationRole",
    "IntegrationSpec",
    "IntegrationStatus",
    "Invite",
    "InviteSpec",
    "InviteStatus",
    "ObjectRef",
    "PlatformStatus",
    "ResolvedRef",
    "Role",
    "RoleSpec",
    "RoleStatus",
    "RoleSync",
    "RoleSyncSpec",
    "SyncObservation",
    "SyncState",
    "SyncStatus",
    "User",
    "UserSpec",
    "UserStatus",
    "UserSync",
    "UserSyncSpec",
    "sync_state",
]
