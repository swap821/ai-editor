"""The file viewer refuses pictures and oversized files with a clear status."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from aios.api.routes import files


def test_unshown_files(tmp_path, monkeypatch):
    def inside(path):
        return SimpleNamespace(in_scope=True, resolved=path)

    monkeypatch.setattr(files, "is_path_in_scope", inside)

    def refusal(name):
        with pytest.raises(HTTPException) as refused:
            files.read_file(files.ReadFileRequest(path=str(tmp_path / name)))
        return refused.value.status_code, str(refused.value.detail)

    (tmp_path / "picture.png").write_bytes(bytes([137, 80, 78, 71, 0, 255]))
    assert refusal("picture.png") == (415, "This is not a text file.")

    monkeypatch.setattr(files, "MAX_SHOWN_BYTES", 10)
    (tmp_path / "big.txt").write_text("x" * 11)
    assert refusal("big.txt") == (413, "This file is too large to show.")
