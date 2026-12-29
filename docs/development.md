# Development

Get the cluster up with the [quick start](../README.md#quick-start) first. `task` lists everything else.

API docs: <https://app.local-dev.opendefence.fi/api/docs>

## Local CA

Import it into your browser or OS to get rid of the certificate warnings:

```sh
task base:export-ca > public-root-ca.pem
curl --cacert public-root-ca.pem https://local-dev.opendefence.fi/api/v3/health
```

## kubectl

```sh
kubectl api-resources --categories=opendefence   # our resources and their short names
kubectl get opendefence -A
kubectl explain oduser.spec
```

## Before a PR

```sh
uv run --locked prek install   # git hooks, once
task build:manifests           # if you touched models, controllers or RBAC
task test
task lint
task build:lint
```

## Another base version

```sh
task up BASE_REF=<commit> BASE_VERSION=<tag>   # new cluster
task base:install BASE_VERSION=<tag>           # existing cluster
```

## Deploy to a server

Verified to work, but not production-ready. Kubeconfig goes in `k3s-azure.yaml`.

```sh
task deploy:cloud CLOUD_DOMAIN=<domain>                           # released version
task deploy:cloud CLOUD_DOMAIN=<domain> CLOUD_SSH=<user>@<host>   # your branch
```
