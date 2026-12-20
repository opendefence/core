"""User controller: publish effective roles and groups, and issue the user certificate."""

from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.controller import Context, Controller, ResourceKey
from cloudcoil.models.cert_manager.v1 import CertificateRequest

from lib_opendefence_core.models.v1alpha1 import Group, ObjectRef, Role, User, UserSync
from lib_opendefence_core.models.v1alpha1.user import normalize_callsign
from opendefence_core.certificates import MAX_COMMON_NAME, certificate_identity
from opendefence_core.k8s_controller.controllers._certificates import reconcile_certificate
from opendefence_core.k8s_controller.controllers._events import recorder
from opendefence_core.k8s_controller.controllers._refs import (
    effective_groups,
    effective_roles,
    groups_by_name,
    mark_resolved,
    named_by,
    reported,
    resolve_refs,
)
from opendefence_core.k8s_controller.controllers._syncs import observe_syncs, report_integrations_synced, requeue_named
from opendefence_core.naming import USER_LABEL

users = Controller(User, name="users", events=recorder("users"))


@users.validate(operations=("CREATE", "UPDATE"))
async def validate_user(request: AdmissionRequest[User]) -> None:
    """Reject a new name that makes the user certificate CN `<instance>#<name>` too long, and a taken callsign.

    Callsigns are compared without regard to case. Users are named independently of
    their callsign, so Kubernetes no longer keeps callsigns unique.
    """
    obj = request.resource
    if obj is None:
        return
    if request.old_resource is None and obj.name:
        common_name, _ = certificate_identity(obj)
        if len(common_name) > MAX_COMMON_NAME:
            raise AdmissionDenied(
                f"User name {obj.name} is too long: the certificate CN {common_name} has more than "
                f"{MAX_COMMON_NAME} characters",
                reason="NameTooLong",
            )
    callsign = normalize_callsign(obj.spec.callsign)
    old = request.old_resource
    if old is not None and normalize_callsign(old.spec.callsign) == callsign:
        return  # Approve, revoke and role writes leave the callsign alone
    client = await request.client(User)
    async for other in await client.list():
        if other.name != obj.name and normalize_callsign(other.spec.callsign) == callsign:
            raise AdmissionDenied(
                f"Callsign {obj.spec.callsign} is taken by user {other.name}",
                reason="CallsignTaken",
            )


@users.validate(operations=("UPDATE",))
async def validate_user_permanent(request: AdmissionRequest[User]) -> None:
    """Reject an update that removes or changes approvedAt or revokedAt: both are permanent."""
    obj = request.resource
    old = request.old_resource
    if obj is None or old is None:
        return
    if old.spec.approved_at is not None and obj.spec.approved_at != old.spec.approved_at:
        raise AdmissionDenied("An approved user stays approved", reason="ApprovalIsPermanent")
    if old.spec.revoked_at is not None and obj.spec.revoked_at != old.spec.revoked_at:
        raise AdmissionDenied("A revoked user stays revoked", reason="RevokedIsPermanent")


@users.validate(operations=("DELETE",))
async def validate_user_delete(request: AdmissionRequest[User]) -> None:
    """Reject the delete of an approved or revoked User, or of a User that a Group names as manager.

    A Sync never blocks a delete.
    """
    old = request.old_resource
    if old is None:
        return
    if old.spec.revoked_at is not None:
        raise AdmissionDenied("A revoked user cannot be deleted", reason="Revoked")
    if old.spec.approved_at is not None:
        raise AdmissionDenied("An approved user cannot be deleted", reason="Approved")
    if not (name := old.name):
        return
    holders = await named_by(request, Group, lambda obj: obj.spec.assigned_managers, name)
    if holders:
        raise AdmissionDenied(f"User is still named by: {', '.join(sorted(holders))}", reason="StillReferenced")


@users.reconcile()
@reported
async def reconcile_user(user: User, ctx: Context[User]) -> None:
    """Write the UserSync states, effective roles and groups, and the user certificate."""
    syncs = ctx.cached(UserSync).list(all_namespaces=True)
    report_integrations_synced(ctx, observe_syncs(user, syncs, lambda sync: sync.spec.user_ref))
    await reconcile_certificate(user, ctx)
    resolve_refs(ctx, Group, user.spec.assigned_groups)
    by_name = groups_by_name(ctx)
    groups = resolve_refs(ctx, Group, [ObjectRef(name=name) for name in effective_groups(user, by_name)])
    roles = resolve_refs(ctx, Role, [ObjectRef(name=name) for name in effective_roles(user, by_name)])
    mark_resolved(ctx)
    ctx.set_status(effective_roles=roles, effective_groups=groups)


@users.watch(CertificateRequest)
def certificate_request_changed(request: CertificateRequest) -> list[ResourceKey]:
    """Requeue the User that the label of this request names. The request has no owner (ADR 0003)."""
    name = ((request.metadata.labels if request.metadata else None) or {}).get(USER_LABEL)
    return [ResourceKey(name)] if name else []


@users.watch(Role)
def role_changed(role: Role) -> list[ResourceKey]:
    """Requeue users that hold this role, directly or through a group."""
    # Initial lists queue every user; reverse lookups need synced caches.
    if not users.ready:
        return []
    groups = groups_by_name(users)
    return [
        ResourceKey(user.name)
        for user in users.cached(User).list()
        if user.name and role.name in effective_roles(user, groups)
    ]


@users.watch(Group)
def group_changed(group: Group) -> list[ResourceKey]:
    """Requeue users in this group or in a group below it."""
    if not users.ready:
        return []
    groups = groups_by_name(users)
    if group.name:
        groups[group.name] = group
    return [
        ResourceKey(user.name)
        for user in users.cached(User).list()
        if user.name and group.name in effective_groups(user, groups)
    ]


@users.watch(UserSync)
def user_sync_changed(sync: UserSync) -> list[ResourceKey]:
    """Requeue the User that this UserSync names."""
    return requeue_named(users, User, sync.spec.user_ref)
