"""Role controller: roles have no refs, so they resolve as soon as they exist. Report their RoleSyncs."""

from contextlib import suppress

from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.apimachinery import ObjectMeta, OwnerReference
from cloudcoil.controller import Context, Controller, ResourceKey
from cloudcoil.errors import ResourceConflict, ResourceNotFound

from lib_opendefence_core.models.v1alpha1 import (
    API_VERSION,
    Group,
    Integration,
    Invite,
    Role,
    RoleSpec,
    RoleSync,
    User,
)
from opendefence_core.k8s_controller.controllers._events import recorder
from opendefence_core.k8s_controller.controllers._refs import mark_resolved, named_by, reported
from opendefence_core.k8s_controller.controllers._syncs import observe_syncs, report_integrations_synced, requeue_named
from opendefence_core.naming import CORE_ROLES

roles = Controller(Role, name="roles", events=recorder("roles"))


async def create_core_roles() -> None:
    """Create each core Role that is missing. An existing Role keeps its display name."""
    for name, display_name in CORE_ROLES.items():
        role = Role(
            api_version=API_VERSION,
            kind="Role",
            metadata=ObjectMeta(name=name),
            spec=RoleSpec(display_name=display_name),
        )
        with suppress(ResourceConflict):
            await role.async_create()


async def _defined_by_integration(request: AdmissionRequest[Role], role: Role, owner: OwnerReference) -> bool:
    """Whether the live owner Integration, not being deleted, still lists the Role in addRoles."""
    try:
        integration = await (await request.client(Integration)).get(owner.name)
    except ResourceNotFound:
        return False
    meta = integration.metadata
    if meta is None or meta.deletion_timestamp is not None or meta.uid != owner.uid:
        return False
    return any(listed.name == role.name for listed in integration.spec.add_roles)


@roles.validate(operations=("DELETE",))
async def validate_role_delete(request: AdmissionRequest[Role]) -> None:
    """Reject the delete of a core Role, and of a Role that a User, Group, or Invite names in assignedRoles."""
    name = request.name
    if not name:
        return
    if name in CORE_ROLES:
        raise AdmissionDenied("Core needs this role", reason="CoreRole")
    role = request.old_resource
    owners = role.metadata.owner_references if role is not None and role.metadata else None
    owner = next((ref for ref in owners or [] if ref.kind == "Integration" and ref.controller), None)
    if role is not None and owner is not None:
        if await _defined_by_integration(request, role, owner):
            raise AdmissionDenied("Integration still defines this role", reason="DefinedByIntegration")
        return  # Garbage collection and the Integration controller delete Roles that nothing defines
    holders = [
        *await named_by(request, User, lambda obj: obj.spec.assigned_roles, name),
        *await named_by(request, Group, lambda obj: obj.spec.assigned_roles, name),
        *await named_by(request, Invite, lambda obj: obj.spec.assigned_roles, name),
    ]
    if holders:
        raise AdmissionDenied(f"Role is still named by: {', '.join(sorted(holders))}", reason="StillReferenced")


@roles.reconcile()
@reported
async def reconcile_role(role: Role, ctx: Context[Role]) -> None:
    """Write the RoleSync states. Roles have no outgoing refs; mark them resolved."""
    syncs = ctx.cached(RoleSync).list(all_namespaces=True)
    report_integrations_synced(ctx, observe_syncs(role, syncs, lambda sync: sync.spec.role_ref))
    mark_resolved(ctx)


@roles.watch(RoleSync)
def role_sync_changed(sync: RoleSync) -> list[ResourceKey]:
    """Requeue the Role that this RoleSync names."""
    return requeue_named(roles, Role, sync.spec.role_ref)
