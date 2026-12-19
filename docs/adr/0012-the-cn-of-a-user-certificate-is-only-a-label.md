# The CN of a user certificate is only a label

Each user certificate belongs to one User. The name of a user certificate identifies it. The name is the name of the User and an index: `user-4269-0` is the first user certificate of the User `user-4269`. The index of a new user certificate is the highest index that core finds for that User, plus 1.

The client makes the key pair, and core never sees the private key (ADR 0003). When the client makes the signing request, it can choose a label for the user certificate, for example `work phone`. The client writes the label in the CN of the signing request, and core passes the CN to the certificate without a change. A person with more than one user certificate can thus find the correct one on their device.

The client chooses the CN, so the CN is not proof of identity. Core and each Integration MUST NOT use the CN for authentication or authorization. They find the User of a certificate from the issuer and the serial that are in the certificate: the `status.certificates` field of that User lists them.

The platform has more than one CA (ADR 0013), and a serial is unique only for one CA. The issuer and the serial together thus identify a certificate. Each CA of the platform must also use random serials of at least 64 bits, so that two CAs do not make the same serial by accident.
