"""Integration endpoints."""

from fastapi import APIRouter, Depends

from opendefence_core.api.dependencies import mtls_user
from opendefence_core.api.lib.integrations import has_failed_sync, list_integrations
from opendefence_core.api.lib.uids import ObjectId
from opendefence_core.api.lookups import integration_or_404
from opendefence_core.api.routes.integrations.schema import FALLBACK_LANGUAGE, IntegrationResponse

router = APIRouter(prefix="/integrations", tags=["integrations"], dependencies=[Depends(mtls_user)])


@router.get("")
async def read_integrations(language: str = FALLBACK_LANGUAGE) -> list[IntegrationResponse]:
    """Integrations installed on the platform."""
    return [
        IntegrationResponse.from_resource(integration, language, sync_failed=await has_failed_sync(integration))
        for integration in await list_integrations()
    ]


@router.get("/{integration_id}")
async def read_integration(integration_id: ObjectId, language: str = FALLBACK_LANGUAGE) -> IntegrationResponse:
    """Integration by id."""
    integration = await integration_or_404(integration_id)
    return IntegrationResponse.from_resource(integration, language, sync_failed=await has_failed_sync(integration))
