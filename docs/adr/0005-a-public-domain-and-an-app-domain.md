# A public domain and an app domain

A person who enrolls has no user certificate yet and must use the enrollment paths to get one. A server asks for the certificate when a connection starts, before it knows which path the client wants. It can demand a certificate for a whole domain, but not for one path. An instance thus has two domains. The public domain never asks for a certificate. It serves only enrollment, health, OCSP, and the paths that an Integration declares for the public domain. The `app.` domain always requires a valid user certificate, and it serves all other paths.

The public domain must reveal nothing about the app domain to an unauthenticated client.
