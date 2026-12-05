"""Shared pytest setup."""

import os

# tests/e2e changes a cluster: pytest runs it only when given that path, as `task test:e2e` does
collect_ignore = ["e2e"]

# Shared configuration is required; tests use what the core-config ConfigMap holds for local-dev
os.environ.setdefault("CORE_DOMAIN", "local-dev.opendefence.fi")
os.environ.setdefault("CORE_DEPLOYMENT", "local-dev")
