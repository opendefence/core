"""Controller groups included by the platform controller."""

from typing import Any

from cloudcoil.controller import Controller

from opendefence_core.k8s_controller.controllers.groups import groups
from opendefence_core.k8s_controller.controllers.integrations import integrations
from opendefence_core.k8s_controller.controllers.invites import invites
from opendefence_core.k8s_controller.controllers.ocsp import ocsp
from opendefence_core.k8s_controller.controllers.roles import roles
from opendefence_core.k8s_controller.controllers.users import users

ALL_CONTROLLERS: tuple[Controller[Any], ...] = (users, groups, roles, invites, integrations, ocsp)

__all__ = ["ALL_CONTROLLERS", "groups", "integrations", "invites", "ocsp", "roles", "users"]
