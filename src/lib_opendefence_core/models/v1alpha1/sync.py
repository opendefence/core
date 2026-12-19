"""UserSync, GroupSync, RoleSync, and IntegrationSync custom resources: an Integration reports on one User, Group,
Role, or Integration.

The Integration writes and owns each Sync in its own namespace. Core only reads them.
"""

from typing import Literal

from cloudcoil.crd import PrinterColumn, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, CATEGORIES, ObjectRef, PlatformStatus

# The Integration writes it on its Sync
SYNCED_CONDITION = "Synced"
# Core writes it on the User, Group, or Role
INTEGRATIONS_SYNCED_CONDITION = "IntegrationsSynced"

type SyncState = Literal["Synced", "Pending", "Failed"]


class SyncStatus(PlatformStatus):
    """The Synced condition and the generation that the Integration handled."""

    synced_generation: int | None = Field(
        default=None,
        alias="syncedGeneration",
        description="The metadata.generation of the resource that the Integration handled.",
    )


class UserSyncSpec(BaseModel):
    """The User that the Integration handles."""

    user_ref: ObjectRef = Field(alias="userRef", description="Reference to the User that the Integration handles.")


class GroupSyncSpec(BaseModel):
    """The Group that the Integration handles."""

    group_ref: ObjectRef = Field(alias="groupRef", description="Reference to the Group that the Integration handles.")


class RoleSyncSpec(BaseModel):
    """The Role that the Integration handles."""

    role_ref: ObjectRef = Field(alias="roleRef", description="Reference to the Role that the Integration handles.")


class IntegrationSyncSpec(BaseModel):
    """The Integration that this Integration handles."""

    integration_ref: ObjectRef = Field(
        alias="integrationRef", description="Reference to the Integration that this Integration handles."
    )


def _columns(kind: str, ref: str) -> tuple[PrinterColumn, ...]:
    return (
        PrinterColumn(name=kind, json_path=f".spec.{ref}.name"),
        PrinterColumn(name="Synced", json_path=f'.status.conditions[?(@.type=="{SYNCED_CONDITION}")].status'),
        PrinterColumn(name="Age", json_path=".metadata.creationTimestamp", type="date"),
    )


@custom_resource(
    api_version=API_VERSION,
    plural="usersyncs",
    scope="Namespaced",
    short_names=("odus",),
    categories=CATEGORIES,
    columns=_columns("User", "userRef"),
)
class UserSync(Resource):
    """An Integration's report on one User that it chose to handle. It grants nothing.

    Accepted limit: a Group change changes the effective Roles of its Users, but not their generation.
    A UserSync does not show that change.
    """

    spec: UserSyncSpec = Field(description="The User that the Integration handles.")
    status: SyncStatus | None = Field(default=None, description="The state that the Integration reports.")


@custom_resource(
    api_version=API_VERSION,
    plural="groupsyncs",
    scope="Namespaced",
    short_names=("odgs",),
    categories=CATEGORIES,
    columns=_columns("Group", "groupRef"),
)
class GroupSync(Resource):
    """An Integration's report on one Group that it chose to handle. It grants nothing."""

    spec: GroupSyncSpec = Field(description="The Group that the Integration handles.")
    status: SyncStatus | None = Field(default=None, description="The state that the Integration reports.")


@custom_resource(
    api_version=API_VERSION,
    plural="rolesyncs",
    scope="Namespaced",
    short_names=("odrs",),
    categories=CATEGORIES,
    columns=_columns("Role", "roleRef"),
)
class RoleSync(Resource):
    """An Integration's report on one Role that it chose to handle. It grants nothing."""

    spec: RoleSyncSpec = Field(description="The Role that the Integration handles.")
    status: SyncStatus | None = Field(default=None, description="The state that the Integration reports.")


@custom_resource(
    api_version=API_VERSION,
    plural="integrationsyncs",
    scope="Namespaced",
    short_names=("odis",),
    categories=CATEGORIES,
    columns=_columns("Integration", "integrationRef"),
)
class IntegrationSync(Resource):
    """An Integration's report on one other Integration that it chose to handle. It grants nothing.

    The OpenID Provider writes one for each of its clients.
    """

    spec: IntegrationSyncSpec = Field(description="The Integration that this Integration handles.")
    status: SyncStatus | None = Field(default=None, description="The state that the Integration reports.")


class SyncObservation(BaseModel):
    """The state of one Sync, as core reads it."""

    name: str = Field(min_length=1, description="Kubernetes resource name of the Sync.")
    namespace: str = Field(min_length=1, description="Namespace of the Sync. It is the name of the Integration.")
    state: SyncState = Field(description="Synced, Pending, or Failed.")
    message: str = Field(description="Why the Sync is Pending or Failed; empty when there is no detail.")


def sync_state(sync: UserSync | GroupSync | RoleSync | IntegrationSync, generation: int) -> tuple[SyncState, str]:
    """Read the state of a Sync for the given generation of the resource that it names.

    A syncedGeneration other than the current one, older or newer, is Pending.
    """
    status = sync.status
    synced = next((item for item in status.conditions if item.type == SYNCED_CONDITION), None) if status else None
    if status is None or synced is None:
        return "Pending", ""
    if synced.status == "False":
        return "Failed", ": ".join(part for part in (synced.reason, synced.message) if part)
    if synced.status == "True" and status.synced_generation == generation:
        return "Synced", ""
    if synced.status == "True":
        return "Pending", f"Synced generation {status.synced_generation}"
    return "Pending", ""
