"""A new signing key must never make the record read as broken."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from aios.api.routes import security
from aios.security.audit_logger import (
    AuditKeyKeptOutside,
    get_active_public_key,
    log_action,
    rotate_audit_key,
    verify_chain,
)


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A ledger whose key is kept outside it, as after the operator's seal."""
    monkeypatch.setenv("AIOS_AUDIT_PRIVATE_KEY", "11" * 32)
    monkeypatch.delenv("AIOS_AUDIT_PUBLIC_KEY", raising=False)
    return tmp_path / "audit.db"


def test_a_key_kept_outside_is_not_replaced_here(db: Path) -> None:
    log_action("test", "before", "GREEN", db_path=db)
    key = get_active_public_key(db_path=db)
    with pytest.raises(AuditKeyKeptOutside, match="Nothing was changed"):
        rotate_audit_key(db_path=db)
    assert get_active_public_key(db_path=db) == key
    log_action("test", "after", "GREEN", db_path=db)
    assert verify_chain(db_path=db).valid is True


def test_the_page_is_told_why(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse() -> int:
        raise AuditKeyKeptOutside("kept outside")

    monkeypatch.setattr(security, "rotate_audit_key", refuse)
    with pytest.raises(HTTPException) as told:
        security.security_rotate_tokens(
            security.RotateTokensRequest(confirm=True),
            principal=SimpleNamespace(principal_id="operator"),
        )
    assert (told.value.status_code, told.value.detail) == (409, "kept outside")
