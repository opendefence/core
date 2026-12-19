# Core accepts only the user certificates that core issued

An Integration can have an intermediate CA below the client CA of the platform, and it can report its certificates for each User (ADR 0013). If core accepted these certificates, an Integration could make a certificate for an admin and get the rights of that admin in core. Core thus accepts only a user certificate that core issued. A certificate from an Integration gives no access to core.

Not decided: if the app domain accepts a certificate that an Integration issued. For now, an Integration declares its own port (ADR 0006) for the mTLS traffic that uses its certificates, and for other traffic that it wants to receive.
