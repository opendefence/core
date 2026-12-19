"""Group custom resource."""

from typing import Annotated

from cloudcoil.crd import ListType, PrinterColumn, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, CATEGORIES, ObjectRef, PlatformStatus, ResolvedRef
from lib_opendefence_core.models.v1alpha1.sync import SyncObservation


class GroupSpec(BaseModel):
    """Desired identity and membership of a platform group."""

    display_name: Annotated[str, PrinterColumn(name="Display name")] = Field(
        min_length=1,
        alias="displayName",
        description="Human-readable name of the group.",
    )
    assigned_parent: ObjectRef | None = Field(
        default=None,
        alias="assignedParent",
        description="Reference to the group that contains this group; omit for a top-level group.",
    )
    assigned_managers: Annotated[list[ObjectRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="assignedManagers",
        description="References to users who manage the group.",
    )
    assigned_roles: Annotated[list[ObjectRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="assignedRoles",
        description="References to roles assigned to the group.",
    )


class GroupStatus(PlatformStatus):
    """Resolved parent and effective fields of a group."""

    effective_parent: ResolvedRef | None = Field(
        default=None,
        alias="effectiveParent",
        description="The assigned parent group, if configured.",
    )
    effective_groups: Annotated[list[ResolvedRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="effectiveGroups",
        description="Names and UIDs of the ancestors of the group: its parent, that group's parent, and so on.",
    )
    effective_managers: Annotated[list[ResolvedRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="effectiveManagers",
        description="Names and UIDs of the users who manage the group or any ancestor of it.",
    )
    effective_roles: Annotated[list[ResolvedRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="effectiveRoles",
        description="Names and UIDs of the roles assigned to the group or to any ancestor of it.",
    )
    syncs: Annotated[list[SyncObservation], ListType("map", keys=("namespace", "name"))] = Field(
        default_factory=list,
        description="The GroupSyncs that name this group, with their state.",
    )


@custom_resource(
    api_version=API_VERSION,
    plural="groups",
    scope="Cluster",
    short_names=("odgroup",),
    categories=CATEGORIES,
)
class Group(Resource):
    """Cluster-scoped platform group."""

    spec: GroupSpec = Field(description="Desired configuration of the group.")
    status: GroupStatus | None = Field(
        default=None,
        description="Current observed state of the group.",
    )
