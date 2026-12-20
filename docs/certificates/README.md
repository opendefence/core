# User certificates

![CSR flow](csr_flow_visualization.drawio.svg)

Each approval of a User gives one user certificate.
The client generates the key pair, and the server never holds a private key.

## Flow

1. `POST /api/v3/enrollment` redeems an invite and returns a JWT, `certificateCommonName`, and `certificateUri`.
2. The client sends a CSR for that identity with `POST /api/v3/certificates/csr`.
3. The controller creates the CertificateRequest `<resource-name>-<index>` in `opendefence-client-certs`.
   The CertificateRequest is not approved, so cert-manager does not sign it.
4. An admin checks the approval code and sets `approvedAt`.
5. The controller consumes the approval and sets the `Approved` condition of the CertificateRequest.
   cert-manager signs it with `core-client-issuer`.
   The controller then writes the certificate to the Secret `<resource-name>-<index>`.
6. `GET /api/v3/certificates/chain.pem` returns the leaf certificate and the CA.
7. `GET https://app.<domain>/api/v3/users/me` with the user certificate returns the caller.

The client can also send the CSR after the approval. The controller then creates the CertificateRequest and approves it at once.
The UI sends the CSR at enrollment. It keeps the private key in the IndexedDB of the browser until the person saves the certificate.

## API

| Route                                | Status code | Meaning                                                                         |
| ------------------------------------ | ----------- | ------------------------------------------------------------------------------- |
| `POST /api/v3/certificates/csr`      | `202`       | CSR Stored but not processed                                                    |
|                                      | `400`       | Invalid CSR                                                                     |
|                                      | `401`       | No valid JWT                                                                    |
|                                      | `403`       | Revoked                                                                         |
|                                      | `409`       | A request waits for approval, the approval is used, or the User changed (retry) |
| `GET /api/v3/certificates/chain.pem` | `200`       | PEM chain                                                                       |
|                                      | `401`       | No valid JWT                                                                    |
|                                      | `409`       | Not ready                                                                       |
| `POST /api/v3/certificates/ocsp`     | `200`       | DER OCSP response                                                               |
| `GET /api/v3/certificates/ocsp/...`  | `200`       | DER OCSP response                                                               |

The body is `{"csr": "<PEM>"}`. A valid CSR has an ECDSA P-256 key, a valid signature, the subject
`CN=<certificateCommonName>`, and one extension: a subjectAltName with the URI `<certificateUri>`.
The limit is 8192 characters.

## User certificate authentication

`app.<domain>` requires a user certificate signed by base's client CA. Traefik verifies it
with the TLSOption `core-mtls` against the Secret `client-ca` in `traefik-system`.
Base creates the CA and the Secret with every `issuer.type`. Server certificates come from `public-issuer`.

Core's ClusterIssuer `core-client-issuer` signs with that CA, from the Secret `client-root-secret`
in `cert-manager`. It adds core's OCSP URL to each certificate that it signs.

The IngressRoute `core-api-mtls` applies the middlewares in this order:

1. `strip-identity-headers` removes identity headers that the client sends.
2. `pass-client-cert` sets `X-Forwarded-Tls-Client-Cert` to the verified chain.
3. `hsts` sets HSTS.

The API reads the URI SAN from the leaf certificate and finds the User with that name.
The API accepts the certificate only if its serial and fingerprint are in the accepted credentials,
inside the validity window, and the User is not revoked. Otherwise the API returns `401`.
`<domain>` does not ask for a client certificate. Enrollment browsers do not see a certificate prompt.

The API trusts `X-Forwarded-Tls-Client-Cert` only because Traefik sets it after the TLS handshake.
The Linkerd policy in `manifests/api/server.yaml` lets only Traefik's ServiceAccount call `core-api`.
Other callers get `403`. The kubelet probes `/healthz` and `/readyz` stay allowed.
`kubectl port-forward` does not go through the policy. It needs cluster RBAC, so use it only for development.

## OCSP

`https://<domain>/api/v3/certificates/ocsp` is an OCSP responder (RFC 6960, RFC 5019) for base's client CA.
It needs no authentication.
Send the DER request in a `POST` body, or as URL-encoded base64 after the path in a `GET`.

The responder gives these answers:

| Answer             | When                                                                                                                          |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------- |
| `good`             | The serial is in the accepted credentials of a User that is not revoked, inside its validity window.                          |
| `good`             | The serial is the serial of the responder certificate.                                                                        |
| `revoked`          | Any other serial of the client CA.                                                                                            |
| `unauthorized`     | The request is for a different CA, or its hash algorithm is not SHA-1 or SHA-256.                                             |
| `malformedRequest` | The request is empty, larger than 10000 bytes, not valid, for more than one certificate, or has a nonce longer than 32 bytes. |
| `internalError`    | The User list or the responder certificate is not available.                                                                  |

The responder does not answer `unknown`. Revocation removes the accepted credential, so a revoked
serial and a serial that was never issued look the same. Both get the RFC 6960 form for a
certificate that was not issued: `revocationTime` 1970-01-01, reason `certificateHold`, and the
extended revoke extension.

A response is valid for 10 minutes. A response without a nonce has cache headers for that time.
A response with a nonce has `Cache-Control: no-store`.

The responder signs with a delegated responder certificate, not with the CA key.
The Certificate `core-api-ocsp` in `opendefence-system` gets it from `core-client-issuer` with the
`ocsp signing` usage. cert-manager renews it, and the API reads the new files on the next request.

Each certificate from `core-client-issuer` contains this URL in its Authority Information Access
extension. Consumers find the responder from the certificate.
Configure each consumer to deny the connection when the OCSP check fails or gives no answer,
for example Keycloak `x509-cert-auth.ocsp-fail-open: "false"`.
The API does not use OCSP. It checks the accepted credentials directly.

## Approval

Only core approves a CertificateRequest for `core-client-issuer`.
Base's cert-manager approves requests only for base's own ClusterIssuers and for namespaced Issuers.
The package component `approval` stops the deployment on a base that approves for every ClusterIssuer.
The controller also approves the CertificateRequest of the OCSP responder certificate `core-api-ocsp`.

`approvedAt` authorizes the first certificate.
`certificateApprovedAt` authorizes exactly one renewal. It must be later than the consumed approval.
Each approval approves one CertificateRequest. After that, the API refuses CSRs until a fresh approval.
A User has at most one CertificateRequest that waits for approval. The API refuses a second CSR.
A fresh `certificateApprovedAt` withdraws the current certificate at once.
Revoking a User withdraws the certificate. It also deletes the CertificateRequest of the consumed approval and the one that waits.
The Secrets stay.
A CertificateRequest has no owner. Only its name and the label `platform.opendefence.fi/user` link it to the User.
The CertificateRequest of a deleted User stays. The controller never approves a CertificateRequest that is older than its User.
Approval is permanent: the admission webhook refuses an update that removes or changes `approvedAt`.

## Status

The `CertificateReady` condition reason associated with a `User` shows progress:

| Status                       | Meaning                                                             |
| ---------------------------- | ------------------------------------------------------------------- |
| `AwaitingRequest`            | No CertificateRequest waits. The controller waits for a CSR.        |
| `PendingApproval`            | A CertificateRequest waits for the approval of the User.            |
| `Revoked`                    | The User is revoked.                                                |
| `InvalidRequest`             | The stored CSR is not valid. The message tells why. Send a new CSR. |
| `Issuing`                    | The request is approved. cert-manager has not signed it yet.        |
| `Issued`                     | The certificate is verified and accepted.                           |
| `InvalidCertificate`         | The signed certificate failed verification.                         |
| `CertificateOutsideValidity` | The certificate is expired or not yet valid.                        |
| `FreshApprovalRequired`      | The approval is consumed and its CertificateRequest is missing.     |

## Identity

The name of the User resource identifies the User (ADR 0002). The certificate does not contain the UID.
The URI SAN is `urn:opendefence:user:<User name>`. Integrations use it as the identity.
The CN is `<CORE_INSTANCE>#<User name>`, for example `local-dev#user-x7k2p`. The CN is only a label.
Callsign changes keep the certificate. The client keeps its user certificate on the device.
A restore gives the User a new UID, but the name stays.
The controller builds the list of certificates again from the stored Secrets.
Whether the instance accepts an old certificate after a restore is not decided yet.

The CN must have at most 64 characters. `CORE_INSTANCE` thus has at most 53 characters.
The admission webhook rejects a User name that makes the CN longer.

## Certificate records

Each user certificate has a name: the User name and an index, for example `matt-0` and `matt-1`. The index starts at 0.
The CertificateRequest and the Secret of the certificate have that name.
The controller does not delete them after a renewal.
The next index is the highest index of the Secrets and the CertificateRequests of the User, plus 1.

After cert-manager issues the certificate, the controller writes the Secret in `opendefence-client-certs`.
The Secret has the type `Opaque`, the label `platform.opendefence.fi/user: <User name>`, and the key `tls.crt`.
`tls.crt` contains only the certificate PEM. The Secret has no private key and no owner. It is immutable.

`status.certificates` of the User lists all the certificates of the User: `name`, `serial`, `notBefore`, and `notAfter`.
The list also contains the withdrawn certificates.
The controller builds the list from the Secrets with the label of the User.
A restore drops the status, and the controller then builds the list again from the Secrets.
The OCSP responder and the API do not use the list to accept a certificate.

## Accepted credentials

The controller sets `platform.opendefence.fi/accepted-credentials` on the User to `{"version":1,"accepted":[...]}`.
Each record has `fingerprintSha256` (SHA-256 of the leaf DER), `serial` (lowercase hex),
`issuerId` (`sha256:` and SHA-256 of the CA public key SPKI), `notBefore`, and `notAfter` (RFC 3339).
Integrations accept only a certificate with a listed fingerprint, inside its validity window.
Integrations remove access when the record is removed. A missing or malformed record grants no access.
`platform.opendefence.fi/certificate-approval` records the consumed approval.

## Settings

The default duration is `2880h` (120 days). Override it in a Kustomize overlay:

```yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - ../../manifests/controller
configMapGenerator:
  - name: core-controller-config
    namespace: opendefence-system
    behavior: merge
    literals:
      - CORE_CONTROLLER_USER_CERTIFICATE_DURATION=2880h
```
