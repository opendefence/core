"""Reading and managing platform users."""

from datetime import UTC, datetime
from typing import Literal

from lib_opendefence_core.logging import get_logger
from lib_opendefence_core.models.v1alpha1 import User
from lib_opendefence_core.models.v1alpha1.user import normalize_callsign
from opendefence_core.certificates import has_user_certificate

type UserState = Literal["pending", "active", "revoked"]


logger = get_logger(__name__)


class CallsignTaken(Exception):
    """A user with the callsign already exists"""


def state_of(user: User) -> UserState:
    if user.spec.revoked_at is not None:
        return "revoked"
    if user.spec.approved_at is not None and has_user_certificate(user, datetime.now(UTC)):
        return "active"
    return "pending"


async def list_users(state: UserState | None = None) -> list[User]:
    """Users, or only the ones in the state."""
    users = [user async for user in await User.async_list()]
    if state is None:
        return users
    return [user for user in users if state_of(user) == state]


async def check_callsign(callsign: str, *, excluding: str | None = None) -> None:
    """Fail on a callsign another user holds. The webhook is the authoritative check."""
    wanted = normalize_callsign(callsign)
    for user in await list_users():
        if normalize_callsign(user.spec.callsign) == wanted and user.name != excluding:
            raise CallsignTaken


async def rename(user: User, callsign: str) -> User:
    """Change the user's callsign."""
    user.spec.callsign = callsign
    renamed = await user.async_update()
    logger.audit("User %s callsign changed to %s", user.name, callsign)
    return renamed


async def approve(user: User) -> User:
    """Approve the user"""
    user.spec.approved_at = datetime.now(UTC)
    approved = await user.async_update()
    logger.audit("User %s approved", user.name)
    return approved


async def revoke(user: User) -> User:
    """Revoke the user"""
    user.spec.revoked_at = datetime.now(UTC)
    revoked = await user.async_update()
    logger.audit("User %s revoked", user.name)
    return revoked
