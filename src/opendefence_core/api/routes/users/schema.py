"""User request and response bodies."""

from collections.abc import Mapping
from typing import Self

from pydantic import Field

from lib_opendefence_core.models.v1alpha1 import Role, User
from lib_opendefence_core.models.v1alpha1.user import CALLSIGN_PATTERN
from opendefence_core.api.lib.uids import id_of
from opendefence_core.api.lib.users import UserState, state_of
from opendefence_core.api.schema import ApiModel, RoleRef


class RenameUserRequest(ApiModel):
    """Callsign to give the user."""

    callsign: str = Field(pattern=CALLSIGN_PATTERN)


class ApproveUserRequest(ApiModel):
    """Approval code the user showed."""

    approval_code: str = Field(min_length=1)


class UserResponse(ApiModel):
    """User, as the platform shows them. `name` is for display, `id` addresses them."""

    id: str
    name: str
    callsign: str
    state: UserState
    approved: bool
    roles: list[RoleRef]
    effective_roles: list[RoleRef]

    @classmethod
    def from_resource(cls, user: User, roles: Mapping[str, Role]) -> Self:
        """Response for the User resource, naming the roles it holds by id."""
        return cls(
            id=id_of(user),
            name=user.name or "",
            callsign=user.spec.callsign,
            state=state_of(user),
            approved=user.spec.approved_at is not None,
            roles=RoleRef.resolve(user.spec.assigned_roles, roles),
            effective_roles=RoleRef.resolve(user.status.effective_roles if user.status else [], roles),
        )
