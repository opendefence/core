"""User custom resource."""

from datetime import datetime
from typing import Annotated

from cloudcoil.crd import ListType, PrinterColumn, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, ObjectRef, PlatformStatus, ResolvedRef

BINDINGS_SYNCED_CONDITION = "BindingsSynced"
CERTIFICATE_READY_CONDITION = "CertificateReady"
ACCEPTED_CREDENTIALS_ANNOTATION = "platform.opendefence.fi/accepted-credentials"
CALLSIGN_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_]{2,29}$"


def normalize_callsign(callsign: str) -> str:
    """Key a callsign for uniqueness. Callsigns are stored as typed and compared folded."""
    return callsign.casefold()


class BindingObservation(BaseModel):
    """A UserBinding observed for this user in an integration namespace."""

    name: str = Field(
        min_length=1,
        description="Kubernetes resource name of the UserBinding.",
    )
    namespace: str = Field(
        min_length=1,
        description="Namespace of the UserBinding, identifying the integration.",
    )
    uid: str = Field(
        min_length=1,
        description="Kubernetes UID of the UserBinding.",
    )
    synced: bool = Field(
        description="Whether the UserBinding Synced condition is True.",
    )


class DeviceCsrApproval(BaseModel):
    """Administrator approval of one device certificate signing request."""

    approved_at: datetime = Field(alias="approvedAt", description="Time of the administrator's decision.")
    approved_by_uid: str = Field(alias="approvedByUid", min_length=1, description="UID of the approving administrator.")
    csr_sha256: str = Field(
        alias="csrSha256", pattern=r"^[0-9a-f]{64}$", description="Lowercase SHA-256 digest of the approved DER CSR."
    )


class DeviceEnrollment(BaseModel):
    """One device enrolled for this User."""

    device_id: str = Field(alias="deviceId", min_length=1, description="Stable ID assigned to this enrollment by core.")
    inventory_assignment_ref: ResolvedRef | None = Field(
        default=None,
        alias="inventoryAssignmentRef",
        description="Name and UID of the managed initial enrollment receipt.",
    )
    enrollment_approval: DeviceCsrApproval | None = Field(
        default=None, alias="enrollmentApproval", description="Approval of the first issuance for this device."
    )
    revoked_at: datetime | None = Field(default=None, alias="revokedAt", description="Time of device revocation.")
    rollover_approval: DeviceCsrApproval | None = Field(
        default=None, alias="rolloverApproval", description="Admin approval for one replacement CSR in this enrollment."
    )
    certificate_signing_request: str | None = Field(
        default=None, alias="certificateSigningRequest", max_length=8192, description="Pending PEM CSR for this device."
    )


class DeviceCertificateStatus(BaseModel):
    """Core issuance counters for one enrollment."""

    device_id: str = Field(alias="deviceId", min_length=1, description="ID of the device enrollment.")
    consumed_approval_at: datetime | None = Field(
        default=None,
        alias="consumedApprovalAt",
        description="Time of the enrollment or rollover approval consumed by the last core counter reservation.",
    )
    current_counter: int | None = Field(
        default=None,
        alias="currentCounter",
        ge=0,
        description="Counter of the active core certificate. Zero is legacy.",
    )
    pending_counter: int | None = Field(
        default=None, alias="pendingCounter", ge=1, description="Reserved counter of the proposed replacement."
    )
    pending_expires_at: datetime | None = Field(
        default=None, alias="pendingExpiresAt", description="Deadline for confirmation of the pending certificate."
    )


class UserSpec(BaseModel):
    """Desired identity of a platform user."""

    enrollments: Annotated[list[DeviceEnrollment], ListType("map", keys=("deviceId",))] = Field(
        default_factory=list, description="Devices that belong to this person, keyed by stable enrollment ID."
    )
    callsign: Annotated[str, PrinterColumn(name="Callsign")] = Field(
        description=(
            "Mutable callsign displayed for the user, stored as typed and unique "
            "without regard to case. It starts with a letter or a digit. It continues "
            "with letters, digits or underscores. The Kubernetes UID identifies the user."
        ),
        pattern=CALLSIGN_PATTERN,
    )
    revoked_at: Annotated[datetime | None, PrinterColumn(name="Revoked")] = Field(
        default=None,
        alias="revokedAt",
        description="RFC 3339 timestamp when the user was revoked; omit if the user is active.",
    )
    assigned_roles: Annotated[list[ObjectRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="assignedRoles",
        description="References to roles assigned directly to the user.",
    )
    assigned_groups: Annotated[list[ObjectRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="assignedGroups",
        description="References to groups the user belongs to.",
    )
    approval_code: str | None = Field(
        default=None,
        alias="approvalCode",
        description="Code shown to the enrolling user; an administrator checks it before approving the user.",
    )
    approved_at: Annotated[datetime | None, PrinterColumn(name="Approved")] = Field(
        default=None,
        alias="approvedAt",
        description="RFC 3339 timestamp of the original user approval; omit while enrollment is pending.",
    )
    certificate_approved_at: datetime | None = Field(
        default=None,
        alias="certificateApprovedAt",
        description="RFC 3339 timestamp authorizing certificate replacement. Must be later than the consumed approval.",
    )
    certificate_signing_request: str | None = Field(
        default=None,
        alias="certificateSigningRequest",
        max_length=8192,
        description=(
            "Pending PEM PKCS#10 request from the user's client. "
            "The operator consumes it once per approval and clears it."
        ),
    )


class UserStatus(PlatformStatus):
    """Observed identity material, effective roles and groups, and integration UserBindings."""

    last_certificate_counter: int | None = Field(
        default=None,
        alias="lastCertificateCounter",
        ge=0,
        description="Largest core issuance counter reserved for this User.",
    )
    device_certificates: Annotated[list[DeviceCertificateStatus], ListType("map", keys=("deviceId",))] = Field(
        default_factory=list, alias="deviceCertificates", description="Core issuance state for each device."
    )
    public_key: str | None = Field(
        default=None,
        alias="publicKey",
        description="Public key signature of the user's mTLS certificate, observed from the cluster.",
    )
    effective_roles: Annotated[list[ResolvedRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="effectiveRoles",
        description="Names and UIDs of the roles the user holds, directly or through a group.",
    )
    effective_groups: Annotated[list[ResolvedRef], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="effectiveGroups",
        description="Names and UIDs of the groups the user is in, and of every ancestor of them.",
    )
    bindings: Annotated[list[BindingObservation], ListType("map", keys=("namespace", "name"))] = Field(
        default_factory=list,
        description="UserBindings created by integrations for this user, with their sync state.",
    )


@custom_resource(
    api_version=API_VERSION,
    plural="users",
    scope="Cluster",
    short_names=("oduser",),
)
class User(Resource):
    """Cluster-scoped platform user with an immutable Kubernetes UID.

    The name is generated and never changes; the callsign is a mutable label, like
    displayName on Group and Role. The operator rejects a callsign another user holds.
    """

    spec: UserSpec = Field(description="Desired configuration of the user.")
    status: UserStatus | None = Field(
        default=None,
        description="Current observed state of the user.",
    )
