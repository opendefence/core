# Integrations report their user certificates with UserSyncs

An Integration can make more user certificates for a User, and it manages them itself. It signs them with an intermediate CA below the client CA of the platform. Its serials follow the rule of ADR 0012.

Core has the only OCSP responder of the platform (ADR 0004). Core does not issue the certificates of an Integration, so core does not know them. An Integration that wants OCSP answers for its certificates must thus report them in its UserSync, with the issuer and the serial of each certificate. Core then adds them to the `status.certificates` field of the User. The responder answers `unknown` for a certificate that the Integration does not report.

An OCSP client accepts an answer only from the CA that issued the certificate, or from a responder that this CA authorized (RFC 6960, section 4.2.2.2). An Integration that wants OCSP answers must thus also create an OCSP signing certificate from its intermediate CA. The certificate is in the namespace of the Integration, with its other certificates. Its name is well-known and comes from the name of the issuer: the issuer `tak-issuer` has the OCSP certificate `tak-ocsp-cert`. Core's responder signs the answers for that CA with this certificate.

Core reads only the private key of the OCSP signing certificate. Core never reads the private key of the issuer, because that key can sign new user certificates.

A report in a UserSync is only information. It gives no access to core (ADR 0014).
