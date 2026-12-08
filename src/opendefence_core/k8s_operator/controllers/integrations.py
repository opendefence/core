"""Integration controller: write extra roles, routes and port Services, and delete the ones no longer listed."""

import re
from collections.abc import Iterator
from contextlib import suppress

from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.controller import Context, Controller, ResourceKey, Wait
from cloudcoil.errors import ResourceNotFound
from cloudcoil.models.kubernetes.core.v1 import Service
from cloudcoil.resources import Resource

from lib_opendefence_core.models.v1alpha1 import (
    PORTS_READY_CONDITION,
    Integration,
    Role,
    RoleSpec,
)
from lib_opendefence_core.models.v1alpha1.integration import IntegrationHttpRoute
from opendefence_core.config import get_core_config
from opendefence_core.k8s_operator.config import get_operator_config
from opendefence_core.k8s_operator.controllers._events import recorder
from opendefence_core.k8s_operator.controllers._ports import MAX_PORT_RANGE, port_services, public_numbers
from opendefence_core.k8s_operator.controllers._refs import mark_resolved
from opendefence_core.k8s_operator.controllers._routes import (
    IngressRoute,
    IngressRouteTCP,
    Middleware,
    ServersTransport,
    covers,
    owned_path,
    requestable,
    route_resources,
    tls_entrypoint,
)
from opendefence_core.naming import TRAEFIK_NAMESPACE, TRAEFIK_SERVICE

integrations = Controller(
    Integration,
    name="integrations",
    owns=(Role, IngressRoute, IngressRouteTCP, Middleware, ServersTransport, Service),
    events=recorder("integrations"),
)


def _check_route(route: IntegrationHttpRoute) -> None:
    """Reject a path that is not a regular expression, and a blocked path that is not below its route."""
    if route.path.startswith("^"):
        try:
            re.compile(route.path)
        except re.error as error:
            raise AdmissionDenied(
                f"Path {route.path} is not a regular expression", reason="InvalidPathRegex"
            ) from error
    for blocked in route.blocked_paths:
        if not covers(owned_path(route.path), blocked):
            raise AdmissionDenied(f"Blocked path {blocked} is not below {route.path}", reason="PathReserved")


@integrations.validate(operations=("CREATE", "UPDATE"))
async def validate_integration_paths(request: AdmissionRequest[Integration]) -> None:
    """Reject a route path that is reserved, or that overlaps a path of another Integration on the same host.

    Paths below /integrations/<name> belong to the Integration. Other paths must be requestable.
    """
    obj = request.resource
    if obj is None:
        return
    routes = obj.spec.network.ingress.http_routes
    old = request.old_resource
    if old is not None and old.spec.network.ingress.http_routes == routes:
        return  # Other writes leave the routes alone
    requested = []
    for route in routes:
        _check_route(route)
        owned = owned_path(route.path)
        if covers(f"/integrations/{obj.name}", owned):
            continue
        if covers("/integrations", owned) or not requestable(owned):
            raise AdmissionDenied(f"Path {route.path} is reserved", reason="PathReserved")
        requested.append((route, owned))
    if not requested:
        return
    client = await request.client(Integration)
    async for other in await client.list():
        if other.name == obj.name:
            continue
        for taken in other.spec.network.ingress.http_routes:
            theirs = owned_path(taken.path)
            for route, mine in requested:
                if route.host == taken.host and (covers(theirs, mine) or covers(mine, theirs)):
                    raise AdmissionDenied(
                        f"Path {route.path} on the {route.host} host is taken by integration {other.name}",
                        reason="PathTaken",
                    )


@integrations.validate(operations=("CREATE", "UPDATE"))
async def validate_integration_ports(request: AdmissionRequest[Integration]) -> None:
    """Reject a port range that is not valid, and a public port that is listed twice or that another Integration lists.

    One Integration can list the same number on TCP and on UDP. A number that another Integration lists is taken on
    both protocols. An HTTPS port is a TCP port: Traefik listens on it on the node, as a port Service can.
    """
    obj = request.resource
    if obj is None:
        return
    ports = obj.spec.network.ingress.ports
    https_ports = obj.spec.network.ingress.https_ports
    old = request.old_resource
    if old is not None and (old.spec.network.ingress.ports, old.spec.network.ingress.https_ports) == (
        ports,
        https_ports,
    ):
        return  # Other writes leave the ports alone
    _check_port_shapes(obj)
    wanted: set[tuple[str, int]] = set()
    for protocol, number in _public_ports(obj):
        if (protocol, number) in wanted:
            raise AdmissionDenied(f"{protocol} port {number} is listed twice", reason="PortTaken")
        wanted.add((protocol, number))
    if not wanted:
        return
    wanted_numbers = {number for _, number in wanted}
    client = await request.client(Integration)
    async for other in await client.list():
        if other.name == obj.name:
            continue
        for _, number in _public_ports(other):
            if number in wanted_numbers:
                raise AdmissionDenied(
                    f"Port {number} is taken by integration {other.name}",
                    reason="PortTaken",
                )


def _check_port_shapes(integration: Integration) -> None:
    """Reject a port range that is not valid, and a passthrough HTTPS port that sets backendTLS or clientCert.

    Traefik does not open a passed-through TLS stream, so it can neither verify the backend nor demand a certificate.
    """
    ingress = integration.spec.network.ingress
    for port in ingress.ports:
        numbers = public_numbers(port)
        if not 0 < len(numbers) <= MAX_PORT_RANGE or port.port + len(numbers) - 1 > 65535:
            raise AdmissionDenied(
                f"Port {port.name} needs a range of 1 to {MAX_PORT_RANGE} ports that ends at or below port 65535",
                reason="InvalidPortRange",
            )
    for https_port in ingress.https_ports:
        if https_port.tls == "Passthrough" and (https_port.backend_tls or https_port.client_cert == "Required"):
            raise AdmissionDenied(
                f"HTTPS port {https_port.name} passes TLS through, so it cannot set backendTLS or clientCert",
                reason="PassthroughConflict",
            )


def _public_ports(integration: Integration) -> Iterator[tuple[str, int]]:
    """The protocol and number of each public port that the Integration lists. An HTTPS port is on TCP."""
    ingress = integration.spec.network.ingress
    for port in ingress.ports:
        for number in public_numbers(port):
            yield port.protocol, number
    for https_port in ingress.https_ports:
        yield "TCP", https_port.public_port


@integrations.validate(operations=("CREATE", "UPDATE"))
async def validate_integration_entry(request: AdmissionRequest[Integration]) -> None:
    """Reject a remote entry that is not a path of plain segments below /integrations/<name>."""
    obj = request.resource
    if obj is None:
        return
    info = obj.spec.product_info
    old = request.old_resource
    if old is not None and old.spec.product_info == info:
        return  # Other writes leave the entry alone
    remote = info.ui.module_federation if info and info.ui else None
    if remote is None:
        return
    # A segment cannot start with a dot, so the entry cannot climb out with ..
    below = rf"/integrations/{re.escape(obj.name or '')}(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+"
    if not re.fullmatch(below, remote.remote_entry):
        raise AdmissionDenied(
            f"Remote entry {remote.remote_entry} is not below /integrations/{obj.name}",
            reason="EntryOutsideIntegration",
        )


def _owned_by(resource: Resource, integration: Integration) -> bool:
    """Whether this Integration is the controlling owner of the resource."""
    metadata = resource.metadata
    owner = integration.metadata
    if metadata is None or owner is None or not owner.uid:
        return False
    return any(
        ref.controller and ref.uid == owner.uid and ref.kind == "Integration" for ref in metadata.owner_references or []
    )


@integrations.validate(operations=("UPDATE",))
async def validate_integration_spec_unchanged(request: AdmissionRequest[Integration]) -> None:
    """Reject a change to the spec, so that an integration cannot ask for more routes or ports after its install."""
    obj, old = request.resource, request.old_resource
    if obj is not None and old is not None and obj.spec != old.spec:
        raise AdmissionDenied(
            f"The spec of integration {obj.name} cannot change. Delete the Integration and create it again",
            reason="SpecImmutable",
        )


async def _delete_unwanted(
    ctx: Context[Integration], kind: type[Resource], integration: Integration, wanted: set[str | None]
) -> None:
    """Delete the resources of this kind that the Integration owns and no longer lists."""
    client = await ctx.client(kind)
    for existing in ctx.cached(kind).list(all_namespaces=True):
        if (
            not existing.name
            or existing.name in wanted
            or not _owned_by(existing, integration)
            or not existing.metadata
            or not existing.metadata.uid
        ):
            continue
        with suppress(ResourceNotFound):
            await client.delete(existing.name, existing.namespace, uid=existing.metadata.uid)


async def _open_ports(integration: Integration, ctx: Context[Integration]) -> None:
    """Write the Services for the Integration's public ports, and report the result in status.

    An HTTPS port is open once Traefik's Service has the port of its entrypoint, which base adds.
    """
    services, missing = port_services(integration, ctx.cached(Service), get_operator_config().port_service_type)
    # A dropped Service goes first, because it can hold a port that another Service now needs
    await _delete_unwanted(ctx, Service, integration, {service.name for service in services})
    for service in services:
        await ctx.ensure(service)
    if missing:
        message = f"No backend Service port for: {', '.join(missing)}"
        ctx.condition(PORTS_READY_CONDITION, False, reason="BackendNotFound", message=message)
        raise Wait("BackendNotFound", message, after=60)
    traefik = ctx.cached(Service).get(TRAEFIK_SERVICE, TRAEFIK_NAMESPACE)
    entrypoints = {port.name for port in traefik.spec.ports or []} if traefik and traefik.spec else set()
    closed = [
        port.name for port in integration.spec.network.ingress.https_ports if tls_entrypoint(port) not in entrypoints
    ]
    if closed:
        message = f"No TLS port of Traefik for: {', '.join(closed)}"
        ctx.condition(PORTS_READY_CONDITION, False, reason="EntrypointNotFound", message=message)
        raise Wait("EntrypointNotFound", message, after=60)
    ctx.condition(PORTS_READY_CONDITION, True, reason="Opened")


@integrations.reconcile()
async def reconcile_integration(integration: Integration, ctx: Context[Integration]) -> None:
    """Write the Integration's extra Roles, routes and ports, and delete the owned ones that the spec no longer lists."""
    await _delete_unwanted(ctx, Role, integration, {role.name for role in integration.spec.extra_roles})
    for role in integration.spec.extra_roles:
        await ctx.ensure(
            Role(
                kind="Role",
                metadata=ObjectMeta(name=role.name),
                spec=RoleSpec(display_name=role.display_name),
            )
        )
    resources = route_resources(integration, get_core_config().domain)
    for resource in resources:
        await ctx.ensure(resource)
    # Routes go before the Middlewares and ServersTransports that they name
    for kind in (IngressRoute, IngressRouteTCP, Middleware, ServersTransport):
        await _delete_unwanted(ctx, kind, integration, {item.name for item in resources if isinstance(item, kind)})
    await _open_ports(integration, ctx)
    mark_resolved(ctx)


@integrations.watch(Service)
def backend_changed(service: Service) -> list[ResourceKey]:
    """Requeue the Integration of the Service's namespace when one of its ports names the Service."""
    # Initial lists queue every Integration; reverse lookups need synced caches.
    if not integrations.ready or not service.namespace:
        return []
    integration = integrations.cached(Integration).get(service.namespace)
    if integration and any(port.service == service.name for port in integration.spec.network.ingress.ports):
        return [ResourceKey(service.namespace)]
    return []
