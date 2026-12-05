"""Deployment federation intent and per-integration application status."""

from typing import Annotated, Literal

from cloudcoil.crd import CEL, ListType, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, ResolvedRef

Name = Annotated[str, Field(min_length=1, description="Opaque, case-sensitive name.")]
Names = Annotated[list[Name], ListType("set")]

# Require a multi-label DNS name. A dotted numeric address must pass IP validation.
DNS_LABEL = "[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
HOST_RULE = (
    # RFC 1035 section 3.1 allows 253 ASCII characters plus the optional root dot.
    "isIP(self) || ((size(self) <= 253 || self.endsWith('.')) && self.matches('[A-Za-z]') && "
    rf"self.matches('^{DNS_LABEL}([.]{DNS_LABEL})+[.]?$'))"
)


class FederationExportPolicy(BaseModel):
    """The local sender's policy. Exclusions override selection."""

    all: bool | None = Field(default=None, description="Set true to select every exportable item.")
    include_groups: Names | None = Field(
        default=None, min_length=1, alias="includeGroups", description="Select items matching any listed group."
    )
    exclude_groups: Names = Field(
        default_factory=list, alias="excludeGroups", description="Veto items matching any listed group."
    )
    max_hops: int | None = Field(
        default=None,
        ge=1,
        alias="maxHops",
        description="Maximum boundary crossings, including this link. "
        "Forwarders must preserve any lower inherited allowance.",
    )


class FederationLinkSpec(BaseModel):
    """Coordinator-managed intent for the local end of a deployment link."""

    peer_address: Annotated[str, CEL(HOST_RULE, "Use a fully qualified hostname or IP address.")] = Field(
        alias="peerAddress", min_length=1, max_length=254, description="Peer base Core hostname or bare IP address."
    )
    initiator: Literal["Local", "Peer"] = Field(description="Endpoint that initiates the relationship.")
    flow: Literal["SendOnly", "ReceiveOnly", "Bidirectional"] = Field(description="Permitted flow from this endpoint.")
    exclude_products: Names = Field(
        default_factory=list, alias="excludeProducts", description="Exclude these products, including future installs."
    )
    export_policy: (
        Annotated[
            FederationExportPolicy,
            CEL(
                "has(self.all) != has(self.includeGroups) && (!has(self.all) || self.all)",
                "Select all: true or a nonempty includeGroups.",
            ),
        ]
        | None
    ) = Field(default=None, alias="exportPolicy", description="Local policy required for outgoing exchange.")


class FederationApplicationStatus(BaseModel):
    """Application state written by the integration in its own namespace."""

    observed_link_generation: int = Field(alias="observedLinkGeneration", ge=1, description="Link generation assessed.")
    state: Literal["Pending", "Applied", "Excluded", "Unsupported", "Failed"] = Field(
        description="Applied confirms local configuration. Excluded confirms local exchange is disabled."
    )
    message: str | None = Field(default=None, description="Integration's explanation of its reported state.")


@custom_resource(api_version=API_VERSION, plural="federationproductstatuses", scope="Namespaced")
class FederationProductStatus(Resource):
    """Integration-owned report. Use the link name and a FederationLink ownerReference with its UID."""

    status: FederationApplicationStatus | None = Field(
        default=None, description="Integration's local application state."
    )


class FederationReportRef(ResolvedRef):
    """Reference to a namespaced FederationProductStatus."""

    namespace: str = Field(min_length=1, description="Integration namespace containing the report.")


class FederationLinkStatus(BaseModel):
    """Report inventory maintained by core-operator."""

    reports: Annotated[list[FederationReportRef], ListType("map", keys=("namespace", "name"))] = Field(
        default_factory=list, description="Namespaced reports owned by this link, including pending reports."
    )


@custom_resource(api_version=API_VERSION, plural="federationlinks", scope="Cluster")
class FederationLink(Resource):
    """Local endpoint of a coordinator-managed federation link."""

    spec: Annotated[
        FederationLinkSpec,
        CEL("(self.flow != 'ReceiveOnly') == has(self.exportPolicy)", "Only sending endpoints require exportPolicy."),
    ] = Field(description="Desired deployment link at this endpoint.")
    status: FederationLinkStatus | None = Field(
        default=None, description="Report references maintained by core-operator."
    )
