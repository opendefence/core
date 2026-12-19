"""Integration custom resource."""

from typing import Annotated, Literal

from cloudcoil.crd import ListType, PrinterColumn, custom_resource
from cloudcoil.pydantic import BaseModel
from cloudcoil.resources import Resource
from pydantic import Field

from lib_opendefence_core.models.v1alpha1.common import API_VERSION, CATEGORIES, PlatformStatus

# An Integration role's name becomes Role metadata.name
ROLE_NAME_PATTERN = r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$"
# Route paths go into Traefik rules, so only unreserved URL path characters are allowed
ROUTE_PATH_PATTERN = r"^/[A-Za-z0-9._~/-]*$"
# A route matches a plain path, or a regular expression that starts with ^/ and holds no backtick
ROUTE_MATCH_PATTERN = r"^(/[A-Za-z0-9._~/-]*|\^/[^`\s]*)$"
# Condition an integration sets on its own Integration to report that it works
HEALTHY_CONDITION = "Healthy"


class IntegrationRole(BaseModel):
    """A platform role created for an integration."""

    name: str = Field(
        min_length=1,
        max_length=63,
        pattern=ROLE_NAME_PATTERN,
        description="Kubernetes resource name of the Role this integration adds.",
    )
    display_name: str = Field(
        min_length=1,
        alias="displayName",
        description="Human-readable name of the role.",
    )


class IntegrationModuleFederation(BaseModel):
    """A module federation remote that the platform UI loads."""

    remote_entry: str = Field(
        min_length=1,
        alias="remoteEntry",
        description="URL of the remote entry, such as /integrations/<name>/ui/remoteEntry.js.",
    )


class IntegrationUrl(BaseModel):
    """A URL that the platform UI opens or fetches."""

    url: str = Field(
        min_length=1,
        description="URL of the link or the markdown document.",
    )


class IntegrationUi(BaseModel):
    """How the Integration is opened in the platform UI. Set the member that type names."""

    type: Literal["ModuleFederation", "Link", "Markdown"] = Field(
        description="Which member describes the UI: moduleFederation, link, or markdown.",
    )
    module_federation: IntegrationModuleFederation | None = Field(
        default=None,
        alias="moduleFederation",
        description="The remote to load when type is ModuleFederation.",
    )
    link: IntegrationUrl | None = Field(
        default=None,
        description="The link to open when type is Link.",
    )
    markdown: IntegrationUrl | None = Field(
        default=None,
        description="The markdown document to show when type is Markdown.",
    )


class IntegrationDescription(BaseModel):
    """Localized title, description and documentation link of the Integration."""

    language: str = Field(
        min_length=1,
        description="Language of this title and description, such as en or fi.",
    )
    title: str = Field(
        min_length=1,
        description="Human-readable Integration title in this language.",
    )
    description: str = Field(
        min_length=1,
        description="Short description of the Integration in this language.",
    )
    docs: str | None = Field(
        default=None,
        description="URL of the Integration documentation in this language.",
    )


class IntegrationInfo(BaseModel):
    """Presentation of the Integration in the platform UI."""

    icon: str | None = Field(
        default=None,
        description="URL of the Integration icon.",
    )
    ui: IntegrationUi | None = Field(
        default=None,
        description="How the Integration is opened in the platform UI.",
    )
    descriptions: Annotated[list[IntegrationDescription], ListType("map", keys=("language",))] = Field(
        default_factory=list,
        description="Localized titles, descriptions and documentation links, one entry per language.",
    )


class IntegrationHttpRoute(BaseModel):
    """One HTTP path from outside the cluster to a Service in the integration namespace."""

    domain: Literal["App", "Public"] = Field(
        description="App is app.<domain> and needs a client certificate. Public is <domain> and needs none.",
    )
    path: str = Field(
        max_length=256,
        pattern=ROUTE_MATCH_PATTERN,
        description=(
            "Path prefix to serve, or a regular expression that starts with ^ in Traefik PathRegexp syntax. "
            "/integrations/<name> is reserved for the integration."
        ),
    )
    strip_prefix: str | None = Field(
        default=None,
        alias="stripPrefix",
        pattern=ROUTE_PATH_PATTERN,
        description="Prefix removed from the path before the request reaches the Service. Unset keeps the path.",
    )
    blocked_paths: list[
        Annotated[str, Field(pattern=ROUTE_PATH_PATTERN, description="Path that the platform refuses to serve.")]
    ] = Field(
        default_factory=list,
        alias="blockedPaths",
        description="Paths below this route that the platform refuses to serve.",
    )
    service: str = Field(
        min_length=1,
        max_length=63,
        description="Name of the Service in the integration namespace.",
    )
    port: int = Field(
        ge=1,
        le=65535,
        description="Port of the Service.",
    )


class IntegrationPort(BaseModel):
    """One TCP or UDP port from outside the cluster to a Service in the integration namespace."""

    name: str = Field(
        min_length=1,
        max_length=63,
        description="Name of this port, unique in the integration.",
    )
    protocol: Literal["TCP", "UDP"] = Field(
        description="Transport protocol of the port.",
    )
    public_port: int = Field(
        alias="publicPort",
        ge=1024,
        le=65535,
        description="Port that clients connect to. No other integration can list it on the same protocol.",
    )
    public_port_end: int | None = Field(
        default=None,
        alias="publicPortEnd",
        ge=1024,
        le=65535,
        description=(
            "Last port of a range that starts at publicPort. "
            "Each port of the range goes to the Service port that is the same distance above port."
        ),
    )
    service: str = Field(
        min_length=1,
        max_length=54,
        description="Name of the Service in the integration namespace.",
    )
    port: int = Field(
        ge=1,
        le=65535,
        description="Port of the Service. With publicPortEnd, the Service port that the first port of the range goes to.",
    )


class IntegrationIngress(BaseModel):
    """Traffic from outside the cluster."""

    http_routes: Annotated[list[IntegrationHttpRoute], ListType("map", keys=("domain", "path"))] = Field(
        default_factory=list,
        alias="httpRoutes",
        description="HTTP paths to serve.",
    )
    ports: Annotated[list[IntegrationPort], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        description="TCP and UDP ports to open.",
    )


class IntegrationNetwork(BaseModel):
    """Network access the integration needs from the platform."""

    ingress: IntegrationIngress = Field(
        default_factory=IntegrationIngress,
        description="Traffic from outside the cluster.",
    )


class IntegrationRedirectUri(BaseModel):
    """One redirect URI of an OpenID Connect client, on a domain of the platform."""

    domain: Literal["App", "Public"] = Field(
        description="App is app.<domain>. Public is <domain>.",
    )
    path: str = Field(
        max_length=256,
        pattern=ROUTE_PATH_PATTERN,
        description="Path below one of the httpRoutes of the Integration on the same domain.",
    )


class IntegrationOidc(BaseModel):
    """OpenID Connect: the Integration is the OpenID Provider, or a client of it."""

    provider: bool = Field(
        default=False,
        description="The Integration is the OpenID Provider. Then the other fields must be empty.",
    )
    redirect_uris: Annotated[list[IntegrationRedirectUri], ListType("map", keys=("domain", "path"))] = Field(
        default_factory=list,
        alias="redirectUris",
        description="Redirect URIs of the client. A client needs at least one.",
    )
    scopes: Annotated[
        list[Annotated[Literal["groups", "roles"], Field(description="Scope beyond openid and profile.")]],
        ListType("set"),
    ] = Field(
        default_factory=list,
        description="Scopes that the client can get in addition to openid and profile.",
    )
    # A DNS-1123 label, the same rule as for a Role name
    config_map_name: str | None = Field(
        default=None,
        alias="configMapName",
        max_length=63,
        pattern=ROLE_NAME_PATTERN,
        description="ConfigMap in the integration namespace that the provider writes issuer and clientId into. "
        "A client needs it.",
    )


class IntegrationSpec(BaseModel):
    """Desired identity, `info`, roles, and network access of an integration."""

    display_name: Annotated[str, PrinterColumn(name="Display name")] = Field(
        min_length=1,
        alias="displayName",
        description="Human-readable name of the integration.",
    )
    version: Annotated[str, PrinterColumn(name="Version")] = Field(
        min_length=1,
        description="Version of the integration.",
    )
    info: IntegrationInfo | None = Field(
        default=None,
        description="How the integration is presented in the platform UI.",
    )
    additional_metadata: str | None = Field(
        default=None,
        alias="additionalMetadata",
        description="Extra information about the integration, stored as text.",
    )
    add_roles: Annotated[list[IntegrationRole], ListType("map", keys=("name",))] = Field(
        default_factory=list,
        alias="addRoles",
        description="Integration roles that this Integration adds. The controller creates each as a cluster Role.",
    )
    network: IntegrationNetwork = Field(
        default_factory=IntegrationNetwork,
        description="Network access the integration needs.",
    )
    oidc: IntegrationOidc | None = Field(
        default=None,
        description="OpenID Connect: the Integration is the OpenID Provider, or a client of it.",
    )


class IntegrationStatus(PlatformStatus):
    """Ready conditions of an integration. Integrations have no outgoing references."""


@custom_resource(
    api_version=API_VERSION,
    plural="integrations",
    scope="Cluster",
    short_names=("odintegration",),
    categories=CATEGORIES,
)
class Integration(Resource):
    """Cluster-scoped record of an installed integration."""

    spec: IntegrationSpec = Field(description="Desired configuration of the integration.")
    status: IntegrationStatus | None = Field(
        default=None,
        description="Current observed state of the integration.",
    )
