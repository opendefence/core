# Instances are created fresh

An instance does not live long, and each install is new. Core thus has no migrations and no upgrade paths. Add migration code only when a task asks for it.

Disaster recovery is the task of the operator. The operator exports the platform resources and imports them into a new instance. The export must also contain the secrets if the old certificates must continue to work. It must also contain the ConfigMap `core-crl`, so that the withdrawn user certificates stay withdrawn (ADR 0004). It must also contain the keys of the OpenID Provider if the old OIDC client secrets must continue to work (ADR 0009).
