"""down stops only the recorded pids that are still the processes GAGOS started."""

from __future__ import annotations

from tools import daily_backend as db


def test_down_pids(monkeypatch, tmp_path, capsys):
    killed: list[int] = []
    monkeypatch.setattr(db, "STATE", tmp_path / "daily.json")
    monkeypatch.setattr(db, "SERVICES", tmp_path)
    monkeypatch.setattr(db, "_kill_tree", killed.append)
    monkeypatch.setattr(db, "_health", lambda *args, **kwargs: None)
    monkeypatch.setattr(db, "_face_health", lambda *args, **kwargs: None)
    monkeypatch.setattr(db, "_process_created", {42: "born", 77: "later"}.get)
    monkeypatch.setattr(db.time, "sleep", lambda *args, **kwargs: None)
    db._write_state(
        {
            "pids": {"backend": 42, "executor": 77},
            "created": {"backend": "born", "executor": "earlier"},
        }
    )

    assert db.main(["down"]) == 0
    assert killed == [42]
    assert "executor (pid 77) is not ours any more" in capsys.readouterr().out
