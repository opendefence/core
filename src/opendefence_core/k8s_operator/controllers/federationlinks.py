"""Index integration-owned federation reports on their cluster-scoped link."""

from cloudcoil.controller import Context, Controller, ResourceKey

from lib_opendefence_core.models.v1alpha1 import API_VERSION, FederationLink, FederationProductStatus
from lib_opendefence_core.models.v1alpha1.federationlink import FederationReportRef

federationlinks = Controller(FederationLink, name="federationlinks", all_namespaces=True)


@federationlinks.reconcile()
async def reconcile_link(link: FederationLink, ctx: Context[FederationLink]) -> None:
    """Rebuild the inventory from the informer snapshot, including after deletion or restart."""
    refs = []
    for report in ctx.cached(FederationProductStatus).list(all_namespaces=True):
        meta = report.metadata
        if report.name != link.name or not report.name or not report.namespace or not meta or not meta.uid:
            continue
        if any(
            owner.api_version == API_VERSION
            and owner.kind == "FederationLink"
            and owner.name == link.name
            and link.metadata
            and owner.uid == link.metadata.uid
            for owner in meta.owner_references or []
        ):
            refs.append(FederationReportRef(namespace=report.namespace, name=report.name, uid=meta.uid))
    ctx.set_status(reports=sorted(refs, key=lambda ref: ref.namespace))


@federationlinks.watch(FederationProductStatus)
def report_changed(report: FederationProductStatus) -> list[ResourceKey]:
    """The report name is the link name, including when its owner reference is removed."""
    return [ResourceKey(report.name)] if report.name else []
