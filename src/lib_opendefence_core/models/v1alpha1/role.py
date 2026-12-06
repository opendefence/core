"""Role custom resource."""

from typing import Annotated

from cloudcoil.crd import ListType, PrinterColumn, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, CATEGORIES, PlatformStatus
from lib_opendefence_core.models.v1alpha1.sync import SyncObservation


class RoleSpec(BaseModel):
    """Desired identity of a platform role."""

    display_name: Annotated[str, PrinterColumn(name="Display name")] = Field(
        min_length=1,
        alias="displayName",
        description="Human-readable name of the role.",
    )


class RoleStatus(PlatformStatus):
    """Ready conditions and RoleSyncs for a role. Roles have no outgoing references."""

    syncs: Annotated[list[SyncObservation], ListType("map", keys=("namespace", "name"))] = Field(
        default_factory=list,
        description="The RoleSyncs that name this role, with their state.",
    )


@custom_resource(
    api_version=API_VERSION,
    plural="roles",
    scope="Cluster",
    short_names=("odrole",),
    categories=CATEGORIES,
)
class Role(Resource):
    """Cluster-scoped platform role."""

    spec: RoleSpec = Field(description="Desired configuration of the role.")
    status: RoleStatus | None = Field(
        default=None,
        description="Current observed state of the role.",
    )
