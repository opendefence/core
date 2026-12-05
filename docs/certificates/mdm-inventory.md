# Managed device enrollment and inventory transfer

This is the proposed vendor contract. Fleet is the reference implementation target. Bittium SafeMove EMM is the next target. Android is the first platform to test. Both platforms use one User per person and one enrollment per assigned device. Core owns the assignment, user authorization, signer and OCSP. The EMM owns its inventory and delivery to the selected device.

## Import assignments

Give each adapter a scoped service identity. Map that identity to a stable inventory source in core. Authorize the roles and groups it can request. Keep the source mapping stable when the credential rotates. Reject requests outside its scope. The adapter sends one idempotent request per assignment over authenticated HTTPS. A CSV import uses the same API.

```http
PUT /api/v3/inventory/assignments/issue-0042
Content-Type: application/json

{"externalDeviceId":"1842","callsign":"KILO_7","platform":"android","groups":["field"],"roles":[]}
```

The proposed key is the pair of authenticated source ID and external assignment ID. An external device ID identifies a device within that source. An assignment ID identifies one issue of that device to one person. Use a deterministic Kubernetes name derived from the pair with unambiguous encoding. Two devices assigned to KILO_7 have two assignment IDs. A device issued to a different person gets a fresh assignment ID.

1. Preview the import. Check callsigns with core's existing syntax and case-insensitive lookup. Resolve group and role names. Show new people, devices and grant conflicts. Require explicit review of proposed membership changes to an existing User. Never replace User memberships from an inventory snapshot.
2. On apply, create or resolve the User and pin its resource name and UID. Check User approval and revocation. A delegated pre-approval can admit a new User within the importer's scope. An existing pending or revoked identity requires an explicit admin decision. Store the requested callsign as an import-time snapshot. Allocate a stable core device ID for this assignment.
3. Persist an immutable InventoryAssignment spec. Record the authenticated pre-approver and use metadata.creationTimestamp as the pre-approval time. Associate the pending User enrollment by assignment name and UID. Use guarded creation and reconciliation so partial writes or competing imports converge on one User and one enrollment. Enforce at most one open assignment per source and external device ID, including concurrent imports.
4. Return 201 for creation or 200 for an identical replay, with assignment ID, User UID, device ID and state. A changed identity or conflicting grants return 409. Normalize callsign case and group and role order before comparison. A replay after a callsign rename resolves the original assignment first. Never rebind it to a new User with the old callsign. A deleted User leaves the assignment spent.
5. Omission from an export has no effect. An authorized explicit withdrawal marks the assignment closed, invalidates the grant and revokes that device enrollment under the normal lifecycle. Retain the receipt even after User deletion. A new assignment requires explicit authorization.

```mermaid
sequenceDiagram
    participant M as EMM
    participant A as Inventory adapter
    participant C as Core
    participant D as Assigned Android device
    A->>M: Read selected devices
    A->>A: Join inventory to callsign and assignment ID
    A->>C: PUT assignment under authenticated source
    C-->>A: Return assignment and device ID
    A->>C: Request grant for pending assignment
    C-->>A: Return one-use secret once
    A->>M: Target managed app configuration to this device
    M-->>D: Deliver bootstrap URL and secret
    D->>C: Redeem grant with signed device CSR
    C->>C: Pin claimant and digest, retain receipt and delete spent grant
    C-->>D: Issue credential for the assigned device
    A->>C: Repeat identical inventory import
    C-->>A: Return existing assignment without a fresh secret
```

## CloudCoil storage contract

Core stores the assignment in the cluster-scoped `platform.opendefence.fi/v1alpha1` InventoryAssignment. Map the input groups and roles to `spec.assignedGroups` and `spec.assignedRoles`. The resource UID distinguishes this receipt from any later object with the same name. Store that name and UID in `User.spec.enrollments[].inventoryAssignmentRef`. Resolve references in both directions before issuing.

Only core writes `status.claimedAt`, `status.csrSha256` and `status.withdrawnAt`. Write each once using resource-version checks. A claim can precede the CSR in the Apple flow. Withdrawal is terminal at every phase. The claim time alone never authorizes signing. Grant disablement and expiry belong to the short-lived grant. Retain the assignment after deleting the grant. Restrict importer access to the core API so it cannot change the receipt or report status directly.

## Deliver the one-use grant

Use a separate authenticated operation, for example `POST /api/v3/inventory/assignments/{id}/grant`. Check the source, live User UID, device enrollment and open assignment. Generate one high-entropy secret with configurable expiry. Return the plaintext once. A repeated import or grant request must never mint an extra live code. Replace a lost, unclaimed grant only through an explicit operation. Keep plaintext out of URLs, inventory, logs, status and support exports.

Store the grant digest, expiry and enabled state in restricted core storage. An unclaimed grant allows zero or one remaining use. Zero disables it. One enables it until expiry. On redemption, atomically bind the grant to the claiming key or ACME handoff and persist a resumable claim. Pin the claimant before returning any continuation credential. On a lost response require fresh proof of the same key to resume. Copy the claim time into assignment status. Delete the spent grant after the receipt is durable. Reconcile interrupted cleanup. A race, a retry, an old export or a counter edit must never reactivate a spent grant. Validate the authoritative claim on each transition.

Ordinary invites keep the current total limit (useCount) and cumulative status.used. For an admin edit expressed as remaining uses, zero disables, a positive value sets the total to used plus remaining, and -1 preserves unlimited use. Apply the edit against the observed resource version. Retain exhausted ordinary invites to allow re-enabling them. Keep recovery codes and rollover approvals separate.

```mermaid
flowchart TD
    Grant["Unclaimed grant for one assignment"] --> State{"Enabled and unexpired?"}
    State -->|Disabled| Off["Block claim until enabled or expired"]
    State -->|Expired| Expired["Require explicit replacement for an open assignment"]
    State -->|Yes| Platform{"Managed device"}
    Platform -->|Android| CSR["App submits grant with its signed CSR"]
    Platform -->|iOS| Handoff["Provisioning service exchanges grant for ACME handoff"]
    Handoff --> MDM["MDM delivers identity asset to assigned device"]
    MDM --> Apple["iOS submits the CSR for the bound order"]
    Apple --> Bind["Verify assignment and pin the initial CSR digest"]
    CSR --> Bind
    Bind --> Issue["Reserve one issuance for this enrollment"]
```

## Issue the first certificate

- **Android.** Deliver the core bootstrap URL and the grant only to the assigned phone through managed app configuration. The app creates its keypair and submits its signed CSR using the Android enrollment flow. Validate it and bind the claim to its DER SHA-256 digest.
- **Managed iOS.** The provisioning service exchanges the grant for a short-lived, device-specific ACME handoff. Deliver the ACME credential asset through MDM. A compatible declarative MDM assigns it under AppManaged.AppConfig.Identities. On iOS 18.4 or later the managed app obtains the identity through ManagedAppIdentitiesProvider. Confirm the leaf with an actual mTLS request. A traditional InstallProfile command can deliver an ACME profile silently. Verify access from the intended client for each delivery mode. [Apple managed app configuration](https://developer.apple.com/documentation/devicemanagement/configuring-managed-apps-and-extensions) · [ManagedApp availability](https://developer.apple.com/videos/play/wwdc2025/203/) · [InstallProfile](https://developer.apple.com/documentation/devicemanagement/installprofilecommand)
- **Both platforms.** Before first issuance, record the exact accepted CSR digest on the assignment. Recheck the assignment UID, User UID, device ID, pre-approval, withdrawal and immutable CSR digest. Use the existing guarded counter reservation. Retries reuse it. Record managed pre-approval separately from an administrator's review of an actual CSR. Reject a substituted CSR. This decision covers one initial issuance. Apply the [device lifecycle](device-lifecycle.md) for rollover, recovery, TAK and revocation.

## Fleet reference and SafeMove handoff

The reference adapter will read an authorized, paginated Fleet host inventory and join each selected host to an explicit person-to-device assignment. Use Fleet's host ID within the configured source. Keep a separate assignment ID for each issue of that device. A hostname, serial number or Fleet label alone cannot authorize an enrollment. Start with this sanitized CSV if the source inventory has no callsigns. [Fleet REST API](https://fleetdm.com/docs/api/rest-api)

```csv
assignmentId,externalDeviceId,callsign,platform
issue-0042,1842,KILO_7,android
issue-0043,1843,KILO_7,android
```

Map each CSV row to the PUT above. Support dry run and apply. Report errors per row and retry transient failures with the same assignment ID. The adapter needs read access to selected inventory and a separate, narrowly scoped capability for secret delivery. Verify per-device delivery with the installed Fleet version. Fleet documents platform-specific restrictions on managed app variables. A global template must never contain a live per-device secret. [Fleet variables](https://fleetdm.com/guides/fleet-variables)

Publish the runnable adapter, sanitized inputs, request and response examples, and the results below for Bittium. SafeMove can push the same contract or export the same CSV. Verify its supported assignment identifier and secure delivery channel with Bittium. Its public product description lists Android and iOS management. [SafeMove EMM](https://www.bittium.com/defence-security/bittium-safemove-emm/)

| Reference test                                                     | Expected result                                                                               |
| ------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- |
| Apply both rows and enroll both Android phones                     | One User, two device IDs and two eligible core leaves                                         |
| Drop the first import or redemption response and retry             | Same assignment and enrollment, at most one live grant and one issuance                       |
| Race two different device keys for one grant                       | One claimant, no second certificate                                                           |
| Disable, enable, redeem and try to enable again                    | Disabled claim fails, enabled claim succeeds once, spent grant is absent                      |
| Replay the CSV after redemption or omit one row                    | No fresh grant and no implicit withdrawal                                                     |
| Change the callsign for issue-0042 or request an unauthorized role | Conflict or denied, no change to the original User                                            |
| Withdraw one assignment, then explicitly reassign its phone        | Old enrollment revoked, new assignment has a fresh identity binding, other phone stays active |
| Redeem the managed iOS handoff and open the managed app            | No Settings visit, core verifies the assigned leaf in mTLS                                    |

These routes and the adapter are implementation work. The CloudCoil schema defines the durable public receipt. Grant storage and the source of truth for certificate validity remain private to their respective owners.
