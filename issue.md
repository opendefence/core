# Make the repository agree with the glossary and the ADRs

`GLOSSARY.md` and `docs/adr/` record the decisions of the repository owner from 2026-12-05. They are correct. The code and the other documents are older, and they disagree in the places below. Each such place is a **contrary**. Your task is to remove every contrary.

## Method

1. Read `GLOSSARY.md` and each file in `docs/adr/`. Use their terms in all text that you write.
2. Do the renames first, one term at a time. Then do the behaviour changes, one at a time.
3. Follow `AGENTS.md` for skills, generated manifests, and checks.
4. A contrary is done when its "Done when" condition is true and the checks in `AGENTS.md` pass.
5. Stop at each open decision and ask the owner. Change nothing for that decision before the owner answers.

## Renames

These change words only. The behaviour stays the same.

| Glossary term             | The repository says                  | Start here                                                                                                                                                                                                            | Done when                                                                                                              |
| ------------------------- | ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Instance                  | deployment                           | `CORE_DEPLOYMENT`, `Config.deployment` in `src/opendefence_core/config.py`, `HealthResponse.deployment` and its readers in `ui/src`, `manifests/config.yaml`, `README.md`, `AGENTS.md`, `docs/certificates/README.md` | `git grep -iw deployment` finds only the Kubernetes kind `Deployment`                                                  |
| Public domain, App domain | `Public` host, `App` host            | `README.md` lines 160 and 172                                                                                                                                                                                         | The prose says domain. The field `host` is open decision D8                                                            |
| Platform resource (CRD)   | platform object                      | `git grep -il 'platform object'`                                                                                                                                                                                      | That command finds nothing                                                                                             |
| Integration               | product                              | `README.md` line 155, the docstrings in `src/opendefence_core/api/routes/integrations/schema.py`, the `Product*` classes in `models/v1alpha1/integration.py`, the identifiers in `ui/src`                             | "product" stays only in the field `productInfo` and in text that end users read (`ui/src/locales`, `ui/public/themes`) |
| Admin                     | superadmin, administrator            | `SUPERADMIN_ROLE` in `src/opendefence_core/naming.py` (the Role name becomes `admin`), `superadmin_user` in `api/dependencies.py`, `ui/src/api/roles.ts`, `examples/`, `tests/`                                       | `git grep -iE 'superadmin\|administrator' -- src ui tests examples docs '*.md'` finds nothing                          |
| User certificate          | mTLS certificate, client certificate | `models/v1alpha1/user.py` line 102, `naming.py` line 15, `k8s_controller/controllers/users.py` line 1, `README.md`, `docs/certificates/README.md`                                                                     | "client certificate" stays only for the TLS mechanism, for example `pass-client-cert`                                  |
| Renewal                   | replacement                          | `models/v1alpha1/user.py` line 83, `docs/certificates/README.md` line 101                                                                                                                                             | No text calls a new user certificate a replacement                                                                     |
| Integration role          | extra role                           | The comments and docstrings in `models/v1alpha1/integration.py` and `k8s_controller/controllers/integrations.py`, `README.md` line 155                                                                                | The prose says Integration role. The field `extraRoles` is open decision D8                                            |
| Operator                  | "operators" for software             | `README.md` line 4, `Taskfile.yaml` line 1                                                                                                                                                                            | "operator" means a person. Keep the container name `operator` in `manifests/controller/`: cloudcoil sets it            |
| Member                    | the members of a Role                | `GET /roles/{role_id}/members` in `api/routes/roles/views.py` and its callers in `ui/src/api/roles.ts`                                                                                                                | The route and the UI say that a User holds a Role                                                                      |

## Behaviour changes

### 1. Sync kinds (ADR 0007)

Now: there is one kind, `UserBinding`. A User has `status.bindings` and the condition `BindingsSynced`. "Failed" and "not done yet" look the same. The webhook refuses to delete a User that a UserBinding names.

Change:

- Rename `UserBinding` to `UserSync`. Add `GroupSync` and `RoleSync`. All three are namespaced, in the namespace of the Integration. The short names are `odus`, `odgs`, and `odrs`.
- The spec holds `userRef`, `groupRef`, or `roleRef`, by name.
- The Integration writes the condition `Synced` and the field `status.syncedGeneration`. That field is the `metadata.generation` of the User, Group, or Role that the Integration handled.
- Core reads these states:

  | What core finds                                                      | State                                                   |
  | -------------------------------------------------------------------- | ------------------------------------------------------- |
  | No Sync                                                              | The Integration does not handle the resource. No error. |
  | A Sync without a `Synced` condition                                  | In progress                                             |
  | `Synced` is `True`, and `syncedGeneration` is the current generation | Done                                                    |
  | `Synced` is `True`, and `syncedGeneration` is an older generation    | In progress                                             |
  | `Synced` is `False`                                                  | Failed. The reason and the message tell why.            |

- Core writes `status.syncs` on each User, Group, and Role: the namespace, the state, and the message of each Sync.
- Core writes the condition `IntegrationsSynced` on each User, Group, and Role. It is `False` with the reason `Failed` or `Pending`. It is `True` when each Sync is done, and when there is no Sync.
- Remove `UserBinding`, `status.bindings`, and `BindingsSynced`.
- A Sync never blocks a deletion. The Integration sees the deletion, completes its clean-up, and then removes its Sync.

Accepted limit: when a Group changes, the effective Roles of its Users change, but the generation of each User stays the same. A UserSync does not show that change.

Start here: `git grep -il 'userbinding\|BindingsSynced'`.

Done when: that command finds nothing, and the tests cover each state for the three kinds.

### 2. An active User has a certificate (glossary: Pending, Active)

Now: `state_of` in `src/opendefence_core/api/lib/users.py` returns `active` when `approvedAt` is set.

Change: a User is `active` only when they are approved and have a user certificate. A User who is approved and has no certificate is `pending`. The list of Users who wait for approval in the UI must then show only the Users who are not approved.

Done when: a test shows `pending` for an approved User without a certificate.

### 3. Only a User who was never approved can be deleted (ADR 0002)

Now: `validate_user_delete` in `src/opendefence_core/k8s_controller/controllers/users.py` refuses a delete only when a UserBinding or the manager list of a Group names the User.

Change: the webhook refuses the delete of each User that has `approvedAt` or `revokedAt`.

Done when: a test shows the refusal for an approved User and for a revoked User.

### 4. Revoked is permanent (glossary: Revoked)

Now: no check stops a write that removes `spec.revokedAt`.

Change: the webhook refuses an update that removes or changes `revokedAt`.

Done when: a test shows the refusal.

### 5. The name is the identity (ADR 0002)

Do this change after the owner answers D2 and D3.

Now: the Kubernetes UID is the identity in these places.

- `certificate_identity` in `src/opendefence_core/certificates.py` puts the UID in the URI SAN and in the CN tag.
- `src/opendefence_core/api/lib/mtls.py` finds the User from the UID in the certificate.
- `src/opendefence_core/api/lib/jwt.py` and `api/dependencies.py` compare the `uid` claim.
- `user_certificate_name` in `src/opendefence_core/naming.py` gives one CertificateRequest, `user-<name>`. The controller deletes it when a new certificate is approved.
- The annotation `accepted-credentials` holds only the certificate that is accepted now.
- The descriptions in `models/v1alpha1/user.py` and the section "Identity" in `docs/certificates/README.md` say that the UID identifies the User.

Change: the certificate contains the name and not the UID. Each certificate is its own resource with the name `<user name>-<index>`. Old certificate resources stay. The User status lists the serials of all the certificates. A restore drops the status, so the controller must be able to build that list again from the certificate resources.

### 6. Documents

- `docs/certificates/README.md` line 105 says "Certificates do not renew." ADR 0003 says that they can. Remove the sentence. Write no renewal process: see D1.
- `AGENTS.md` does not name `GLOSSARY.md` or `docs/adr/`. Add one line that tells agents to use the glossary terms and to read the ADRs before a design change.

### 7. Integration roles (glossary: Integration role)

Now: `validate_role_delete` in `src/opendefence_core/k8s_controller/controllers/roles.py` permits each delete of a Role that an Integration owns. A direct delete thus removes a Role that the Integration still defines.

Change: the Role goes only when the Integration is removed or when the Integration stops defining the Role. Ask the owner if you cannot tell the two cases apart in the webhook.

## Open decisions

Ask the owner. Implement nothing for these before the owner answers.

- **D1, renewal**: The process is not defined: who starts it, who approves it, and when the old certificate stops. Today no API route sets `certificateApprovedAt`. The request route needs the enrollment token, which the API issues only when an invite code is redeemed, and which is valid for 4 hours. A User thus cannot get a second certificate through the API.
- **D2, certificate field**: Which field of the user certificate contains the User name? Today the URI SAN is `urn:uuid:<UID>` and the CN is `<instance>#<tag from the UID>`.
- **D3, certificate resource**: Which kind is the resource `<user name>-<index>`? Today it is one cert-manager `CertificateRequest`.
- **D4, REST ids**: The REST `id` of each kind is the UID in compact form (`src/opendefence_core/api/lib/uids.py`), and the API hides the User name. Does the REST API change to names?
- **D5, state without a certificate**: Is a User active or pending after their certificate expired or was withdrawn?
- **D6, managers**: `assignedManagers`, the `/groups/{id}/managers` routes, and the UI for them exist. A manager gets no permission, and the glossary has no such term. Remove them or define them?
- **D7, Group status**: `effectiveParent`, `effectiveManagers`, and `effectiveRoles` of a Group hold the assigned names with their UIDs. They include no inheritance, so they are not effective by the glossary. Rename them or add the inheritance?
- **D8, CRD field names**: `host` (values `App`, `Public`) and `extraRoles` use words that the glossary avoids. A rename changes the contract for each Integration (ADR 0011).
- **D9, ADR 0004**: Its reason says that core keeps no record of past certificates. After change 5, the User status lists all serials. Does the OCSP rule or its reason change then?
- **D10, delete rule**: ADR 0002 permits the delete of a User who was "never approved". A pending User can be approved and have no certificate. Can that User be deleted?
