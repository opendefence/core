# OCSP answers from an allow-list

The OCSP responder answers `good` only for a certificate that is an accepted credential of a User who is not revoked. It answers `revoked` for each other serial of the client CA, and it never answers `unknown`. The User status lists the serials of all the certificates of the User, but the rule does not use that list. Only an accepted credential gets `good`, so a withdrawn certificate and an unknown serial both get `revoked`. An unknown certificate never gets `good`.
