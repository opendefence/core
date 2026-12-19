# A public domain and an app domain

A person who enrolls has no user certificate yet and must use the enrollment paths to get one. A server asks for the certificate when a connection starts, before it knows which path the client wants. It can demand a certificate for a whole domain, but not for one path. An instance thus has more than one domain. The public domain never asks for a certificate. It serves only enrollment, health, OCSP, the paths of the OpenID Provider that an OIDC client calls, and the paths that an Integration declares for the public domain. The `app.` domain always requires a valid user certificate, and it serves all other paths.

A sign-in can start in a browser that has no user certificate. The app domain cannot answer that browser, because the connection fails first. An instance thus has a third domain, the sign-in domain, with the `auth.` prefix. It asks for a user certificate and does not require one. It serves only the start of a sign-in.

The public domain must reveal nothing about the app domain to an unauthenticated client.
