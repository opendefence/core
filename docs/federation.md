# Deployment federation

Configure federation once between two OpenDefence deployments. Each eligible product applies the relationship using its own transport and sharing model. TAK is the first target. Matrix is a possible second target.

## Topology and direction

The external coordinator owns the graph, its UI, and validation of the directed acyclic graph. It writes one cluster-scoped `FederationLink` with the same name at each endpoint. Each Core sees its direct peer through `spec.peerAddress`, the FQDN or IP address of the peer's base Core deployment.

The graph arrow identifies which deployment initiates the relationship. The `flow` field describes data movement from the local deployment's perspective. For example, if A connects to B and only receives data, A declares `Local` and `ReceiveOnly`, while B declares `Peer` and `SendOnly`. For two-way exchange, both declare `Bidirectional` and the initiation edge stays the same.

## Product participation and export policy

Federation-capable products participate by default. The coordinator writes the same `excludeProducts` set at both endpoints. Product names are opaque, case-sensitive strings. An exclusion may name a private product or one that has yet to be installed.

Each sending endpoint owns its export policy. On a bidirectional link, A and B choose independently. A receive-only endpoint omits the policy.

- Select all exportable items with `all: true`, or supply a nonempty `includeGroups` list. An item matching any included group is selected.
- A match in `excludeGroups` always vetoes export, even when the item also matches an included group.
- Group names are opaque strings. Each integration defines how its exportable items match them. A rule can precede the group's creation and takes effect when a match appears.
- An integration that cannot enforce the requested flow or policy must keep the affected exchange disabled and report the limitation.
- Optional `maxHops` counts deployment boundaries, including the first delivery. A value of 1 permits delivery to the direct peer only. Forwarders may tighten an inherited allowance and must preserve any lower remaining limit.

Role-based filters are deferred.

## Status ownership

Each integration writes a namespaced `FederationProductStatus` report in its own namespace. The report uses the link's name and an owner reference to the link's UID. The namespace identifies the reporting integration. Its status records `state`, `observedLinkGeneration`, and an optional message.

The `core-operator` maintains namespace, name, and UID references in `FederationLink.status.reports`. It removes references to deleted reports and ignores reports for a previous link with the same name. The coordinator reads each referenced report. An `Applied` state with the current link generation confirms local configuration. Live connectivity requires separate evidence.

## Implementation status

Core contains both CloudCoil CRDs and the report-reference reconciler. Coordinator implementation, integration-side configuration and report writers, native endpoint discovery, hop-limit capability reporting, and live Kubernetes verification remain open.
