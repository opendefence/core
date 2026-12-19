# The client holds the private key

The client of a User makes the key pair of a user certificate and sends only a signing request. Core never holds the private key of a User.

Core creates a cert-manager `CertificateRequest` for each signing request that it receives. This `CertificateRequest` is not approved at first. An admin must approve each user certificate. Core then approves the `CertificateRequest`, and the cert-manager issuer signs it. For the first user certificate, the approval of the User is that approval.

By default, cert-manager approves each `CertificateRequest` automatically. Base must turn off this automatic approval for the user certificates, so that only core approves them.

A person who starts enrollment again becomes a different User. A pending User thus has at most one `CertificateRequest`.

A User can have more than one user certificate. Each `CertificateRequest` has the name of its User and an index, for example `user-4269-1` (ADR 0012). Only this name links it to the User. It has no owner reference, because an owner reference holds the UID, and a restore changes the UID.

These rules apply only to the user certificates that core issues. An Integration manages its own certificates (ADR 0013).

A user certificate can be renewed. Not decided: the renewal process.
