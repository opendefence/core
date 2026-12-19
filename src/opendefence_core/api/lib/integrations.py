"""Reading installed integrations."""

from lib_opendefence_core.models.v1alpha1 import GroupSync, Integration, IntegrationSync, RoleSync, UserSync, sync_state


async def list_integrations() -> list[Integration]:
    """Every installed integration."""
    return [integration async for integration in await Integration.async_list()]


async def has_failed_sync(integration: Integration) -> bool:
    """Whether a Sync of the Integration is Failed."""
    for kind in (UserSync, GroupSync, RoleSync, IntegrationSync):
        async for sync in await kind.async_list(namespace=integration.name):
            if sync_state(sync, 0)[0] == "Failed":
                return True
    return False
