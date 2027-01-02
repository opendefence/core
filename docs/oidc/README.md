# Single sign-on

> [!CAUTION]
> Sign-in is still a work in progress. Core does not serve the authorize and token routes yet.

![Sign-in flow](oidc.drawio.svg)

Core is the OpenID Provider. An Integration that sets `spec.oidc` is an OIDC client.
[Integrations](../integrations.md#single-sign-on) describes the client side.

## Flow

1. The User opens the Integration with their user certificate.
2. The Integration redirects the browser to `https://auth.<domain>/api/v3/oidc/authorize` on the
   sign-in domain.
3. Traefik passes the user certificate to the OpenID Provider in the header
   `X-Forwarded-Tls-Client-Cert`.
4. The OpenID Provider checks the redirect URI against `spec.oidc.redirectUris` of the Integration.
   It finds the User from the accepted credential.
5. The OpenID Provider stores an authorization code. It redirects the browser to the redirect URI
   with the code.
6. The Integration sends the code and its OIDC client secret to
   `POST https://<domain>/api/v3/oidc/token` on the public domain.
7. The OpenID Provider checks the OIDC client secret and the code. It reads the accepted credential
   again and returns an ID token.
8. The Integration checks the ID token and starts its own session.

## API

The issuer is `https://<domain>/api/v3/oidc`. These routes are on the public domain and ask for no
credential.

| Route                                               | Answer                                              |
| --------------------------------------------------- | --------------------------------------------------- |
| `GET /api/v3/oidc/.well-known/openid-configuration` | The discovery document of the OpenID Provider.      |
| `GET /api/v3/oidc/jwks`                             | The public key that checks ID tokens, as a JWK Set. |

## OIDC client key

Core computes each OIDC client secret from the OIDC client key and the client id. Core stores no
OIDC client secret.

The OIDC client key is the key `password` of the Secret `core-oidc-clients` in `opendefence-system`.
External Secrets generates it when you install core. The Secret is immutable, because a new OIDC
client key changes every OIDC client secret.

## Keep the OIDC client secrets in a new instance

A new instance gets a new OIDC client key. To keep the old OIDC client secrets, move the old OIDC
client key. Do this before you install the Integrations.

1. Export the OIDC client key from the old instance:

   ```sh
   kubectl get secret core-oidc-clients -n opendefence-system -o yaml > core-oidc-clients.yaml
   ```

2. Install core on the new instance.
3. Replace the new OIDC client key with the old one:

   ```sh
   kubectl replace --force -f core-oidc-clients.yaml
   ```

4. Restart core. A pod that runs does not read the replaced key.

   ```sh
   kubectl rollout restart deployment core-controller core-api -n opendefence-system
   ```

Do not import the OIDC Secrets of the Integrations. Core writes them again.
