"""Shared identity types for platform.opendefence.fi/v1alpha1."""

from typing import Annotated

from cloudcoil.apimachinery import Condition, Time
from cloudcoil.crd import ListType, PrinterColumn
from cloudcoil.pydantic import BaseModel
from pydantic import Field

API_VERSION = "platform.opendefence.fi/v1alpha1"
# `kubectl get opendefence` lists every platform kind
CATEGORIES = ("opendefence",)

# Condition every platform resource reports once its name refs resolve
REFERENCES_RESOLVED_CONDITION = "ReferencesResolved"
# Condition the controller sets: True when its last reconcile of this generation completed
READY_CONDITION = "Ready"


class PlatformCondition(Condition):
    """Kubernetes condition with descriptions for generated CRD schemas."""

    last_transition_time: Time = Field(
        alias="lastTransitionTime",
        description="RFC 3339 timestamp when the condition last changed status.",
    )
    message: str = Field(
        description="Human-readable details about the condition's current state.",
    )
    observed_generation: int | None = Field(
        default=None,
        alias="observedGeneration",
        description="Resource generation used to determine the condition.",
    )
    reason: str = Field(
        description="Machine-readable reason for the condition's current state.",
    )
    status: str = Field(
        description="Whether the condition is True, False, or Unknown.",
        json_schema_extra={"enum": ["True", "False", "Unknown"]},
    )
    type: str = Field(
        description="Machine-readable type identifying the condition.",
    )


class ObjectRef(BaseModel):
    """Name of a cluster-scoped platform resource."""

    name: str = Field(
        min_length=1,
        description="Kubernetes resource name of the referenced platform resource.",
    )


class ResolvedRef(BaseModel):
    """Name plus the Kubernetes UID of a resolved platform resource."""

    name: str = Field(
        min_length=1,
        description="Kubernetes resource name of the platform resource.",
    )
    uid: str = Field(
        min_length=1,
        description="Kubernetes UID of the platform resource.",
    )


class PlatformStatus(BaseModel):
    """Ready conditions and observedGeneration for platform resources.

    Not a cloudcoil ReconcileStatus: that turns on status reporting in every controller of the kind,
    also in the controller of an integration. Core's controller writes both fields itself.
    """

    conditions: Annotated[
        list[PlatformCondition],
        ListType("map", keys=("type",)),
        PrinterColumn(
            name=READY_CONDITION,
            json_path=f'.status.conditions[?(@.type=="{READY_CONDITION}")].status',
            type="string",  # required, because the field itself is a list
        ),
    ] = Field(
        default_factory=list,
        description="Conditions describing the resource's current reconciliation state.",
    )
    observed_generation: int | None = Field(
        default=None,
        alias="observedGeneration",
        description="Most recent metadata.generation observed by the controller.",
    )
