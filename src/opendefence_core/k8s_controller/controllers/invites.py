"""Invite controller: validate group and role name references."""

from cloudcoil.controller import Context, Controller, ResourceKey

from lib_opendefence_core.models.v1alpha1 import Group, Invite, Role
from opendefence_core.k8s_controller.controllers._events import recorder
from opendefence_core.k8s_controller.controllers._refs import mark_resolved, referrers_of, reported, resolve_refs

invites = Controller(Invite, name="invites", events=recorder("invites"))


@invites.reconcile()
@reported
async def reconcile_invite(invite: Invite, ctx: Context[Invite]) -> None:
    """Validate references, waiting for missing targets."""
    resolve_refs(ctx, Group, invite.spec.assigned_groups)
    resolve_refs(ctx, Role, invite.spec.assigned_roles)
    mark_resolved(ctx)


@invites.watch(Group)
def group_changed(group: Group) -> list[ResourceKey]:
    """Requeue invites that name this group."""
    # Initial lists queue every invite; reverse lookups need synced caches.
    if not invites.ready:
        return []
    return referrers_of(invites.cached(Invite).list(), lambda obj: obj.spec.assigned_groups, group)


@invites.watch(Role)
def role_changed(role: Role) -> list[ResourceKey]:
    """Requeue invites that name this role."""
    if not invites.ready:
        return []
    return referrers_of(invites.cached(Invite).list(), lambda obj: obj.spec.assigned_roles, role)
