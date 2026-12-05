"""A durable receipt for one EMM device assignment and its initial core enrollment."""

from datetime import datetime
from typing import Annotated

from cloudcoil.crd import CEL, ListType, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, ObjectRef, ResolvedRef
from lib_opendefence_core.models.v1alpha1.user import CALLSIGN_PATTERN


class InventoryAssignmentSpec(BaseModel):
    """Identity and authorized grants recorded by core at import."""

    source_id: str = Field(alias="sourceId", min_length=1, description="Inventory source from the importer identity.")
    assignment_id: str = Field(alias="assignmentId", min_length=1, description="External assignment ID in that source.")
    external_device_id: str = Field(alias="externalDeviceId", min_length=1, description="Device ID in that source.")
    callsign: str = Field(pattern=CALLSIGN_PATTERN, description="User callsign at the time of import.")
    platform: str = Field(min_length=1, description="Device platform reported by the inventory source.")
    user_ref: ResolvedRef = Field(alias="userRef", description="Name and immutable UID of the assigned User.")
    device_id: str = Field(alias="deviceId", min_length=1, description="Core enrollment ID for this assignment.")
    approved_by_uid: str = Field(
        alias="approvedByUid", min_length=1, description="Authenticated principal that pre-approved initial enrollment."
    )
    assigned_roles: Annotated[list[ObjectRef], ListType("map", keys=("name",))] = Field(
        default_factory=list, alias="assignedRoles", description="User roles authorized at import."
    )
    assigned_groups: Annotated[list[ObjectRef], ListType("map", keys=("name",))] = Field(
        default_factory=list, alias="assignedGroups", description="User groups authorized at import."
    )


class InventoryAssignmentStatus(BaseModel):
    """Public receipt for the one-time claim and any subsequent withdrawal."""

    claimed_at: datetime | None = Field(
        default=None, alias="claimedAt", description="Time the one-use grant was claimed."
    )
    csr_sha256: str | None = Field(
        default=None,
        alias="csrSha256",
        pattern=r"^[0-9a-f]{64}$",
        description="SHA-256 of the admitted initial DER CSR.",
    )
    withdrawn_at: datetime | None = Field(
        default=None, alias="withdrawnAt", description="Time core permanently closed this assignment."
    )


@custom_resource(api_version=API_VERSION, plural="inventoryassignments", scope="Cluster")
class InventoryAssignment(Resource):
    """One source-scoped device assignment. Retain the receipt after grant redemption."""

    spec: Annotated[InventoryAssignmentSpec, CEL("self == oldSelf", "An imported assignment is immutable.")] = Field(
        description="Immutable assignment and initial authorization recorded by core."
    )
    status: InventoryAssignmentStatus | None = Field(default=None, description="Claim and withdrawal recorded by core.")
