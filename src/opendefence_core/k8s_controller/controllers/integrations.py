"""Integration controller: write Integration roles, routes and port Services, and delete the ones no longer listed."""

import re
from contextlib import suppress

from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.controller import Context, Controller, ResourceKey, Wait
from cloudcoil.errors import ResourceNotFound
from cloudcoil.models.kubernetes.core.v1 import Service
from cloudcoil.resources import Resource

from lib_opendefence_core.models.v1alpha1 import Integration, Role, RoleSpec
from lib_opendefence_core.models.v1alpha1.integration import IntegrationHttpRoute
from opendefence_core.config import get_core_config
from opendefence_core.k8s_controller.config import get_controller_config
from opendefence_core.k8s_controller.controllers._events import recorder
from opendefence_core.k8s_controller.controllers._ports import MAX_PORT_RANGE, port_services, public_numbers
from opendefence_core.k8s_controller.controllers._routes import (
    IngressRoute,
    Middleware,
    covers,
    owned_path,
    requestable,
    route_resources,
)

integrations = Controller(
    Integration, name="integrations", owns=(Role, IngressRoute, Middleware, Service), events=recorder("integrations")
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
    """Reject a route path that is reserved, or that overlaps a path of another Integration on the same domain.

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
                if route.domain == taken.domain and (covers(theirs, mine) or covers(mine, theirs)):
                    raise AdmissionDenied(
                        f"Path {route.path} on the {route.domain} domain is taken by integration {other.name}",
                        reason="PathTaken",
                    )


@integrations.validate(operations=("CREATE", "UPDATE"))
async def validate_integration_ports(request: AdmissionRequest[Integration]) -> None:
    """Reject a port range that is not valid, and a public port that is listed twice or that another Integration lists.

    One Integration can list the same number on TCP and on UDP. A number that another Integration lists is taken on
    both protocols.
    """
    obj = request.resource
    if obj is None:
        return
    ports = obj.spec.network.ingress.ports
    old = request.old_resource
    if old is not None and old.spec.network.ingress.ports == ports:
        return  # Other writes leave the ports alone
    wanted: set[tuple[str, int]] = set()
    for port in ports:
        numbers = public_numbers(port)
        if not 0 < len(numbers) <= MAX_PORT_RANGE or port.port + len(numbers) - 1 > 65535:
            raise AdmissionDenied(
                f"Port {port.name} needs a range of 1 to {MAX_PORT_RANGE} ports that ends at or below port 65535",
                reason="InvalidPortRange",
            )
        for number in numbers:
            if (port.protocol, number) in wanted:
                raise AdmissionDenied(f"{port.protocol} port {number} is listed twice", reason="PortTaken")
            wanted.add((port.protocol, number))
    if not wanted:
        return
    wanted_numbers = {number for _, number in wanted}
    client = await request.client(Integration)
    async for other in await client.list():
        if other.name == obj.name:
            continue
        for taken in other.spec.network.ingress.ports:
            for number in public_numbers(taken):
                if number in wanted_numbers:
                    raise AdmissionDenied(
                        f"Port {number} is taken by integration {other.name}",
                        reason="PortTaken",
                    )


@integrations.validate(operations=("CREATE", "UPDATE"))
async def validate_integration_entry(request: AdmissionRequest[Integration]) -> None:
    """Reject a remote entry that is not a path of plain segments below /integrations/<name>."""
    obj = request.resource
    if obj is None:
        return
    info = obj.spec.info
    old = request.old_resource
    if old is not None and old.spec.info == info:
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


@integrations.validate(operations=("CREATE", "UPDATE"))
async def validate_integration_oidc(request: AdmissionRequest[Integration]) -> None:
    """Reject a provider with client fields, a client without them, a redirect path the Integration does not own,
    and a second provider.

    A redirect path must be below a path of the Integration's own routes on the same domain, so that a client cannot
    get the codes of another Integration.
    """
    obj = request.resource
    if obj is None or obj.spec.oidc is None:
        return
    oidc = obj.spec.oidc
    routes = obj.spec.network.ingress.http_routes
    old = request.old_resource
    if old is not None and old.spec.oidc == oidc and old.spec.network.ingress.http_routes == routes:
        return  # Other writes leave the OIDC settings alone
    if oidc.provider:
        if oidc.redirect_uris or oidc.scopes or oidc.config_map_name:
            raise AdmissionDenied("The OpenID Provider has no client fields", reason="InvalidOidc")
        # shortcut: two providers created at the same moment both pass; clients then find no provider
        client = await request.client(Integration)
        async for other in await client.list():
            if other.name != obj.name and other.spec.oidc is not None and other.spec.oidc.provider:
                raise AdmissionDenied(f"Integration {other.name} is the OpenID Provider", reason="ProviderTaken")
        return
    if not oidc.redirect_uris or not oidc.config_map_name:
        raise AdmissionDenied("An OpenID client needs redirectUris and configMapName", reason="InvalidOidc")
    for uri in oidc.redirect_uris:
        if not any(route.domain == uri.domain and covers(owned_path(route.path), uri.path) for route in routes):
            raise AdmissionDenied(
                f"Redirect path {uri.path} is not below a route of the integration on the {uri.domain} domain",
                reason="RedirectOutsideIntegration",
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
    """Write the Services for the Integration's public ports, and wait while a backend is missing."""
    services, missing = port_services(integration, ctx.cached(Service), get_controller_config().port_service_type)
    # A dropped Service goes first, because it can hold a port that another Service now needs
    # shortcut: a Service that stays keeps a node port that the spec moves to another Service, and NodePort mode
    # then refuses the write; delete that Service first when integrations change their ports after the install
    await _delete_unwanted(ctx, Service, integration, {service.name for service in services})
    for service in services:
        await ctx.ensure(service)
    if missing:
        raise Wait("BackendNotFound", f"No backend Service port for: {', '.join(missing)}", after=60)


@integrations.reconcile()
async def reconcile_integration(integration: Integration, ctx: Context[Integration]) -> None:
    """Write the Integration's Integration roles, routes and ports, and delete the owned ones that the spec no longer lists."""
    await _delete_unwanted(ctx, Role, integration, {role.name for role in integration.spec.add_roles})
    for role in integration.spec.add_roles:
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
    # Routes go before the Middlewares that they name
    for kind in (IngressRoute, Middleware):
        await _delete_unwanted(ctx, kind, integration, {item.name for item in resources if isinstance(item, kind)})
    await _open_ports(integration, ctx)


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
