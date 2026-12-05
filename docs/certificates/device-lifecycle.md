# Certificate lifecycle for device enrollments

This document defines the target behavior. The CloudCoil schemas define the storage contract.
The existing certificate endpoints and controllers still implement the [single-certificate flow](README.md).

## Identity and issuance

One User represents a person. The User owns the callsign, roles and group memberships.
Each device has a separate enrollment under that User. Core assigns the enrollment ID.
Bind enrollment and recovery to the immutable User UID and the device ID.
Authorize a new enrollment before issuing credentials. Give each device its own keypair.
Two copies of the same PFX identify the same enrollment.

Store enrollments in `User.spec.enrollments`. Each enrollment has its own CSR, approval and revocation time.
Keep the existing fields readable during migration. Assign the existing verified unnumbered request
to the first enrollment as counter zero. Preserve existing client access during this transition.

Core issues one cert-manager CertificateRequest per approved issuance. Name it
`<user_id>-<counter>`, using the immutable User resource name. Allocate counters across all devices of
that User. Reserve the next counter and the device's pending issuance together with a guarded update.
Record the consumed approval so a retry uses the reservation exactly once. Never reuse a deleted counter.
Bind each request and any key Secret to the User UID, enrollment and issuance.
Keep private keys in protected storage. Store only references and public metadata in the CRDs.

## Add a device to an existing User

1. The authenticated person selects **Add device**, or an admin starts enrollment on their behalf.
   Core checks that the User is active and creates a pending entry with a fresh device ID.
   It returns a short-lived, single-use enrollment code as text or a QR code.
2. The new device redeems the code and submits its signed CSR. For a core-held key, core prepares the
   key and CSR for this issuance. Validate the CSR and bind the claim to the User UID, device ID and exact
   request. Consume the code atomically with the claim. Give the claimant a token scoped to polling and
   first download for this enrollment. Store only code digests, expiry and consumption state in protected
   core storage. Configure enrollment code and token lifetimes through deployment settings.
3. The device displays a short verification code for the claimed request. The admin opens the pending
   enrollment, checks the person, device, request time and verification code, then approves it.
   Core writes one `enrollmentApproval` record with `approvedAt`, `approvedByUid` and `csrSha256`.
   Compute the digest over the DER CSR. Only the admin approval path can write this record.
4. Before first issuance, core checks that the User and device are active and the CSR matches the
   approved digest. A changed initial request needs fresh review. Consume the approval once when
   reserving the first counter. First download then uses the device-scoped token and the format rules below.

```mermaid
sequenceDiagram
    actor Admin
    participant Core
    participant Device as New device
    participant CA as Core issuer
    Admin->>Core: Start Add device for an active User
    Core-->>Admin: Return a single-use enrollment code
    Admin-->>Device: Provide the code
    Device->>Core: Redeem code with signed CSR
    Core->>Core: Bind User UID, device ID and CSR digest to the claim
    Core-->>Device: Return device-scoped token and verification code
    Admin->>Core: Verify the device and approve this CSR digest
    Core->>Core: Recheck approval and reserve the User counter once
    Core->>CA: Submit the numbered CertificateRequest
    Device->>Core: Request first download with device token
    Core-->>Device: Return the eligible credential once ready
```

Approval of the person or of another device never admits a new enrollment. Deployment policy controls approval of subsequent core rollovers. A recovery code permits one download from an existing
enrollment. Give enrollment and recovery codes distinct purposes and reject cross-use.

For a managed device, an authorized inventory assignment can pre-approve one initial issuance.
Use the [MDM inventory flow](mdm-inventory.md) to bind that decision to the first device CSR.

## Core rollover policy

The device authenticates with its active core certificate and submits a signed replacement CSR for its
own enrollment. Check the User, device and current certificate on every request.
Set `rolloverApprovalRequired` in the deployment values (environment: `CORE_ROLLOVER_APPROVAL_REQUIRED`).
The default is true. An admin can check the person, device and verification code in person before
approving. Record the decision under that enrollment's `rolloverApproval` with the admin UID, time and
SHA-256 digest of the DER CSR. Only the admin approval path can write it. Set `rolloverApprovalTtlSeconds`
(environment: `CORE_ROLLOVER_APPROVAL_TTL_SECONDS`) to control its lifetime. The proposed default is 900 seconds.

Before reserving a counter, verify the decision matches the device and exact CSR and is unexpired and
unused. Consume it atomically with the reservation. A changed CSR needs fresh review. Until issuance,
download and recovery can serve only an already eligible certificate. With approval disabled, authorize
the validated device request directly and reserve its counter once. First-device admission remains mandatory
under either setting. Confirmation of installation is a separate step.

## Independent rollover

Each device has one current certificate per issuer. During a configurable overlap, its current and
pending certificates can both authenticate. Downloading a replacement does not confirm installation.

| Issuer | Confirmation                                                                                                                                                                                               | Retirement                                                                                                                 |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Core   | The user confirms through the enrollment UI, or a native helper calls the confirmation endpoint. Bind confirmation to proof of possession of the pending core credential, for example mTLS with that leaf. | Core promotes the pending counter and withdraws and deletes the previous core request for this device.                     |
| TAK    | The device downloads and imports its new TAK client ZIP. TAK observes a successful authenticated connection with the pending TAK fingerprint.                                                              | TAK promotes that certificate and withdraws and deletes its previous credential for this device. No extra click is needed. |

TAK authenticates each client ZIP download with the currently active core leaf for the same User UID and
device ID. Reject a pending, retired, expired or revoked core credential. On first download, reserve the
core fingerprint atomically in durable TAK issuance state, then issue one TAK certificate. Concurrent
downloads and retries resume the same reservation and return the same eligible issuance with the same expiry.
Keep the reservation while that core leaf can authorize downloads, even after the TAK certificate expires
or is withdrawn. A spent reservation with no eligible TAK certificate requires a new active core leaf.

TAK records `authorizingCoreFingerprintSha256` in its accepted credential entry. This identifies the
authorization at issuance. TAK still determines subsequent validity and controls the wipe window.
Activating a new core leaf or downloading the ZIP leaves the previous TAK certificate usable until TAK
observes the authenticated connection with the exact pending leaf or the old certificate otherwise expires
or is revoked. TAK uses the core issuance decision without a second admin review.

```mermaid
sequenceDiagram
    participant D as Enrolled device
    participant C as Core
    actor A as Admin
    participant T as TAK integration
    D->>C: Present active core leaf and replacement CSR
    opt Core rollover approval required
        A->>C: Approve this device and exact CSR digest
    end
    C-->>D: Issue pending core leaf
    D->>C: Confirm possession of pending leaf
    C->>C: Promote it and retire the previous core leaf for this device
    D->>T: Download ZIP with the new active core leaf
    T->>T: Reserve its fingerprint once or reuse its eligible issuance
    T-->>D: Return ZIP with the pending TAK certificate
    Note over D,T: The previous TAK certificate still works during overlap.
    D->>T: Connect successfully with the pending TAK leaf
    T->>T: Promote it and retire the previous TAK leaf for this device
```

Match confirmation to the exact User UID, enrollment, issuer and pending issuance.
Use a guarded update so retries are harmless and delayed confirmations cannot retire a later credential.
If the overlap expires, withdraw the unconfirmed replacement and keep the current certificate until
its own expiry or revocation. A phone can finish core rollover while its TAK rollover is pending.
Neither event changes the tablet. The [native helper prototype](https://github.com/pvarki/native_mobile_app_test)
illustrates device-local key handling.

## Download and recovery

For enrollment and recovery downloads, select the highest numeric **eligible core counter on the selected device**.
Check the live request, ownership, approval, certificate validity and current or pending state.
Serve the previous eligible certificate while issuance is incomplete. If none qualifies, return the existing
certificate-unavailable response. Keep the existing PEM endpoint compatible.

If core holds the matching private key, return a password-protected PFX with the leaf, chain and key.
Use the User's callsign at download time for both first download and recovery. If a recorded core-held key
is missing or does not match, fail before consuming a recovery grant. For client-held keys return the PEM chain.
A lost client-held key requires a new CSR.

An admin can grant one download to an active enrollment. Bind the code to its User UID and device ID.
Generate a high-entropy code, return it once and store only its digest and expiry in protected core state.
Keep the plaintext out of URLs, logs and annotations. Allow one outstanding code per enrollment.
A replacement invalidates the previous grant. At redemption, check expiry and revocation and resolve the
latest eligible credential again. Prepare the payload, then atomically consume the grant before sending it.
Concurrent redemption must yield at most one download. An admin can replace a grant after a lost response.
The proposed initial lifetime is 15 minutes.

```mermaid
flowchart TD
    Code["Present a recovery code"] --> Grant{"Valid unused grant for an active User and device?"}
    Grant -->|No| Deny["Deny download"]
    Grant -->|Yes| Leaf{"Eligible leaf for this device?"}
    Leaf -->|No| Wait["Report certificate unavailable"]
    Leaf -->|Yes| Key{"Who holds the private key?"}
    Key -->|Device| Chain["Prepare PEM chain"]
    Key -->|Core| Match{"Stored key matches leaf?"}
    Match -->|No| Fail["Fail and leave grant unspent"]
    Match -->|Yes| Pfx["Prepare PFX with current callsign as password"]
    Pfx --> Consume{"Atomically consume grant?"}
    Chain --> Consume
    Consume -->|Yes| Send["Send prepared download"]
    Consume -->|No| Deny
```

## Revocation and integration ownership

Deleting a certificate resource revokes that issuance. Device revocation withdraws both current and
pending core credentials for that enrollment. Whole-User revocation immediately denies all core credentials,
downloads and recovery grants. Core reconciles deletion of all owned certificate requests and associated
key material, including legacy and pending issuances. Retry cleanup after partial failures.

Each integration runs its own namespaced issuer under the deployment root, on a separate branch from the
User CA. It owns its certificate resources and its entries in `Integration.status.acceptedCredentials`.
Each entry identifies the person, device, leaf fingerprint, rollover phase and immutable request reference.
Resolve the request only in the integration's own namespace. Preserve these entries when core updates health.
User fingerprint annotations are a derived view for consumers such as TAKServer to map certificates to
callsigns and groups. Never use annotations as evidence of validity.

Integrations disconnect existing sessions. Without a wipe feature, withdraw credentials, delete resources and
disconnect immediately on revocation. With remote wipe, retain only the access needed for delivery.
On confirmed delivery, withdraw credentials, delete resources and disconnect. Each integration sets its
own configurable deadline and handles offline devices. A still-accepted integration credential can remain
valid through User revocation or deletion while the integration completes its wipe.

## OCSP and TLS

Core signs every OCSP response. Each integration issuer can delegate OCSP signing to a core-controlled
responder key. The integration keeps its CA key. Identify an issuer by the OCSP issuer hashes and look up
the serial within that issuer. Verify the leaf fingerprint against the live public certificate. For core
certificates also check User and enrollment validity. For integration certificates require both the owning
integration's acceptance entry and its live verified resource. Reject an absent credential for a known
issuer. A source outage produces a responder error. An unrelated issuer cannot attest to the same serial.
See [RFC 6960](https://www.rfc-editor.org/rfc/rfc6960).

Prefer rejection at TLS negotiation before the API receives a request. Require a fresh GOOD verdict.
Start evaluation with response caching disabled and 30-second signed validity. Target rejection on new
connections within 60 seconds of authoritative withdrawal. Bound any cache by its configured limit
and the signed nextUpdate. Verify full and resumed handshakes, clock tolerance, load and fail-closed
behavior on the actual TLS listener. Application checks provide a second line of enforcement.

Expose all timeouts and lifetimes through environment or equivalent deployment settings. Include certificate
and delegation lifetimes, rollover overlap, grant expiry, OCSP validity, cache duration, lookup timeout and
each integration's wipe deadline. The timing values above are evaluation defaults.

## Acceptance checks for implementation

- Enroll a tablet for an existing phone user. Race two claims of the same code. Verify that only the claimed
  CSR can be approved and issued. Try a recovery code at enrollment and an enrollment code at recovery.
- Exercise both core policy settings. Refuse mismatched, expired and replayed decisions. Race two TAK ZIP
  downloads for one active core leaf. Verify one TAK issuance, fixed expiry and refusal after withdrawal.
- Rotate the phone's TAK certificate while the phone's core and tablet's credentials remain usable.
  Then confirm core rollover twice and deliver a stale confirmation for a previous issuance.
- Race counter reservations and recovery redemptions. Test a pending timeout and deletion of the latest
  request. Recover the selected device after a callsign change and verify the PFX key matches its leaf.
- Revoke a person with multiple devices. Verify core cleanup, independent wipe delivery and subsequent
  withdrawal of the integration certificate. Leave stale annotations in place during the test.
- Use equal serials under different issuers. Test deletion, status withdrawal and source outage.
  Measure the last successful TLS handshake after revocation and check that rejected traffic never reaches the API.
