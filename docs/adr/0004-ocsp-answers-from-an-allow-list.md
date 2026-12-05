# OCSP answers from an allow-list

The OCSP responder answers `good` only for a certificate that is an accepted credential of a User who is not revoked. It answers `revoked` for each other serial of the client CA, and it never answers `unknown`. Core keeps no record of the certificates that it issued in the past. It thus cannot tell a withdrawn certificate from one that never existed, and it answers `revoked` for both. An unknown certificate never gets `good`.
