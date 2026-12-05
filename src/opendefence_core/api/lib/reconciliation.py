"""How far the controller has got with a resource's desired state."""

from collections.abc import Collection
from typing import Literal

from lib_opendefence_core.models.v1alpha1 import REFERENCES_RESOLVED_CONDITION, PlatformStatus

type ReconciliationState = Literal["ready", "pending", "degraded"]

# The controller waits on these rather than failing
WAITING_REASONS = frozenset({"MissingReference"})


def state_of(status: PlatformStatus | None, generation: int | None, also: Collection[str] = ()) -> ReconciliationState:
    """State of the current generation. A resource is degraded while a condition named in also is False."""
    if status is None:
        return "pending"
    if generation is not None and status.observed_generation != generation:
        return "pending"
    # First, because a reconcile that never completed sets no ReferencesResolved condition
    if any(item.type in also and item.status == "False" for item in status.conditions):
        return "degraded"
    resolved = next((item for item in status.conditions if item.type == REFERENCES_RESOLVED_CONDITION), None)
    if resolved is None:
        return "pending"
    if resolved.status != "True":
        return "pending" if resolved.reason in WAITING_REASONS else "degraded"
    return "ready"
