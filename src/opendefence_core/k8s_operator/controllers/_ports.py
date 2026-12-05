"""Services for the TCP and UDP ports that an Integration lists."""

from cloudcoil.apimachinery import IntOrString, ObjectMeta
from cloudcoil.models.kubernetes.core.v1 import Service, ServicePort, ServiceSpec

from lib_opendefence_core.models.v1alpha1 import Integration
from lib_opendefence_core.models.v1alpha1.integration import IntegrationPort
from opendefence_core.k8s_operator.controllers._refs import CachedStore


def _target(backend: Service | None, port: IntegrationPort) -> tuple[dict[str, str], IntOrString] | None:
    """Selector and target port of the backend Service port that the entry names."""
    spec = backend.spec if backend else None
    if spec is None or not spec.selector:
        return None
    for item in spec.ports or []:
        if item.port == port.port and (item.protocol or "TCP") == port.protocol:
            return spec.selector, item.target_port or IntOrString(item.port)
    return None


def port_services(
    integration: Integration,
    backends: CachedStore[Service],
    service_type: str,
) -> tuple[list[Service], list[str]]:
    """The <service>-external Services in the Integration's namespace, and the names of the ports with no backend.

    Each backend Service gets one Service, which carries every public port that names it.
    A NodePort Service opens the public port on the node. A LoadBalancer Service leaves that to the load balancer.
    """
    node_port = service_type == "NodePort"
    grouped: dict[str, tuple[dict[str, str], list[ServicePort]]] = {}
    missing: list[str] = []
    for port in integration.spec.network.ingress.ports:
        number = port.public_port
        target = _target(backends.get(port.service, integration.name), port)
        if target is None:
            missing.append(port.name)
            continue
        selector, target_port = target
        _, service_ports = grouped.setdefault(port.service, (selector, []))
        service_ports.append(
            ServicePort(
                name=f"{port.protocol.lower()}-{number}",
                protocol=port.protocol,
                port=number,
                target_port=target_port,
                node_port=number if node_port else None,
            )
        )
    return [
        Service(
            metadata=ObjectMeta(name=f"{name}-external", namespace=integration.name),
            spec=ServiceSpec(
                type=service_type,
                allocate_load_balancer_node_ports=None if node_port else False,
                selector=selector,
                ports=ports,
            ),
        )
        for name, (selector, ports) in grouped.items()
    ], missing
