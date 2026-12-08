# core

OpenDefence core: the operator, REST API, CRDs, and Traefik middlewares of the
operational platform. It runs on top of the operators from
[opendefence/base](https://github.com/opendefence/base) and produces:

- the Zarf package `oci://ghcr.io/opendefence/packages/core:<version>`;
- the container image `ghcr.io/opendefence/core:<version>`, which runs both
  the operator and the API;
- the `platform.opendefence.fi/v1alpha1` CRDs in `manifests/crds/crds.yaml`;
- `taskfiles/core.yaml`, which integration repositories include to install core
  or its CRDs.

## Development usage

Have Docker or Podman available and ports 80 and 443 free, then:

```sh
mise install
uv sync
task up       # cluster and base if missing, then build and deploy core once
task dev      # Tilt: keep core deployed and hot-reload the API from src/
task down     # delete the cluster, keep registry data
task reset    # also delete registry containers and cached images
task test
task lint
```

`task up` is safe to rerun:

1. `env` starts the registries and kind cluster if they are missing, using
   base's taskfiles from its `main` branch. It then installs
   `oci://ghcr.io/opendefence/base:latest` in local CA mode, unless a `base`
   package is already deployed (for example by `task up` in a base checkout).
   Override with `BASE_VERSION=<tag>` or `BASE_ISSUER`; reinstall explicitly
   with `task base:install BASE_VERSION=<tag>`.
2. `dev:ci` builds core from this checkout and deploys it once (`tilt ci`).

Remote includes are a Task experiment, enabled in `.taskrc.yml`; Task asks you
to trust each remote file the first time. To pin base, pass `BASE_REF=<commit>`
together with a `BASE_VERSION` published from that commit.

`task dev` runs `tilt up`. Tilt renders the package with
`values/local-dev.yaml`, builds the `dev` Dockerfile target, pushes it to
base's local registry, and port-forwards the API to `localhost:8000`. Changes
under `src/` are synced into the API container, which reloads; the operator is
rebuilt and restarted. Changes to `pyproject.toml` or `uv.lock` rebuild both.

Traefik serves the UI at `https://local-dev.opendefence.fi/` and the public and
enrollment routes at `/api/` (the name resolves to 127.0.0.1), with
interactive docs at `/api/docs`. The certificate comes from base's local CA;
trust it in your browser or OS once:

```sh
task base:export-ca > public-root-ca.pem
curl --cacert public-root-ca.pem https://local-dev.opendefence.fi/api/v3/health
```

`https://app.local-dev.opendefence.fi/` serves the UI and the rest of the API.
It requires a user client certificate. The name also resolves to 127.0.0.1:

```sh
curl --cacert public-root-ca.pem --cert user.pem --key user.key \
  https://app.local-dev.opendefence.fi/api/v3/users/me
```

A new deployment has no users. Create the first administrator's invite:

```sh
uv run --locked opendefence_core api invite
```

Open `https://local-dev.opendefence.fi/login?code=<code>` and choose a
callsign. The invite is single-use and approves itself, so no second
administrator is needed. Download the certificate and import it into your
browser. Then open `https://app.local-dev.opendefence.fi/`.

Try the platform objects with the examples:

```sh
kubectl apply -f examples/demo.yaml -f examples/invites/
kubectl patch user <name> --type merge --patch-file examples/users/approve.yaml
```

## How it works

Users, Groups, Roles, Invites, and Integrations are cluster-scoped; UserBindings are
namespaced. Objects reference each other by name (`assignedRoles`, `assignedGroups`,
`assignedParent`, `assignedManagers`), and the operator resolves the names to UIDs in
their status, reporting `ReferencesResolved`. Enrollment generates the resource
name. The callsign is mutable display metadata. Two users cannot hold the same
callsign, compared without regard to case. Callsign changes preserve the
resource name, UID, certificate, and bindings.

The **operator** (`opendefence_core operator run`, Deployment `core-operator`)
reconciles them:

- An approved, unrevoked User gets a one-shot cert-manager `CertificateRequest`
  named `user-<resource-name>` in `opendefence-client-certs`.
  cert-manager signs the CSR from the user's browser with `core-client-issuer`,
  which uses base's client CA and adds core's OCSP URL.
  The server never holds the user's private key.
  `CertificateReady` reports progress. `status.publicKey` contains the SHA-256
  fingerprint of the public key SPKI. See [User certificates](docs/certificates/README.md)
  for the certificate contract and settings.
- The admission webhook rejects Group cycles and missing parent groups. It
  rejects the deletion of a Group that has child groups, or that a User or an
  Invite names in `assignedGroups`. It rejects the deletion of a User that has
  UserBindings, or that a Group names in `assignedManagers`. It rejects the
  deletion of a Role that a User, a Group, or an Invite names in `assignedRoles`,
  unless an Integration owns the Role. With `failurePolicy: Fail`, those
  writes are rejected while the operator is down.

The **REST API** (`opendefence_core api run`, Deployment `core-api`) serves
under `/api/v3`:

| Endpoint                      | Purpose                                                                       |
| ----------------------------- | ----------------------------------------------------------------------------- |
| `GET /health`                 | Liveness and readiness probe                                                  |
| `POST /enrollment/check`      | Whether an invite code can be redeemed                                        |
| `POST /enrollment`            | Redeem an invite code into a pending User; returns its status and a JWT       |
| `GET /enrollment`             | The caller's enrollment status, approval code, and certificate identity (JWT) |
| `POST /certificates/csr`      | Store the caller's CSR for signing (JWT)                                      |
| `GET /certificates/chain.pem` | The caller's issued certificate chain (JWT)                                   |
| `POST /certificates/ocsp`     | OCSP status of a user certificate; DER request in the body                    |
| `GET /certificates/ocsp/...`  | OCSP status of a user certificate; base64 request in the path                 |

`<domain>` serves only the routes above and the API docs. Other paths return `404` there.
`/api/docs` on `<domain>` lists only those routes. On `app.<domain>` it lists all routes.
Every other route needs a client certificate and is served on `app.<domain>`.
`GET /users/me` and `/integrations` accept any accepted certificate.
`/users`, `/groups`, `/invites`, and `/roles` also need the `superadmin` role, held directly or through a group.
Otherwise the API returns `403`. See
[docs/certificates/README.md](docs/certificates/README.md#client-certificate-authentication).

JWTs are ES256, signed with a cert-manager-generated key that the API reloads
when cert-manager rotates it. The API reads `CORE_API_*` environment variables:
`CORE_API_JWT_KEY_PATH`, `CORE_API_JWT_LIFETIME`, `CORE_API_JWT_ISSUER`, and
`CORE_API_OCSP_SIGNER_PATH`.

The API and the operator read the `core-config` ConfigMap as environment variables.
`CORE_DOMAIN` is the `domain` value. `CORE_DEPLOYMENT` is the first DNS label
of `domain`, for example `local-dev`. Both are required.
`CORE_DEPLOYMENT` must have at most 55 characters.
The operator also reads `CORE_OPERATOR_*` environment variables from the `core-operator-config` ConfigMap:
`CORE_OPERATOR_USER_CERTIFICATE_DURATION`.

### Integrations

An `Integration` records an installed product: its version, UI product info, extra
roles, and the traffic it needs from outside the cluster. The operator creates each extra
role as a cluster `Role` owned by the Integration, and deletes that Role when
the Integration drops it.

`spec.network.ingress.httpRoutes` lists HTTP paths on the `App` host (`app.<domain>`) or the `Public` host (`<domain>`).
`spec.network.ingress.ports` lists TCP and UDP ports.
The operator opens each port with a Service named `<service>-external` in the namespace named after the Integration.
Each port sets the `publicPort` that clients connect to. Core does not assign ports.
A port with `publicPortEnd` covers the range from `publicPort` to `publicPortEnd`, at most 256 ports.
Each port of the range goes to the Service port that is the same distance above `port`, so the Service must list each of them.
One Integration can list the same public port on TCP and on UDP.
The operator refuses a public port that another Integration lists, on each protocol.
The `PortsReady` condition reports the result.
This traffic does not come through the mesh, so the Linkerd `Server` for the port must allow unauthenticated clients.

`spec.network.ingress.httpsPorts` claims TLS ports of Traefik, each the origin `https://<domain>:<publicPort>` for one Service.
Base lists the TLS ports in its `traefik.tlsPorts` value.
An HTTPS port is a TCP port: the operator refuses one that the Integration lists twice, or that another Integration lists on either protocol.
`backendTLS.caSecret` names a Secret in the integration namespace whose `ca.crt` verifies a backend that serves TLS itself.
`clientCert: Required` makes the handshake demand a platform client certificate.
The operator serves each HTTPS port with an `IngressRoute` named `<name>-tls-<publicPort>` on the Traefik entrypoint `tls-<publicPort>`, for every path on `<domain>`.
With `backendTLS`, a `ServersTransport` of the same name verifies the backend as `<service>.<namespace>.svc`.
With `clientCert: Required`, the port takes the TLS options and the client certificate header of the `App` host.
`tls: Passthrough` serves the port with an `IngressRouteTCP` of the same name instead: Traefik sends the TLS stream for the SNI `<domain>` to the Service unopened. The backend presents its own certificate for `<domain>` and sees any client certificate itself, so the operator refuses `backendTLS` and `clientCert` with it.
`PortsReady` is `False` with the reason `EntrypointNotFound` while Traefik's Service has no port for the entrypoint.

The operator serves the routes with one `IngressRoute` for each host, named `<name>-public` and `<name>-app`, in the namespace named after the Integration.
A backend on the `App` host gets the verified client certificate in the `X-Forwarded-Tls-Client-Cert` header.
A `path` that starts with `^` is a regular expression. Its plain part before the first special character must be an allowed path.
The platform answers 403 on each path in a route's `blockedPaths`. A blocked path must be below its route.
An Integration owns the paths below `/integrations/<name>`. It can also ask for a path that starts with `/.well-known/` or `/_`.
The operator refuses an Integration that asks for a different path, or for a path that overlaps a path of another Integration on the same host.
The operator also refuses a `productInfo.ui.moduleFederation.remoteEntry` that is not a path below `/integrations/<name>/`.

A `ModuleFederation` UI is an ESM remote with the name `<name>-integration` that exposes `./remote-ui`.
`ui/src/components/product/remoteContract.ts` defines what the module exports and what the host gives it.
The host shows the remote inside an element with the attribute `data-integration="<name>"`.
The remote must keep its CSS below that attribute, and must not include a CSS reset.
Content that the remote moves to `document.body` is outside that element.
Each Linkerd `Server` that a route reaches needs an `AuthorizationPolicy` for the ServiceAccount `traefik` in `traefik-system`.

An integration can report its health with the `Healthy` condition in the status of its own Integration.
For that, the integration gives its ServiceAccount a ClusterRole with the `patch` verb on `integrations/status`, with its own name in `resourceNames`.
Kubernetes ignores a change to `spec` in a status write, so this role cannot change the routes or the ports.
The `spec` of an Integration cannot change after its creation, so an integration cannot ask for more routes or ports later.
To change the `spec`, delete the Integration and create it again.
The API shows an Integration as `degraded` while `Healthy` or `PortsReady` is `False`.
An Integration with no `Healthy` condition is not degraded.

An integration creates one `UserBinding` per User in its own namespace, naming
the User in `spec.userRef`, and sets the binding's `Synced` condition to
`True` once the User is provisioned. The condition must include the current
binding generation in `observedGeneration`. Core lists the bindings and their sync
state in the User's `status.bindings` and `BindingsSynced` condition, and
blocks deleting a User while bindings remain.

A User's `status.effectiveRoles` and `status.effectiveGroups` are effective: they include each
ancestor group and the roles that those groups grant. Integrations read them
when the `ReferencesResolved` condition is `True`.

Integration workloads must not use User or UserBinding identities.
Core does not issue workload credentials.

Integration repositories include `taskfiles/core.yaml` remotely, pinned to a
core commit, and enable the `REMOTE_TASKFILES` experiment like this repository
does in `.taskrc.yml`. Write include vars with a `default` so that the command
line can still override them:

```yaml
version: "3"
includes:
  core:
    taskfile: https://raw.githubusercontent.com/opendefence/core/<commit>/taskfiles/core.yaml
    vars:
      CORE_VERSION: '{{.CORE_VERSION | default "<published-version>"}}'
      CORE_REF: <commit>
      # Local development: the kind cluster's hostname, without HSTS, with NodePort Services
      CORE_SET_VALUES: domain=local-dev.opendefence.fi,hsts.maxAge=0,ports.serviceType=NodePort
```

| Task           | Effect                                                                                   |
| -------------- | ---------------------------------------------------------------------------------------- |
| `core:install` | Deploy `CORE_PACKAGE` (default `oci://ghcr.io/opendefence/packages/core:<CORE_VERSION>`) |
| `core:remove`  | Remove the core package                                                                  |
| `core:status`  | Show core's Deployments and the platform objects                                         |
| `core:crds`    | Apply only the CRDs from `CORE_REF`, to work with the platform kinds without core        |

`CORE_VALUES_FILE` and `CORE_SET_VALUES` pass deployment values. Like base,
Zarf deploys to the current kube-context, which must equal `KUBE_CONTEXT`
(default `kind-<CLUSTER_NAME>`).

## Package

`zarf.yaml` defines the package. Components deploy in order:

1. `domain`: reads the `domain` value from base's `client-root-ca`
   Certificate. It fails if base has no domain.
2. `namespaces`: `opendefence-system` (Linkerd-injected) and
   `opendefence-client-certs` (user certificates).
3. `crds`: the `platform.opendefence.fi/v1alpha1` CRDs (User, Group, Role,
   Invite, UserBinding, Integration).
4. `traefik-middlewares`: shared middlewares in Traefik's `traefik-system`
   namespace, referenced as `traefik-system-<name>@kubernetescrd`.
5. `operator`: the operator, its RBAC, and its admission webhook. The webhook's
   serving certificate comes from base's `internal-root-issuer`; cert-manager
   injects its CA.
6. `api`: the REST API, its RBAC, and its JWT signing key.
7. `ui`: the web UI.
8. `ingress`: the `domain` certificate from `public-issuer`, Traefik's default
   `TLSStore`, and the `IngressRoute`s. `<domain>` serves the UI and the
   enrollment routes. `app.<domain>` serves the UI and the whole API behind
   the `core-mtls` TLSOption, which requires a user client certificate.

Resources are raw YAML in `manifests/`; the middlewares, API, and ingress use
Go templates. `manifests/crds/crds.yaml` and `manifests/operator/operator.yaml`
are generated from the operator code; regenerate them after changing models,
controllers, webhooks, or RBAC rules (a test fails while they are stale).
The hand-written patches in `manifests/operator/kustomization.yaml` harden the
generated operator Deployment and webhook configuration:

```sh
task build:manifests
```

Deployment configuration is Zarf package values. `values/values.yaml` holds the
defaults baked into the package, `values/values.schema.json` validates them,
and `values/local-dev.yaml` is the development variant used by Tilt and the
build tasks:

| Value               | Default        | local-dev                  | Effect                                                                       |
| ------------------- | -------------- | -------------------------- | ---------------------------------------------------------------------------- |
| `domain`            | from base      | `local-dev.opendefence.fi` | Public hostnames `<domain>` and `app.<domain>`, their certificate and routes |
| `hsts.maxAge`       | `31536000`     | `0`                        | HSTS max-age; `0` clears it in your browser                                  |
| `ports.serviceType` | `LoadBalancer` | `NodePort`                 | Service type that opens integration ports; kind has no load balancer         |

Set `domain` in base, not in core. A core deploy reads it from base's
`client-root-ca` Certificate and fails when base has no domain. Base's value
replaces any `domain` in core values or `--set-values`. Tilt and
`task build:inspect` render without a cluster, so `values/local-dev.yaml` sets
`domain` for them. `task env` passes the same file to base.

Set `domain` once per deployment and do not change it.
Its first DNS label becomes `CORE_DEPLOYMENT` and part of every user certificate CN.
Base's schema limits that label to 55 characters.

```sh
task build:lint
task build:inspect                    # render with VALUES_FILE (default local-dev)
task build:deploy                     # zarf dev deploy --connected, no Tilt
task build:package ARCH=amd64 BUILD_DIR=.build
```

The package targets connected deployment and has no offline image inventory
yet. `build:deploy` deploys the image tag pinned in the manifests, so it needs
that version to be published; use Tilt for unpublished code.

To deploy to a remote cluster, put its kubeconfig in `k3s-azure.yaml` or set
`CLOUD_KUBECONFIG`. Then run:

```sh
task deploy:cloud CLOUD_DOMAIN=<domain>
```

This task installs base `BASE_VERSION` with `domain` set to `CLOUD_DOMAIN`.
Then it runs `build:deploy` with `values/values.yaml`. Set `BASE_ISSUER` to
change base's issuer type. The default is `acme`. To deploy base from a local
checkout instead of `BASE_VERSION`, set `BASE_DIR` to the checkout path. The
task then runs base's `build:deploy` in that checkout.

A version that is not on `main` has no published images. To deploy it, set
`CLOUD_SSH` to `<user>@<host>` of the k3s node. The task then runs
`build:import` first. `build:import` builds both images with the package
version tag and imports them into k3s over SSH. The SSH user needs `sudo`
without a password.

## Container images

The `Dockerfile` builds a distroless image with a standalone Python.
`production` is the default target (`task build:image`); `dev` adds busybox for
Tilt's live updates and runs the synced source from `/app/src`. The entrypoint
is `tini -- opendefence_core`, and the Deployments pass `api run` or
`operator run` as arguments.

`ui/Dockerfile` builds the UI image (`task build:ui-image`). `production`
serves the built files with nginx; `dev` runs Vite for Tilt.

## Publishing and versioning

A successful `main` release publishes `lib-opendefence-core` to Nexus, the
images `ghcr.io/opendefence/core:<tag>` and `ghcr.io/opendefence/core-ui:<tag>`,
and the Zarf package `oci://ghcr.io/opendefence/packages/core:<tag>`. The workflow then creates
the Git tag. The application is delivered in the image; CI does not publish
an application wheel. The OCI tag uses `-` in place of `+`: version `0.2.1+261010`
uses tag `0.2.1-261010`.

Run `task version:bump` to update both package versions, the exact library
dependency, the image tags, and `uv.lock`. The application version comes from
installed package metadata. The library version is in its `__init__.py` file.
Set `NEXUSBOT_PAT` in the `opendefence/core` repository before a release.

Import resource models from `lib_opendefence_core.models.v1alpha1`. The old
`opendefence_core.models` path is no longer available.

## GitHub Actions

Do not edit `.github/workflows/actions.lock` by hand. When a workflow adds or
removes a `uses` dependency, update the lock:

```sh
gh actions-lock
```

## Checks

```sh
task test
task lint
task build:manifests:check
task build:lint
task --list
task -t taskfiles/core.yaml --list
task -t taskfiles/build.yaml --list
```
