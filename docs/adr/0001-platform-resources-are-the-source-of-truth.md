# Platform resources are the source of truth

The platform has no database. The platform resources (CRDs) are always the source of truth. A controller holds no state: it watches the platform resources in the cluster and reconciles them. This rule applies to the controller of core and to the controller of each Integration. The software of an Integration can be stateful and can have its own database.

The one exception is the ConfigMap `core-crl`: it is the source of truth for the withdrawn user certificates (ADR 0004).
