# The CRDs are the contract for Integrations

Integration developers build against the platform resources (CRDs). The CRDs are thus the contract between core and each Integration. The `lib-opendefence-core` models only make the CRDs easier to use from Python. The library must not import the application, so that an Integration can install the library alone.
