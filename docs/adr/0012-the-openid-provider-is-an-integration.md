# The OpenID Provider is an Integration

Integrations need single sign-on. The OpenID Provider (OP) is thus an ordinary Integration, and core takes no part in the protocol. Each deployment has one OP, chosen at deploy time. Another OP, such as Kanidm, can replace `integration-oidc` if it keeps this contract.

The OP sets `spec.oidc.provider: true` in its Integration. An Integration that uses the OP is a Relying Party (RP). In `spec.oidc`, the RP declares its redirect URIs, the scopes that it can get, and the name of a ConfigMap. The `client_id` is the name of the Integration of the RP. Core checks these fields at admission, and admits only one OP.

The RP creates the ConfigMap in its namespace, and gives the ServiceAccounts of the OP `get` and `patch` on it. The OP writes `issuer` and `clientId` into the ConfigMap. The OP reports each RP in an IntegrationSync in its own namespace (ADR 0007). Thus no Integration reads the namespace of a different Integration, and core writes nothing for the OP.

The RP and the OP are in the Linkerd mesh. The OP identifies the RP from the Linkerd identity of the caller: the namespace of the caller must be the `client_id`. Thus an RP has no `client_secret`.

The ID Token contains these claims. Each OP must give the same values, so that the RPs keep their accounts.

| Scope     | Claims                                                                                           |
| --------- | ------------------------------------------------------------------------------------------------ |
| `openid`  | `sub`: the User name (ADR 0002), and the standard claims `iss`, `aud`, `iat`, `exp`, and `nonce` |
| `profile` | `preferred_username`: the User name. `name`: the callsign                                        |
| `groups`  | `groups`: the effective Groups of the User                                                       |
| `roles`   | `roles`: the effective Roles of the User that the RP adds in `addRoles`                          |

An RP can always get `openid` and `profile`. It can get `groups` and `roles` only if it lists them in `spec.oidc.scopes`.
