"""Every route under /api/v3 has exactly the guard it is meant to have."""

import json
import re
from collections.abc import Callable
from pathlib import Path

from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from opendefence_core.api.app import JWT_ROUTES, PUBLIC_ROUTES, app
from opendefence_core.api.dependencies import admin_user, group_manager, jwt_user, mtls_user

GUARDS = {jwt_user, mtls_user, admin_user, group_manager}
# The rest of /groups is open to the managers of each group
ADMIN_GROUP_ROUTES = {
    ("PATCH", "/api/v3/groups/{group_id}"),
    ("PUT", "/api/v3/groups/{group_id}/roles/{role_id}"),
    ("DELETE", "/api/v3/groups/{group_id}/roles/{role_id}"),
    ("PUT", "/api/v3/groups/{group_id}/managers/{user_id}"),
    ("DELETE", "/api/v3/groups/{group_id}/managers/{user_id}"),
}
MAIN_DOMAIN_ROUTE = Path(__file__).resolve().parents[2] / "manifests" / "ingress" / "api.yaml"


def _calls(dependant: Dependant) -> set[Callable[..., object]]:
    found: set[Callable[..., object]] = set()
    for dependency in dependant.dependencies:
        if dependency.call is not None:
            found.add(dependency.call)
        found |= _calls(dependency)
    return found


def _expected(method: str, path: str) -> set[Callable[..., object]]:
    if (method, path) in PUBLIC_ROUTES:
        return set()
    if (method, path) in JWT_ROUTES:
        return {jwt_user}
    if path == "/api/v3/users/me" or path.startswith("/api/v3/integrations"):
        return {mtls_user}
    if path.startswith("/api/v3/groups") and (method, path) not in ADMIN_GROUP_ROUTES:
        return {group_manager, mtls_user}
    return {admin_user, mtls_user}


def test_every_route_has_its_guard() -> None:
    """Public routes have no guard, JWT routes only the JWT, and the rest the certificate, a manager, or admin."""
    routes = [
        (r.path_format, r)
        for r in iter_route_contexts(app.routes)
        if r.path_format and r.path_format.startswith("/api/v3")
    ]
    assert routes
    for path, route in routes:
        guards = _calls(route.dependant) & GUARDS
        for method in route.methods or ():
            assert guards == _expected(method, path), f"{method} {path}"


def test_main_domain_serves_only_public_and_jwt_routes() -> None:
    """The <domain> IngressRoute lists exactly the public and JWT paths, plus the API docs."""
    served = set(re.findall(r"Path(?:Prefix|Regexp)?\(`([^`]+)`\)", MAIN_DOMAIN_ROUTE.read_text()))
    # A path parameter is served by a PathPrefix that ends where the parameter starts
    routes = {path.split("{", 1)[0] for _, path in PUBLIC_ROUTES | JWT_ROUTES}
    assert served == routes | {"/api/docs", "/api/openapi.json"}


def test_docs_on_the_main_domain_list_only_its_routes() -> None:
    """<domain> documents only the routes Traefik serves there and their schemas; other hosts document all."""
    client = TestClient(app)
    main = client.get("/api/openapi.json", headers={"host": "local-dev.opendefence.fi"}).json()
    documented = {(method.upper(), path) for path, operations in main["paths"].items() for method in operations}
    assert documented == PUBLIC_ROUTES | JWT_ROUTES
    everything = client.get("/api/openapi.json", headers={"host": "app.local-dev.opendefence.fi"}).json()
    assert "/api/v3/groups" in everything["paths"]
    # Every schema that is left is referred to, and every reference still resolves
    schemas = main["components"]["schemas"]
    assert {ref.rsplit("/", 1)[-1] for ref in re.findall(r'"\$ref": "([^"]+)"', json.dumps(main))} == set(schemas)
    assert len(schemas) < len(everything["components"]["schemas"])
    assert client.get("/api/docs").status_code == 200
