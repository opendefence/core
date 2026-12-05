"""Services for the TCP and UDP ports that an Integration lists."""

from cloudcoil.apimachinery import IntOrString, ObjectMeta
from cloudcoil.models.kubernetes.core.v1 import Service, ServicePort, ServiceSpec

from lib_opendefence_core.models.v1alpha1 import Integration
from lib_opendefence_core.models.v1alpha1.integration import IntegrationPort
from opendefence_core.k8s_controller.controllers._refs import CachedStore

# Most ports that one entry can cover. Each port of a range is one port of the Service.
MAX_PORT_RANGE = 256


def public_numbers(port: IntegrationPort) -> range:
    """The public ports that the entry covers. The range is empty when publicPortEnd is below publicPort."""
    return range(port.public_port, (port.public_port_end or port.public_port) + 1)


def _target(backend: Service | None, number: int, protocol: str) -> tuple[dict[str, str], IntOrString] | None:
    """Selector and target port of the backend Service port with the number and protocol."""
    spec = backend.spec if backend else None
    if spec is None or not spec.selector:
        return None
    for item in spec.ports or []:
        if item.port == number and (item.protocol or "TCP") == protocol:
            return spec.selector, item.target_port or IntOrString(item.port)
    return None


def port_services(
    integration: Integration,
    backends: CachedStore[Service],
    service_type: str,
) -> tuple[list[Service], list[str]]:
    """The <service>-external Services in the Integration's namespace, and the names of the ports with no backend.

    Each backend Service gets one Service, which carries every public port that names it.
    A range needs a backend Service port for each of its ports. Without one of them, the entry opens no port.
    A NodePort Service opens the public port on the node. A LoadBalancer Service leaves that to the load balancer.
    """
    node_port = service_type == "NodePort"
    grouped: dict[str, tuple[dict[str, str], list[ServicePort]]] = {}
    missing: list[str] = []
    for port in integration.spec.network.ingress.ports:
        backend = backends.get(port.service, integration.name)
        targets = [_target(backend, port.port + offset, port.protocol) for offset in range(len(public_numbers(port)))]
        found = [target for target in targets if target is not None]
        if len(found) < len(targets):
            missing.append(port.name)
            continue
        _, service_ports = grouped.setdefault(port.service, (found[0][0], []))
        service_ports.extend(
            ServicePort(
                name=f"{port.protocol.lower()}-{number}",
                protocol=port.protocol,
                port=number,
                target_port=target_port,
                node_port=number if node_port else None,
            )
            for number, (_, target_port) in zip(public_numbers(port), found, strict=True)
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
