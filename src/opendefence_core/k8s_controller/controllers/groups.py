"""Group controller: resolve parent, manager, and role name refs, and the effective fields, into status."""

from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.controller import Context, Controller, ResourceKey
from cloudcoil.errors import ResourceNotFound

from lib_opendefence_core.models.v1alpha1 import Group, GroupSync, Invite, ObjectRef, Role, User
from opendefence_core.k8s_controller.controllers._events import recorder
from opendefence_core.k8s_controller.controllers._refs import (
    effective_groups,
    effective_managers,
    effective_roles,
    groups_by_name,
    inspect_parent_chain,
    mark_resolved,
    named_by,
    referrers_of,
    reject_parent_chain_issue,
    reported,
    resolve_optional_ref,
    resolve_refs,
)
from opendefence_core.k8s_controller.controllers._syncs import observe_syncs, report_integrations_synced, requeue_named

groups = Controller(Group, name="groups", events=recorder("groups"))


def _parent_of(group: Group) -> str | None:
    """Return the parent group name, if declared."""
    ref = group.spec.assigned_parent
    return None if ref is None else ref.name


@groups.validate(operations=("CREATE", "UPDATE", "DELETE"))
async def validate_group(request: AdmissionRequest[Group]) -> None:
    """Reject Group writes that self-parent, cycle, name a missing ancestor, or delete a group in use."""
    if request.operation == "DELETE":
        await _deny_delete_while_named(request)
        return
    obj = request.resource
    if obj is None:
        return
    parent = _parent_of(obj)
    if parent is None:
        return
    client = await request.client(Group)

    async def get(name: str) -> Group | None:
        try:
            return await client.get(name)
        except ResourceNotFound:
            return None

    issue = await inspect_parent_chain(obj.name, parent, get, _parent_of)
    if issue is not None:
        raise AdmissionDenied(issue.message, reason=issue.reason)


async def _deny_delete_while_named(request: AdmissionRequest[Group]) -> None:
    """Reject DELETE while a child Group names this group as parent, or a User or Invite names it in assignedGroups."""
    name = request.name
    if not name:
        return
    holders = [
        *await named_by(request, Group, lambda obj: obj.spec.assigned_parent, name),
        *await named_by(request, User, lambda obj: obj.spec.assigned_groups, name),
        *await named_by(request, Invite, lambda obj: obj.spec.assigned_groups, name),
    ]
    if holders:
        raise AdmissionDenied(f"Group is still named by: {', '.join(sorted(holders))}", reason="StillReferenced")


@groups.reconcile()
@reported
async def reconcile_group(group: Group, ctx: Context[Group]) -> None:
    """Write the GroupSync states and resolved parent, manager, and role UIDs, waiting for missing targets."""
    syncs = ctx.cached(GroupSync).list(all_namespaces=True)
    report_integrations_synced(ctx, observe_syncs(group, syncs, lambda sync: sync.spec.group_ref))

    async def get(name: str) -> Group | None:
        return ctx.cached(Group).get(name)

    issue = await inspect_parent_chain(group.name, _parent_of(group), get, _parent_of)
    if issue is not None:
        reject_parent_chain_issue(ctx, issue)
    parent = resolve_optional_ref(ctx, Group, group.spec.assigned_parent)
    by_name = groups_by_name(ctx)
    ancestors = resolve_refs(ctx, Group, [ObjectRef(name=name) for name in effective_groups(group, by_name)])
    managers = resolve_refs(ctx, User, [ObjectRef(name=name) for name in effective_managers(group, by_name)])
    roles = resolve_refs(ctx, Role, [ObjectRef(name=name) for name in effective_roles(group, by_name)])
    mark_resolved(ctx)
    ctx.set_status(
        effective_parent=parent,
        effective_groups=ancestors,
        effective_managers=managers,
        effective_roles=roles,
    )


@groups.watch(Group)
def parent_group_changed(group: Group) -> list[ResourceKey]:
    """Requeue every group below this group, however deep."""
    # Initial lists already enqueue every primary; pooled watches can fire
    # before the primary cache is synced, so defer reverse lookups until ready.
    if not groups.ready:
        return []
    by_name = groups_by_name(groups)
    if group.name:
        by_name[group.name] = group
    return [
        ResourceKey(name)
        for name, other in by_name.items()
        if name != group.name and group.name in effective_groups(other, by_name)
    ]


@groups.watch(User)
def manager_changed(user: User) -> list[ResourceKey]:
    """Requeue groups that name this user as a manager."""
    if not groups.ready:
        return []
    return referrers_of(groups.cached(Group).list(), lambda obj: obj.spec.assigned_managers, user)


@groups.watch(Role)
def role_changed(role: Role) -> list[ResourceKey]:
    """Requeue groups that name this role."""
    if not groups.ready:
        return []
    return referrers_of(groups.cached(Group).list(), lambda obj: obj.spec.assigned_roles, role)


@groups.watch(GroupSync)
def group_sync_changed(sync: GroupSync) -> list[ResourceKey]:
    """Requeue the Group that this GroupSync names."""
    return requeue_named(groups, Group, sync.spec.group_ref)
