"""User custom resource."""

from datetime import datetime
from typing import Annotated

from cloudcoil.crd import ListType, PrinterColumn, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, CATEGORIES, ObjectRef, PlatformStatus, ResolvedRef
from lib_opendefence_core.models.v1alpha1.sync import SyncObservation

CERTIFICATE_READY_CONDITION = "CertificateReady"
ACCEPTED_CREDENTIALS_ANNOTATION = "platform.opendefence.fi/accepted-credentials"
CALLSIGN_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_]{2,29}$"


def normalize_callsign(callsign: str) -> str:
    """Key a callsign for uniqueness. Callsigns are stored as typed and compared folded."""
    return callsign.casefold()


class UserSpec(BaseModel):
    """Desired identity of a platform user."""

    callsign: Annotated[str, PrinterColumn(name="Callsign")] = Field(
        description=(
            "Mutable callsign displayed for the user, stored as typed and unique "
            "without regard to case. It starts with a letter or a digit. It continues "
            "with letters, digits or underscores. The resource name identifies the user."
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
        description="Code shown to the enrolling user; an admin checks it before approving the user.",
    )
    approved_at: Annotated[datetime | None, PrinterColumn(name="Approved")] = Field(
        default=None,
        alias="approvedAt",
        description="RFC 3339 timestamp of the original user approval; omit while enrollment is pending.",
    )
    certificate_approved_at: datetime | None = Field(
        default=None,
        alias="certificateApprovedAt",
        description="RFC 3339 timestamp that authorizes a renewal. Must be later than the consumed approval.",
    )
    certificate_signing_request: str | None = Field(
        default=None,
        alias="certificateSigningRequest",
        max_length=8192,
        description=(
            "Pending PEM PKCS#10 request from the user's client. "
            "The controller consumes it once per approval and clears it."
        ),
    )


class UserCertificate(BaseModel):
    """One user certificate that core issued to the user."""

    name: str = Field(
        min_length=1,
        description=(
            "Name of the Secret and the CertificateRequest of the certificate in opendefence-client-certs: "
            "the user name and an index that starts at 0."
        ),
    )
    serial: str = Field(min_length=1, description="Serial number of the certificate, in lowercase hexadecimal.")
    not_before: datetime = Field(alias="notBefore", description="RFC 3339 timestamp when the certificate starts.")
    not_after: datetime = Field(alias="notAfter", description="RFC 3339 timestamp when the certificate ends.")


class UserStatus(PlatformStatus):
    """Observed identity material, effective roles and groups, and UserSyncs."""

    public_key: str | None = Field(
        default=None,
        alias="publicKey",
        description="Public key signature of the user certificate, observed from the cluster.",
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
    certificates: Annotated[list[UserCertificate], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        description=(
            "All the certificates that core issued to the user, also the withdrawn ones. "
            "The controller builds the list from the certificate Secrets, so a restore keeps the list."
        ),
    )
    syncs: Annotated[list[SyncObservation], ListType("map", keys=("namespace", "name"))] = Field(
        default_factory=list,
        description="The UserSyncs that name this user, with their state.",
    )


@custom_resource(
    api_version=API_VERSION,
    plural="users",
    scope="Cluster",
    short_names=("oduser",),
    categories=CATEGORIES,
)
class User(Resource):
    """Cluster-scoped platform user. The resource name identifies the user (ADR 0002).

    The name is generated and never changes; the callsign is a mutable label, like
    displayName on Group and Role. The controller rejects a callsign another user holds.
    """

    spec: UserSpec = Field(description="Desired configuration of the user.")
    status: UserStatus | None = Field(
        default=None,
        description="Current observed state of the user.",
    )
