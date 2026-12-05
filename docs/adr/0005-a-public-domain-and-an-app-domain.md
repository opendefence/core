# A public domain and an app domain

A person who enrolls has no user certificate yet and must open the enrollment pages to get one. A server asks for the certificate when a connection starts, before it knows which page the client wants. It can demand a certificate for a whole domain, but not for one page. An instance thus has two domains. The public domain never asks for a certificate, and it serves only enrollment, health, and OCSP. The `app.` domain always requires a valid user certificate, and it serves all other pages.

The public domain must reveal nothing about the app domain to an unauthenticated client.
