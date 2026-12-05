# Core ACME signer handoff for unmanaged iOS

This is an implementation handoff. An iPhone that has no MDM can obtain a core client identity by installing an Apple ACME configuration profile. Core supplies the ACME service. cert-manager signs the leaf with the existing User issuer. Android continues to submit a device CSR directly. See the [device lifecycle](device-lifecycle.md) and [iPhone handoff](ios-profile.md).

## Start one order

1. Admit the person through the existing invite flow, or start **Add device** for an existing User. Allocate a pending device enrollment. Give the claimant a short-lived credential scoped to this enrollment. Approval of the person alone cannot authorize issuance.
2. Serve the profile over authenticated HTTPS to that claimant. Give it a random, short-lived Apple `ClientIdentifier` scoped to this User UID, device ID and initial issuance. Treat it as a bearer credential until the first order binds it. Keep it out of access logs, URLs and audit events. A replacement cancels an unclaimed handoff.
3. Publish a directory such as `https://<bootstrap-host>/api/v3/acme/directory` with OS-trusted TLS before client authentication. Use a configured public origin to form all ACME URLs. Support directory, nonce, account, order, authorization, challenge, finalize, order polling and certificate retrieval for the Apple flow. Return ACME problem documents, replay nonces, Location and Retry-After where applicable.
4. Verify the JWS signature, protected URL, account key and one-use nonce. Enforce account ownership on reads (POST-as-GET) and writes. Limit body sizes and unauthenticated account and order creation. Accept only the authorized permanent-identifier. Bind the first order atomically to one account and the enrollment. Resume the same order on retry.
5. Offer Apple's device-attest-01 challenge. With attestation required, validate the Apple chain, challenge freshness and attested key against the final CSR. Fail closed if evidence is missing or invalid. If deployment policy accepts the prototype's unattested mode, record that decision. Its evidence is possession of the handoff and account key.

```mermaid
sequenceDiagram
    participant I as iOS ACME client
    participant C as Core ACME service
    actor A as Admin
    participant CA as cert-manager
    I->>C: Open an order with the profile identifier and signed account request
    C-->>I: Return the order and device-attest-01 challenge
    I->>C: Answer challenge under deployment attestation policy
    I->>C: Finalize with signed device CSR
    C->>C: Verify identity and key, then pin the DER CSR digest
    A->>C: Approve this enrollment and CSR digest
    C->>C: Recheck live approval and reserve the counter once
    C->>CA: Submit numbered CertificateRequest
    CA-->>C: Return signed leaf and chain
    C->>C: Verify issued leaf before publishing
    I->>C: Poll order and fetch certificate as owning account
    C-->>I: Return PEM chain
```

## Finalize through the core issuer

Validate the signed DER CSR and record its SHA-256 digest before requesting human approval. Show the verification code for this request in the enrollment UI. An admin approves this device and exact digest. Keep the order processing while review or signing is pending. Return the same order to the same account on a retry. Refuse a different CSR for a bound order. Configure the profile, nonce, order and approval deadlines.

Use the User-derived certificate common name and identity URI described in the [core certificate contract](README.md). Configure the profile to request those values. The existing direct-CSR validator expects exactly one URI SAN. Verify the actual Apple CSR on hardware and support only the additional Apple permanent identifier required for this order. Reject foreign identifiers, alternate subjects and CA privileges. Verify that the returned leaf has the expected public key, client identity, issuer and client-auth usage before publishing its PEM chain.

Recheck the live User, enrollment, approval and expiry. Reserve the counter once through the device lifecycle. Create the numbered CertificateRequest in the client certificate namespace. Persist the account, order, CSR digest and reservation association across replicas and restarts. A lost response must lead to the same request and certificate. Keep bootstrap secrets and pending ACME state in protected core storage. Expire them after their configured lifetime. Core never receives the iPhone's private key.

Keep revocation and OCSP under core's existing ownership. An ACME account cannot start a rollover by itself. Require the device's active core leaf and apply the configured replacement CSR approval policy. Confirm possession of the pending leaf before retiring the previous core certificate.

## Implementation checks

Race two accounts for one identifier. Replay a nonce. Try another account's order. Replace a CSR after approval. Revoke the User while signing. Restart after the counter reservation and after issuance. Verify one CertificateRequest, one eligible leaf and no release after revocation. Test both attestation settings and order expiry while approval is pending. Measure how long the target iOS version polls during manual review and test recovery after it stops.

The prototype demonstrates the profile handoff, ES256 account binding and retryable orders with attestation disabled. Its direct CA signing and approval before CSR arrival need adaptation to core. [Prototype PR](https://github.com/pvarki/python-rasenmaeher-api/pull/200) · [ACME protocol](https://www.rfc-editor.org/rfc/rfc8555.html) · [Apple ACME payload](https://developer.apple.com/documentation/devicemanagement/acmecertificate) · [Apple attestation validation](https://developer.apple.com/documentation/devicemanagement/validating-a-managed-device-attestation-attestation)
