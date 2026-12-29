"""Shared pytest setup."""

import os
from pathlib import Path

import pytest

from opendefence_core.config import get_core_config

# tests/e2e changes a cluster: pytest runs it only when given that path, as `task test:e2e` does
collect_ignore = ["e2e"]

# Shared configuration is required; tests use what the core-config ConfigMap holds for local-dev
os.environ.setdefault("CORE_DOMAIN", "local-dev.opendefence.fi")
os.environ.setdefault("CORE_INSTANCE", "local-dev")


@pytest.fixture
def oidc_client_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The file that holds the OIDC client key."""
    path = tmp_path / "key"
    path.write_bytes(b"client-key")
    monkeypatch.setattr(get_core_config(), "oidc_client_key_path", path)
    return path
