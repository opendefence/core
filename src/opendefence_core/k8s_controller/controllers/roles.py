"""Role controller: roles have no refs, so they resolve as soon as they exist."""

from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.apimachinery import OwnerReference
from cloudcoil.controller import Context, Controller
from cloudcoil.errors import ResourceNotFound

from lib_opendefence_core.models.v1alpha1 import Group, Integration, Invite, Role, User
from opendefence_core.k8s_controller.controllers._events import recorder
from opendefence_core.k8s_controller.controllers._refs import mark_resolved, named_by, reported

roles = Controller(Role, name="roles", events=recorder("roles"))


async def _defined_by_integration(request: AdmissionRequest[Role], role: Role, owner: OwnerReference) -> bool:
    """Whether the live owner Integration, not being deleted, still lists the Role in extraRoles."""
    try:
        integration = await (await request.client(Integration)).get(owner.name)
    except ResourceNotFound:
        return False
    meta = integration.metadata
    if meta is None or meta.deletion_timestamp is not None or meta.uid != owner.uid:
        return False
    return any(extra.name == role.name for extra in integration.spec.extra_roles)


@roles.validate(operations=("DELETE",))
async def validate_role_delete(request: AdmissionRequest[Role]) -> None:
    """Reject Role deletes while a User, Group, or Invite names this role in assignedRoles."""
    name = request.name
    if not name:
        return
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
    """Roles have no outgoing refs; mark them resolved."""
    mark_resolved(ctx)
