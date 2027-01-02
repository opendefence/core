# Integrations

> [!CAUTION]
> Integration support is still a work in progress. Some features are not available yet.
> Expect frequent breaking changes.

An integration is a product, such as TAK, installed next to core in its own namespace. It tells core
about itself with an `Integration`:

```yaml
apiVersion: platform.opendefence.fi/v1alpha1
kind: Integration
metadata:
  name: tak # same as the namespace
spec:
  displayName: TAK
  version: "0.0.1"
  info:
    ui:
      type: ModuleFederation
      moduleFederation:
        remoteEntry: /integrations/tak/ui/remoteEntry.js
  addRoles:
    - name: tak-admin
      displayName: TAK admin
  network:
    ingress:
      httpRoutes:
        - domain: App
          path: /integrations/tak/ui
          service: tak-ui
          port: 8080
```

All fields: `kubectl explain odintegration.spec --recursive`

## Paths

You get everything under `/integrations/<name>`. If you need more paths or ports, request them in
`spec.network.ingress`.

## UI

The UI is loaded into the core UI with [Module Federation](https://module-federation.io/).
Name the remote `<name>-integration` and expose `./remote-ui`, typed in
[`remoteContract.ts`](../ui/src/components/integration/remoteContract.ts).

## Users

Watch the `User` resources and create accounts based on `status.effectiveRoles` and
`status.effectiveGroups`. Report back with a `UserSync` so admins see whether it worked. Groups and
roles work the same way with `GroupSync` and `RoleSync`.

## Single sign-on

Core is the OpenID Provider. Set `spec.oidc` to make your integration an OIDC client. The client id
is the name of the integration.

```yaml
spec:
  oidc:
    secretName: tak-oidc
    redirectUris:
      - domain: App
        path: /integrations/tak/ui/callback
```

Core writes the Secret `secretName` into your namespace. Do not create a Secret with that name
yourself: core does not write into a Secret that it did not make.

| Key            | Value                                                    |
| -------------- | -------------------------------------------------------- |
| `issuer`       | The OpenID Provider URL: `https://<domain>/api/v3/oidc`. |
| `clientId`     | The name of the integration.                             |
| `clientSecret` | The OIDC client secret.                                  |

Give `issuer` to your OIDC library. The library reads the other settings from
`<issuer>/.well-known/openid-configuration`.

Each redirect path must be at or below one of your `httpRoutes` on the same domain. Core accepts no
other redirect URI.
