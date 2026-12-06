"""Integration endpoints, with Kubernetes access replaced by fakes."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from lib_opendefence_core.models.v1alpha1 import HEALTHY_CONDITION, PORTS_READY_CONDITION, READY_CONDITION, Integration
from lib_opendefence_core.models.v1alpha1.integration import (
    IntegrationDescription,
    IntegrationInfo,
    IntegrationModuleFederation,
    IntegrationUi,
    IntegrationUrl,
)
from opendefence_core.api.app import app
from opendefence_core.api.dependencies import mtls_user
from opendefence_core.api.lib.uids import compact
from tests.factories import condition, make_integration, make_user, uid
from tests.fakes import FakeList

client = TestClient(app)


def integration_id(name: str) -> str:
    """REST id of the integration the factories build under this name."""
    return compact(uid(name))


def _described() -> Integration:
    """An integration carrying full `productInfo` in two languages."""
    integration = make_integration("example", roles=["example-admin"], resolved=True)
    integration.spec.product_info = IntegrationInfo(
        icon="/ui/example/logo.svg",
        ui=IntegrationUi(
            type="ModuleFederation",
            module_federation=IntegrationModuleFederation(remote_entry="/ui/example/remoteEntry.js"),
        ),
        descriptions=[
            IntegrationDescription(
                language="en",
                title="Example",
                description="An example integration",
                docs="https://docs.example.com/",
            ),
            IntegrationDescription(
                language="fi",
                title="Esimerkki",
                description="Esimerkkituote",
                docs="https://docs.example.com/fi/",
            ),
        ],
    )
    return integration


def _finnish_only() -> Integration:
    """An integration described only in Finnish."""
    integration = make_integration("example-two")
    integration.spec.product_info = IntegrationInfo(
        descriptions=[
            IntegrationDescription(language="fi", title="Esimerkki kaksi", description="Esimerkkituote kaksi")
        ],
    )
    return integration


@pytest.fixture
def integrations(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Integration]]:
    """One fully described integration, one Finnish only, and one with no `productInfo`."""
    store = [_described(), _finnish_only(), make_integration("example-three")]

    async def async_list(cls: type[Integration], **kwargs: object) -> FakeList[Integration]:
        _ = cls, kwargs
        return FakeList(store)

    monkeypatch.setattr(Integration, "async_list", classmethod(async_list))
    app.dependency_overrides[mtls_user] = lambda: make_user("user-1", callsign="alpha1")
    yield store
    app.dependency_overrides.clear()


def test_integrations_need_a_token() -> None:
    """The endpoints are authenticated."""
    assert client.get("/api/v3/integrations").status_code == 401


def test_read_integrations(integrations: list[Integration]) -> None:
    """Listing carries one card per installed integration."""
    _ = integrations
    response = client.get("/api/v3/integrations")
    assert response.status_code == 200
    assert [(item["id"], item["name"]) for item in response.json()] == [
        (integration_id("example"), "example"),
        (integration_id("example-two"), "example-two"),
        (integration_id("example-three"), "example-three"),
    ]


def test_read_integration(integrations: list[Integration]) -> None:
    """A card holds what the UI draws, and nothing about roles or network access."""
    _ = integrations
    body = client.get(f"/api/v3/integrations/{integration_id('example')}").json()
    assert body == {
        "id": integration_id("example"),
        "name": "example",
        "version": "1.0.0",
        "state": "ready",
        "title": "Example",
        "description": "An example integration",
        "language": "en",
        "icon": "/ui/example/logo.svg",
        "docs": "https://docs.example.com/",
        "component": {"type": "component", "ref": "/ui/example/remoteEntry.js"},
    }


@pytest.mark.parametrize(
    ("ui", "component"),
    [
        (
            IntegrationUi(type="Link", link=IntegrationUrl(url="https://example.com/")),
            {"type": "link", "ref": "https://example.com/"},
        ),
        (
            IntegrationUi(type="Markdown", markdown=IntegrationUrl(url="/docs.md")),
            {"type": "markdown", "ref": "/docs.md"},
        ),
        (IntegrationUi(type="Link", markdown=IntegrationUrl(url="/docs.md")), None),
    ],
)
def test_ui_type_picks_the_component(integrations: list[Integration], ui: IntegrationUi, component: object) -> None:
    """The card carries the member that the type names, and nothing when that member is unset."""
    integrations[0].spec.product_info = IntegrationInfo(ui=ui)
    body = client.get(f"/api/v3/integrations/{integration_id('example')}").json()
    assert body["component"] == component


def test_read_integration_in_another_language(integrations: list[Integration]) -> None:
    """The asked-for language wins when the integration offers it."""
    _ = integrations
    body = client.get(f"/api/v3/integrations/{integration_id('example')}", params={"language": "fi"}).json()
    assert (body["language"], body["description"]) == ("fi", "Esimerkkituote")
    assert body["docs"] == "https://docs.example.com/fi/"


def test_docs_fall_back(integrations: list[Integration]) -> None:
    """A language with no documentation link gets the English one."""
    info = integrations[0].spec.product_info
    assert info is not None
    info.descriptions[1].docs = None
    body = client.get(f"/api/v3/integrations/{integration_id('example')}", params={"language": "fi"}).json()
    assert (body["language"], body["docs"]) == ("fi", "https://docs.example.com/")


def test_language_falls_back(integrations: list[Integration]) -> None:
    """An integration that lacks the language answers in what it has."""
    _ = integrations
    body = client.get(f"/api/v3/integrations/{integration_id('example-two')}", params={"language": "sv"}).json()
    assert (body["language"], body["title"]) == ("fi", "Esimerkki kaksi")


def test_read_integration_without_product_info(integrations: list[Integration]) -> None:
    """An integration that declares no `productInfo` falls back to its display name."""
    _ = integrations
    body = client.get(f"/api/v3/integrations/{integration_id('example-three')}").json()
    assert (body["title"], body["description"], body["icon"], body["component"]) == ("example-three", "", None, None)


def test_version_comes_from_the_package(integrations: list[Integration]) -> None:
    """The declared version travels even when the integration describes no integration."""
    _ = integrations
    body = client.get(f"/api/v3/integrations/{integration_id('example-three')}").json()
    assert body["version"] == "1.0.0"


def test_state_reports_what_the_controller_did(integrations: list[Integration]) -> None:
    """An integration the controller has not reported on is pending, not ready."""
    _ = integrations
    cards = {card["name"]: card["state"] for card in client.get("/api/v3/integrations").json()}
    assert cards == {"example": "ready", "example-two": "pending", "example-three": "pending"}


@pytest.mark.parametrize("failed", [HEALTHY_CONDITION, PORTS_READY_CONDITION, READY_CONDITION])
def test_state_is_degraded_while_health_ports_or_reconcile_fail(integrations: list[Integration], failed: str) -> None:
    """An integration is degraded while it reports itself unhealthy, its ports are not open, or its last reconcile failed.

    A failed reconcile leaves the conditions of the last good one in place, with the current generation.
    """
    ready = next(item for item in integrations if item.name == "example")
    assert ready.status is not None
    ready.status.conditions.append(condition(failed, False, "Failed"))
    body = client.get(f"/api/v3/integrations/{integration_id('example')}").json()
    assert body["state"] == "degraded"


def test_state_is_degraded_when_the_first_reconcile_fails(integrations: list[Integration]) -> None:
    """A reconcile that never completed leaves no ReferencesResolved condition. Its failure is still degraded."""
    new = next(item for item in integrations if item.name == "example")
    assert new.status is not None
    new.status.conditions = [condition(READY_CONDITION, False, "ReconcileFailed")]
    body = client.get(f"/api/v3/integrations/{integration_id('example')}").json()
    assert body["state"] == "degraded"


def test_unknown_integration(integrations: list[Integration]) -> None:
    """An id no integration holds is 404, and a bare name is 422."""
    _ = integrations
    assert client.get(f"/api/v3/integrations/{integration_id('missing')}").status_code == 404
    assert client.get("/api/v3/integrations/example").status_code == 422
