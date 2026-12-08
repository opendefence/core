"""Traefik routes for the HTTP paths and the HTTPS ports that an Integration lists."""

import re
from hashlib import sha256
from typing import Any

from cloudcoil.resources import Unstructured, get_dynamic_resource

from lib_opendefence_core.models.v1alpha1 import Integration
from lib_opendefence_core.models.v1alpha1.integration import IntegrationHttpsPort
from opendefence_core.naming import (
    DENY_MIDDLEWARE,
    HSTS_MIDDLEWARE,
    MTLS_TLS_OPTION,
    PASS_CLIENT_CERT_MIDDLEWARE,
    STRIP_IDENTITY_HEADERS_MIDDLEWARE,
    TRAEFIK_NAMESPACE,
)

IngressRoute = get_dynamic_resource("IngressRoute", "traefik.io/v1alpha1")
IngressRouteTCP = get_dynamic_resource("IngressRouteTCP", "traefik.io/v1alpha1")
Middleware = get_dynamic_resource("Middleware", "traefik.io/v1alpha1")
ServersTransport = get_dynamic_resource("ServersTransport", "traefik.io/v1alpha1")

# Hostname prefix, shared middlewares, and TLS of each route host
_HOSTS: dict[str, tuple[str, tuple[str, ...], dict[str, Any]]] = {
    "Public": ("", (STRIP_IDENTITY_HEADERS_MIDDLEWARE, HSTS_MIDDLEWARE), {}),
    "App": (
        "app.",
        (STRIP_IDENTITY_HEADERS_MIDDLEWARE, PASS_CLIENT_CERT_MIDDLEWARE, HSTS_MIDDLEWARE),
        {"options": {"name": MTLS_TLS_OPTION, "namespace": TRAEFIK_NAMESPACE}},
    ),
}


# Above the default priority of a rule, which is its length, so a blocked path wins over every route
_BLOCK_PRIORITY = 10_000

# Top-level path prefixes that an integration may ask for. The UI serves every other top-level path.
REQUESTABLE_PREFIXES = ("/.well-known/", "/_")


def requestable(path: str) -> bool:
    """Whether an integration may ask for this path outside its own prefix. Replace this to use a deny list."""
    return path.startswith(REQUESTABLE_PREFIXES)


def covers(prefix: str, path: str) -> bool:
    """Whether the path is the prefix or is below it, by whole segments."""
    prefix = prefix.rstrip("/")
    return path.rstrip("/") == prefix or path.startswith(f"{prefix}/")


def owned_path(path: str) -> str:
    """The plain path that a route path is at or below. A regex gives its leading plain segments."""
    if not path.startswith("^"):
        return path
    plain = re.match(r"[A-Za-z0-9._~/-]*", path[1:])
    literal = plain.group() if plain else ""
    if path[1 + len(literal) :] in ("", "$"):
        return literal
    return literal[: literal.rfind("/")] or "/"


def _match(host: str, path: str) -> str:
    """Rule for the path and all below it. /a does not match /ab. A regex must also lie below its owned path."""
    owned = owned_path(path)
    paths = f"PathPrefix(`{owned}`)" if owned.endswith("/") else f"(Path(`{owned}`) || PathPrefix(`{owned}/`))"
    regex = f" && PathRegexp(`{path}`)" if path.startswith("^") else ""
    return f"Host(`{host}`) && {paths}{regex}"


def tls_entrypoint(port: IntegrationHttpsPort) -> str:
    """Name of the Traefik entrypoint that base opens for the port's public port."""
    return f"tls-{port.public_port}"


def _https_port_resources(integration: Integration, port: IntegrationHttpsPort, domain: str) -> list[Unstructured]:
    """The IngressRoute that sends every request on the port to its Service, after its ServersTransport if any.

    A required client certificate takes the TLS options and middlewares of the App host, on the Public hostname.
    Passthrough gives one IngressRouteTCP instead, which sends the TLS stream for the SNI <domain> to the Service.
    """
    name = f"{integration.name}-{tls_entrypoint(port)}"
    if port.tls == "Passthrough":
        route = {"match": f"HostSNI(`{domain}`)", "services": [{"name": port.service, "port": port.port}]}
        return [
            IngressRouteTCP.model_validate(
                {
                    "metadata": {"name": name, "namespace": integration.name},
                    "spec": {"entryPoints": [tls_entrypoint(port)], "routes": [route], "tls": {"passthrough": True}},
                }
            )
        ]
    _, middlewares, tls = _HOSTS["App" if port.client_cert == "Required" else "Public"]
    service: dict[str, Any] = {"name": port.service, "port": port.port}
    resources: list[Unstructured] = []
    if port.backend_tls:
        resources.append(
            ServersTransport.model_validate(
                {
                    "metadata": {"name": name, "namespace": integration.name},
                    "spec": {
                        "serverName": f"{port.service}.{integration.name}.svc",
                        "rootCAs": [{"secret": port.backend_tls.ca_secret}],
                    },
                }
            )
        )
        service |= {"scheme": "https", "serversTransport": name}
    rule = {
        "kind": "Rule",
        "match": f"Host(`{domain}`)",
        "middlewares": [{"name": middleware, "namespace": TRAEFIK_NAMESPACE} for middleware in middlewares],
        "services": [service],
    }
    resources.append(
        IngressRoute.model_validate(
            {
                "metadata": {"name": name, "namespace": integration.name},
                "spec": {"entryPoints": [tls_entrypoint(port)], "routes": [rule], "tls": tls},
            }
        )
    )
    return resources


def _strip_name(integration: Integration, prefix: str) -> str:
    """Name of the Middleware that strips this prefix. It stays the same when routes move."""
    return f"{integration.name}-strip-{sha256(prefix.encode()).hexdigest()[:8]}"


def route_resources(integration: Integration, domain: str) -> list[Unstructured]:
    """The Traefik objects for the Integration's routes, in its namespace: strip Middlewares, then IngressRoutes.

    Each distinct stripPrefix gets one Middleware. Each host that has routes gets one IngressRoute.
    Each blocked path gets one more rule that denies the request.
    Each HTTPS port gets one IngressRoute, after a ServersTransport when the backend serves TLS.
    """
    http_routes = integration.spec.network.ingress.http_routes
    resources = [
        Middleware.model_validate(
            {
                "metadata": {"name": _strip_name(integration, prefix), "namespace": integration.name},
                "spec": {"stripPrefix": {"prefixes": [prefix]}},
            }
        )
        for prefix in sorted({route.strip_prefix for route in http_routes if route.strip_prefix})
    ]
    deny = {"name": DENY_MIDDLEWARE, "namespace": TRAEFIK_NAMESPACE}
    for host, (prefix, middlewares, tls) in _HOSTS.items():
        shared = [{"name": name, "namespace": TRAEFIK_NAMESPACE} for name in middlewares]
        rules: list[dict[str, Any]] = []
        for route in http_routes:
            if route.host != host:
                continue
            rule = {"kind": "Rule", "services": [{"name": route.service, "port": route.port}]}
            strip = [{"name": _strip_name(integration, route.strip_prefix)}] if route.strip_prefix else []
            rules.append({**rule, "match": _match(prefix + domain, route.path), "middlewares": shared + strip})
            rules += [
                {**rule, "match": _match(prefix + domain, path), "priority": _BLOCK_PRIORITY, "middlewares": [deny]}
                for path in route.blocked_paths
            ]
        if rules:
            resources.append(
                IngressRoute.model_validate(
                    {
                        "metadata": {"name": f"{integration.name}-{host.lower()}", "namespace": integration.name},
                        "spec": {"entryPoints": ["websecure"], "routes": rules, "tls": tls},
                    }
                )
            )
    for port in integration.spec.network.ingress.https_ports:
        resources += _https_port_resources(integration, port, domain)
    return resources
