"""Read the Syncs that name a User, Group, or Role, and report them on it."""

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from cloudcoil.controller import Context, Controller, ResourceKey
from cloudcoil.resources import Resource

from lib_opendefence_core.models.v1alpha1 import (
    INTEGRATIONS_SYNCED_CONDITION,
    GroupSync,
    ObjectRef,
    RoleSync,
    SyncObservation,
    UserSync,
    sync_state,
)


def observe_syncs[S: UserSync | GroupSync | RoleSync](
    resource: Resource, syncs: Iterable[S], ref: Callable[[S], ObjectRef]
) -> list[SyncObservation]:
    """Return the state of each Sync that names the resource, sorted by namespace and name."""
    generation = (resource.metadata.generation if resource.metadata else None) or 0
    observed: list[SyncObservation] = []
    for sync in syncs:
        if ref(sync).name != resource.name or not sync.name or not sync.namespace:
            continue
        state, message = sync_state(sync, generation)
        observed.append(SyncObservation(name=sync.name, namespace=sync.namespace, state=state, message=message))
    return sorted(observed, key=lambda item: (item.namespace, item.name))


def report_integrations_synced(ctx: Context[Any], observed: Sequence[SyncObservation]) -> None:
    """Write status.syncs and IntegrationsSynced: Failed outranks Pending, and no Sync is not an error."""
    ctx.set_status(syncs=list(observed))
    not_synced = [f"{item.namespace}/{item.name}" for item in observed if item.state != "Synced"]
    if not_synced:
        reason = "Failed" if any(item.state == "Failed" for item in observed) else "Pending"
        ctx.condition(
            INTEGRATIONS_SYNCED_CONDITION, False, reason=reason, message=f"Not synced: {', '.join(not_synced)}"
        )
        return
    ctx.condition(INTEGRATIONS_SYNCED_CONDITION, True, reason="Synced" if observed else "NoSyncs")


def requeue_named(controller: Controller[Any], kind: type[Resource], ref: ObjectRef) -> list[ResourceKey]:
    """Requeue the resource that a Sync names. A Sync can name a resource that does not exist; skip it."""
    # Initial lists queue every primary; reverse lookups need synced caches.
    if not controller.ready or controller.cached(kind).get(ref.name) is None:
        return []
    return [ResourceKey(ref.name)]
