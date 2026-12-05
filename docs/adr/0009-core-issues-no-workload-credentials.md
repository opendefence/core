# Core issues no workload credentials

Each service that trusts the client CA reads a certificate from that CA as a User. A workload certificate from the client CA would thus look like a person. Core issues no credentials for the workloads of an Integration, and a workload is never a User. An Integration gets its workload identity from a different system, for example SPIFFE/SPIRE, or its own issuer in base's cert-manager.
