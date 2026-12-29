# OpenDefence core

> [!CAUTION]
> Core is still a work in progress. You can follow development in this repository.
> Expect rough corners and frequent breaking changes.

The controller, REST API, web UI and CRDs of OpenDefence. Runs on top of the cluster services
from [opendefence/base](https://github.com/opendefence/base).

This repository publishes:

- **Zarf package**: `oci://ghcr.io/opendefence/packages/core`
- **Container images**: `ghcr.io/opendefence/core` and `ghcr.io/opendefence/core-ui`
- **CRDs**: `platform.opendefence.fi/v1alpha1`, in [`manifests/crds/crds.yaml`](manifests/crds/crds.yaml)
- **Python library**: [`lib-opendefence-core`](src/lib_opendefence_core/README.md), with the CRD models and logging

## Quick start

Needs Docker or Podman, [mise](https://mise.jdx.dev/), and ports 80 and 443 free.

```sh
mise install   # tools
task up        # start
task dev       # hot reload
task test
task lint
task down      # delete
```

Get a first admin code and log in at <https://local-dev.opendefence.fi>:

```sh
uv run --locked opendefence_core api invite
```

With the certificate installed, the UI is at <https://app.local-dev.opendefence.fi>.

See what's in the cluster:

```sh
kubectl get opendefence -A
kubectl get pods -n opendefence-system
```

## Documentation

See [`docs/adr/`](docs/adr/) for architecture decisions and [`GLOSSARY.md`](GLOSSARY.md) for
terminology.

Agent contributors: see [`AGENTS.md`](AGENTS.md).
