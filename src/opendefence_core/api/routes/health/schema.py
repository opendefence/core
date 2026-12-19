"""Health response bodies."""

from opendefence_core.api.schema import ApiModel


class HealthResponse(ApiModel):
    """The instance that answered."""

    status: str
    instance: str
    domain: str
