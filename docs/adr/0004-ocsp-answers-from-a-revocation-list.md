# OCSP answers from a revocation list

Core has the only OCSP responder of the platform. It answers for the user certificates that core issued, and for the certificates that an Integration reports (ADR 0013).

Core owns the ConfigMap `core-crl`. This ConfigMap lists each withdrawn user certificate. Each entry has the issuer of the certificate and the fields that the CRL specification (RFC 5280) defines for an entry: the serial, the revocation reason, and the revocation time.

`core-crl` is the source of truth for the withdrawn user certificates. This is the one exception to ADR 0001. An export for a restore must thus contain `core-crl` (ADR 0010).

The issuer and the serial together identify a certificate (ADR 0012). The OCSP responder gives one of three answers:

- `revoked`, when `core-crl` lists the certificate.
- `good`, when `core-crl` does not list the certificate and the `status.certificates` field of a User lists it.
- `unknown`, when `core-crl` does not list the certificate and no User status lists it.

The responder answers `revoked` only when it has a record of the revocation. A User status can be behind for a short time, for example after a restart. The answer `revoked` in that time would refuse a valid user certificate. At each other time, a user certificate that core issued is in a User status or in `core-crl`, so the answer `unknown` is rare.
