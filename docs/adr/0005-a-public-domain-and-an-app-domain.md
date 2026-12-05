# A public domain and an app domain

An instance has two domains. The public domain asks for no certificate. The app domain is the public domain with the `app.` prefix, and it refuses each connection that has no valid user certificate.

A person who enrolls has no certificate, and must open the enrollment pages to get one. The server asks for the certificate when the connection starts. At that time the server knows the domain, but it does not know the page. The rule is thus for a full domain and not for one page. The public domain has only the pages that need no certificate: enrollment, health, and OCSP. All other pages are on the app domain.
