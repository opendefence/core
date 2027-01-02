# User certificates

![CSR flow](csr_flow_visualization.drawio.svg)

Each user certificate needs the approval of an admin. A User can have more than one.
The client generates the key pair, and the server never holds a private key.

## Flow

1. `POST /api/v3/enrollment` redeems an invite and returns a JWT, `certificateCommonName`, and `certificateUri`.
2. The client sends a CSR for that identity with `POST /api/v3/certificates/csr`.
3. The API creates a CertificateRequest in `opendefence-client-certs` and returns its `name`.
   The name is `<User name>-<index>`, for example `user-0042-0`.
   The CertificateRequest is not approved, so cert-manager does not sign it.
4. An admin checks the approval code and sets `approvedAt`.
5. The controller sets the `Approved` condition of the CertificateRequest.
   cert-manager signs it with `core-client-issuer`.
   The controller then writes the certificate to a Secret with the same name.
6. `GET /api/v3/certificates/{name}/chain.pem` returns the leaf certificate and the CA.
7. `GET https://app.<domain>/api/v3/users/me` with the user certificate returns the caller.

A client that can store the private key safely sends the CSR before the approval. Other clients, such as the web UI, send it after.
The controller then approves the CertificateRequest at once.

## API

| Route                                       | Status code | Meaning                                       |
| ------------------------------------------- | ----------- | --------------------------------------------- |
| `POST /api/v3/certificates/csr`             | `202`       | CertificateRequest created, not signed yet    |
|                                             | `400`       | Invalid CSR                                   |
|                                             | `401`       | No valid JWT                                  |
|                                             | `403`       | Revoked                                       |
|                                             | `409`       | Another CSR was sent at the same time (retry) |
| `GET /api/v3/certificates/{name}/chain.pem` | `200`       | PEM chain                                     |
|                                             | `401`       | No valid JWT                                  |
|                                             | `404`       | CSR rejected or replaced                      |
|                                             | `409`       | Not ready                                     |
| `POST /api/v3/certificates/ocsp`            | `200`       | DER OCSP response                             |
| `GET /api/v3/certificates/ocsp/...`         | `200`       | DER OCSP response                             |

The body is `{"csr": "<PEM>"}`. A valid CSR has an ECDSA P-256 key, a valid signature, a subject with only a CN,
and one extension: a subjectAltName with the URI `<certificateUri>`.
The CN is a label that the client chooses. It has 1 to 64 printable characters.
The default is `certificateCommonName`.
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
The Certificate `core-api-ocsp` in `opendefence-system` gets it from base's `client-ocsp-issuer` with the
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
cert-manager approves the OCSP responder certificate `core-api-ocsp` automatically.

The `Approved` condition of a CertificateRequest is the approval of that certificate.
`approvedAt` approves only the first certificate of the User. The controller then sets `Approved`.
Each later certificate needs its own approval with `POST /api/v3/certificates/{name}/approve`.
`POST /api/v3/certificates/csr` returns the name of the certificate and an approval code. The new device shows the code, and an admin sends it with the approval.
Each CertificateRequest has its own code, so an admin cannot approve the request of a different device by mistake.
Core accepts each approved and valid certificate of the User. A new certificate does not withdraw an old one.
A User has at most one CertificateRequest that waits for approval. A new CSR replaces it.
`POST /api/v3/certificates/{name}/withdraw` deletes the CertificateRequest, and the controller then withdraws the certificate.
A User can withdraw their own certificates, and an admin those of any User. The API refuses the certificate that the caller is logged in with.
A client that caches the OCSP answer can accept a withdrawn certificate for 10 more minutes.
Revoking a User withdraws all the certificates and deletes all the CertificateRequests of the User.
The Secrets stay.
A CertificateRequest has no owner. Only its name and the label `platform.opendefence.fi/user` link it to the User.
The CertificateRequest of a deleted User stays. The controller never approves a CertificateRequest that is older than its User.
Approval is permanent: the admission webhook refuses an update that removes or changes `approvedAt`.

## Status

The reason of the `CertificateReady` condition of a User shows the state of the newest certificate:

| Status               | Meaning                                                            |
| -------------------- | ------------------------------------------------------------------ |
| `AwaitingRequest`    | No CertificateRequest exists. The controller waits for a CSR.      |
| `PendingApproval`    | The CertificateRequest waits for approval.                         |
| `Revoked`            | The User is revoked.                                               |
| `Issuing`            | The request is approved. cert-manager has not signed it yet.       |
| `Issued`             | The certificate is verified and accepted.                          |
| `InvalidCertificate` | The signed certificate failed verification. The message tells why. |
| `Expired`            | The certificate is expired or not yet valid.                       |

## Identity

The name of the User resource identifies the User. The certificate does not contain the UID.
The URI SAN is `urn:opendefence:user:<User name>`. Integrations use it as the identity.
The CN is only a label. The default is `<CORE_INSTANCE>#<User name>`, for example `local-dev#user-0042`.
Callsign changes keep the certificate. The client keeps its user certificate on the device.
A restore gives the User a new UID, but the name stays.
The controller builds the list of certificates again from the stored Secrets.
Whether the instance accepts an old certificate after a restore is not decided yet.

The default CN must have at most 64 characters. `CORE_INSTANCE` thus has at most 53 characters.
The admission webhook rejects a new User whose name is not `user-` and 4 digits.

## Certificate records

Each user certificate has a name: the User name and an index, for example `user-0042-0` and `user-0042-1`. The index starts at 0.
The CertificateRequest and the Secret of the certificate have that name.
The controller does not delete them after a renewal.
The next index is the highest index of the Secrets and the CertificateRequests of the User, plus 1.

After cert-manager issues the certificate, the controller writes the Secret in `opendefence-client-certs`.
The Secret has the type `Opaque`, the label `platform.opendefence.fi/user: <User name>`, and the key `tls.crt`.
`tls.crt` contains only the certificate PEM. The Secret has no private key and no owner. It is immutable.

`status.certificates` of the User lists all the certificates of the User: `name`, `label`, `state`, `serial`, `fingerprint`, `issuer`, `notBefore`, and `notAfter`.
A certificate that is not issued yet has only the `name`, the `label`, and the `state`. The list also contains the withdrawn certificates.
The `state` is `PendingApproval`, `Issuing`, `Issued`, `InvalidCertificate`, `Expired`, or `Withdrawn`.
The controller builds the list from the CertificateRequests and the Secrets with the label of the User.
A restore drops the status, and the controller then builds the list again.
The OCSP responder and the API do not use the list to accept a certificate.

## Accepted credentials

The controller sets `platform.opendefence.fi/accepted-credentials` on the User to `{"version":1,"accepted":[...]}`.
Each record has `fingerprintSha256` (SHA-256 of the leaf DER), `serial` (lowercase hex),
`issuerId` (`sha256:` and SHA-256 of the CA public key SPKI), `notBefore`, and `notAfter` (RFC 3339).
Integrations accept only a certificate with a listed fingerprint, inside its validity window.
Integrations remove access when the record is removed. A missing or malformed record grants no access.

## Settings

The default duration is `2880h` (120 days). `CORE_API_USER_CERTIFICATE_DURATION` of the API changes it.
