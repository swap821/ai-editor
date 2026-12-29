"""Offline coverage of the curriculum driver's authenticated turn."""

import sys

import pytest
import requests

import curriculum_evidence_driver as driver
from aios.probe_session import ProbeSession


@pytest.mark.parametrize("status", [200, 401, 403])
def test_curriculum_turn_uses_operator_session(monkeypatch, status):
    paths = []
    response = requests.Response()
    response.status_code = status
    response.encoding = "utf-8"
    response._content = b"event: done\ndata: {}\n\n"
    response._content_consumed = True

    def post_stream(self, path, payload, timeout):
        paths.append(path)
        return response

    monkeypatch.setattr(ProbeSession, "bootstrap", lambda self, *a, **k: self)
    monkeypatch.setattr(ProbeSession, "post_stream", post_stream)
    monkeypatch.setattr(requests, "post", lambda *a, **k: response)
    monkeypatch.setattr(driver, "log_event", lambda _: None)
    monkeypatch.setattr(driver, "cmd_run", lambda _: driver.run_prompt("test", "s"))
    monkeypatch.setattr(sys, "argv", ["curriculum_evidence_driver.py", "run"])

    if status == 200:
        driver.main()
    else:
        with pytest.raises(SystemExit, match="authenticated operator session"):
            driver.main()

    assert paths == ["/api/generate"]
