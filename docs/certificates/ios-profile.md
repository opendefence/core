# Unmanaged iPhone enrollment handoff

The enrollment app or browser guides the person through a manual profile installation. iOS creates the key and submits the CSR. Use the [signer handoff](acme-signer.md) for the service and approval sequence.

1. Open the trusted deployment URL. Start enrollment with an invite or claim a new device enrollment for an existing User. Keep the scoped continuation credential in protected storage. Use it to resume the same request after returning from Settings.
2. Offer the configuration profile through the supported iOS profile download flow. Use HTTPS, the Apple configuration profile content type and a no-store response. A signed profile lets the user inspect its publisher. Include a display name that identifies the deployment and stable payload UUIDs for the issued profile. Supply core's directory URL, order-specific client identifier, expected subject and SAN, and client-auth usage in the ACME payload. Request a hardware-bound P-256 key on supported devices.
3. Ask the person to open **Settings**, select the downloaded profile, check the publisher and install it. Provide a way back to enrollment. If the download expires before installation, resume the authorized enrollment and obtain a fresh handoff if required. Show the pending review or issuance state. A completed download alone does not mean the certificate was issued. [Apple profile installation](https://support.apple.com/en-gb/102400)
4. Open the intended mTLS endpoint. Verify the User UID, device ID and presented leaf at core. Verify the actual consumer on a physical iPhone, including Safari or the app's web view as appropriate. A profile identity can have a different access scope from an app-private identity. Record which consumers succeed before offering them as supported options.
5. During rollover, retain the previous working identity through installation. Confirm using the pending core leaf. Test profile replacement on the supported iOS versions before depending on overlap. A lost device key requires a new enrollment or authorized replacement. Recovery can return the public chain only.

```mermaid
flowchart TD
    Start["Claim enrollment and download the profile"] --> Settings["Open Settings and check publisher"]
    Settings --> Installed{"Install before profile expires?"}
    Installed -->|Expired| Resume["Resume enrollment and refresh handoff if required"]
    Resume --> Settings
    Installed -->|Cancelled| Pause["Leave enrollment incomplete"]
    Installed -->|Yes| CSR["iOS generates the key and submits the CSR"]
    CSR --> Review["Wait for device CSR approval and issuance"]
    Review --> Test["Open the intended mTLS endpoint"]
    Test --> Seen{"Core sees the expected device leaf?"}
    Seen -->|Yes| Done["Confirm access for this client"]
    Seen -->|No| Inspect["Check client identity access and retry"]
```

Test with a clean phone that has no MDM. Include cancellation in Settings, profile expiry, a second device for the same person, an interrupted request, and app restart. Check the observed leaf on the server after each successful installation. Keep screenshots, logs and examples free of live handoff values. [Apple ACME settings](https://support.apple.com/guide/deployment/depb95c66a07/web) · [Native helper prototype](https://github.com/pvarki/native_mobile_app_test)
