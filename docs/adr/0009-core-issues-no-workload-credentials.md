# Core issues no workload credentials

Each service that trusts the client CA reads a certificate from that CA as a User. A workload certificate from the client CA would thus look like a person. Core issues no credentials for the workloads of an Integration, and a workload is never a User. An Integration gets its workload identity from a different system, for example SPIFFE/SPIRE, or its own issuer in base's cert-manager.

The one exception is the OIDC client secret. Core is the OpenID Provider, and the provider must know its clients. Core thus writes one OIDC client secret into a Secret in the namespace of the Integration. The OIDC client secret is not a certificate from the client CA, so no service reads it as a User. It identifies the Integration only to the OpenID Provider. Core computes each OIDC client secret from the OIDC client key, so core keeps no list of the OIDC client secrets (ADR 0001).
