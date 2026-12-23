"""One local model, with its GPU layers set, for every local call (2026-12-13).

Measured that morning on the operator's laptop (RTX 3050 Laptop, 4 GB): left to
itself Ollama put 3 of qwen3.5:9b's 33 layers on the GPU and 4.4 GB of it in
pinned RAM, at 6.3 tokens/s; with 18 layers it ran at 10.1 tokens/s in 2.7 GB of
RAM. Four local models were in use (the 9B, qwen2.5:3b for council workers,
which read no .env, qwen2.5-coder:7b for the backend, qwen2.5:0.5b for the
router's picker), and the GPU holds one: at 08:51 UTC the 3B evicted the 9B with
295 MB of RAM free. The operator chose "qwen3.5:9b for all". Pinned here:

* AIOS_OLLAMA_NUM_GPU names layers per model, and every call to that model
  carries them (generate, chat, stream), so no caller makes Ollama reload it;
* a model not named gets Ollama's own choice; a malformed entry is skipped;
* a thinking model does not think unless AIOS_LLM_THINK says so;
* with AIOS_ONE_LOCAL_MODEL the router offers only LLM_MODEL, when installed;
* a council worker gets the model, its layers and its thinking, still no secret.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from aios import config
from aios.core import llm, router, router_wiring
from aios.runtime.backends import ControlledSubprocessBackend

NINE = "qwen3.5:9b"
LAYERS = {NINE: 18}


@pytest.fixture()
def sent(monkeypatch) -> list[dict]:
    """Every request body an OllamaClient sends, answered as Ollama would."""
    bodies: list[dict] = []

    def read(self, request, timeout, *, deadline=None):
        body = json.loads(request.data.decode("utf-8"))
        bodies.append(body)
        if request.full_url.endswith("/api/chat"):
            return json.dumps(
                {"message": {"role": "assistant", "content": "ok"}}
            ).encode()
        return json.dumps({"response": "ok"}).encode()

    class Stream(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def open_(self, request, timeout):
        bodies.append(json.loads(request.data.decode("utf-8")))
        return Stream(b'{"response": "ok", "done": true}\n')

    monkeypatch.setattr(llm.OllamaClient, "_read_response", read)
    monkeypatch.setattr(llm.OllamaClient, "_open", open_)
    monkeypatch.setattr(llm.model_calls, "observe", lambda *a, **k: None)
    monkeypatch.setattr(config, "OLLAMA_NUM_GPU", dict(LAYERS))
    return bodies


# -- the layers --------------------------------------------------------------


def test_the_layers_are_read_per_model(monkeypatch) -> None:
    monkeypatch.setenv("AIOS_OLLAMA_NUM_GPU", " qwen3.5:9b=18 , qwen2.5:3b=37,")
    assert config._env_gpu_layers("AIOS_OLLAMA_NUM_GPU") == {
        NINE: 18,
        "qwen2.5:3b": 37,
    }


@pytest.mark.parametrize("bad", ["qwen3.5:9b", "=18", "qwen3.5:9b=many", "x=-1"])
def test_a_malformed_entry_is_skipped_never_guessed(monkeypatch, bad) -> None:
    monkeypatch.setenv("AIOS_OLLAMA_NUM_GPU", f"{bad},qwen2.5:3b=37")
    assert config._env_gpu_layers("AIOS_OLLAMA_NUM_GPU") == {"qwen2.5:3b": 37}


def test_unset_names_no_layers(monkeypatch) -> None:
    monkeypatch.delenv("AIOS_OLLAMA_NUM_GPU", raising=False)
    assert config._env_gpu_layers("AIOS_OLLAMA_NUM_GPU") == {}


def test_every_kind_of_call_to_the_model_carries_its_layers(sent) -> None:
    client = llm.OllamaClient(model=NINE)
    client.complete("hello")
    client.chat([{"role": "user", "content": "hello"}])
    assert list(client.stream_complete("hello")) == ["ok"]
    list(client.stream_chat([{"role": "user", "content": "hello"}]))
    assert [b["options"]["num_gpu"] for b in sent] == [18, 18, 18, 18]
    assert all(b["model"] == NINE for b in sent)


def test_a_model_named_per_call_carries_its_own_layers(sent) -> None:
    client = llm.OllamaClient(model="qwen2.5:3b")
    client.chat([{"role": "user", "content": "hello"}], model=NINE)
    client.complete("hello")
    assert sent[0]["model"] == NINE and sent[0]["options"]["num_gpu"] == 18
    # The 3B is not named: Ollama chooses its layers, as before.
    assert sent[1]["model"] == "qwen2.5:3b" and "num_gpu" not in sent[1]["options"]


def test_the_rest_of_the_options_are_unchanged(sent) -> None:
    llm.OllamaClient(model=NINE, temperature=0.2, num_ctx=8192).chat(
        [{"role": "user", "content": "hello"}], max_tokens=50
    )
    assert sent[0]["options"] == {
        "temperature": 0.2,
        "num_ctx": 8192,
        "num_gpu": 18,
        "num_predict": 50,
    }


# -- thinking ------------------------------------------------------------------


def test_the_operators_thinking_reaches_every_client_not_told(sent, monkeypatch):
    monkeypatch.setattr(config, "LLM_THINK", False)
    llm.OllamaClient(model=NINE).complete("hello")
    monkeypatch.setattr(config, "LLM_THINK", True)
    llm.OllamaClient(model=NINE).complete("hello")
    llm.OllamaClient(model=NINE, think=False).complete("hello")
    assert [b["think"] for b in sent] == [False, True, False]


def test_unset_or_told_none_nothing_is_sent(sent, monkeypatch) -> None:
    monkeypatch.setattr(config, "LLM_THINK", None)
    llm.OllamaClient(model=NINE).complete("hello")
    monkeypatch.setattr(config, "LLM_THINK", False)
    # A caller that asks for the model's own default still gets it (D12's
    # plain spec beside its @nothink arm).
    llm.OllamaClient(model=NINE, think=None).complete("hello")
    assert ["think" in b for b in sent] == [False, False]


@pytest.mark.parametrize(
    ("raw", "said"), [("false", False), ("0", False), ("true", True), ("on", True)]
)
def test_the_setting_reads_as_said(tmp_path, raw, said) -> None:
    assert _fresh_config(tmp_path, {"AIOS_LLM_THINK": raw})[0] == str(said)


def _fresh_config(tmp_path, set_: dict[str, str]) -> list[str]:
    """The three settings as a fresh interpreter reads them, with only *set_*
    of them in its environment and no .env."""
    names = ("AIOS_LLM_THINK", "AIOS_OLLAMA_NUM_GPU", "AIOS_ONE_LOCAL_MODEL")
    env = {k: v for k, v in os.environ.items() if k not in names}
    env.update(set_)
    env["AIOS_WORKER_SANDBOX"] = "1"
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "from aios import config; "
            "print(config.LLM_THINK, config.OLLAMA_NUM_GPU, config.ONE_LOCAL_MODEL, "
            "sep='|')",
        ],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr[-800:]
    return out.stdout.strip().splitlines()[-1].split("|")


def test_unset_it_is_all_as_before(tmp_path) -> None:
    """None of the three set: nothing sent for thinking, no layers named,
    every installed model offered. The PR changes nothing until he sets them."""
    assert _fresh_config(tmp_path, {}) == ["None", "{}", "False"]


# -- one local model -----------------------------------------------------------


class Listing:
    def __init__(self, models):
        self.models = models

    def list_models(self):
        return {"models": list(self.models)}


INSTALLED = [NINE, "qwen2.5:0.5b", "qwen2.5:3b", "qwen2.5-coder:7b"]


def _local(ollama) -> tuple[str, ...]:
    providers = router_wiring._build_providers(ollama, None, None, plan=None)
    (local,) = [p for p in providers if p.name == router.PROVIDER_OLLAMA]
    return local.models


def test_with_one_local_model_the_router_offers_only_it(monkeypatch) -> None:
    monkeypatch.setattr(config, "ONE_LOCAL_MODEL", True)
    monkeypatch.setattr(config, "LLM_MODEL", NINE)
    assert _local(Listing(INSTALLED)) == (NINE,)


def test_without_it_every_installed_model_is_offered(monkeypatch) -> None:
    monkeypatch.setattr(config, "ONE_LOCAL_MODEL", False)
    monkeypatch.setattr(config, "LLM_MODEL", NINE)
    assert _local(Listing(INSTALLED)) == tuple(INSTALLED)


def test_one_local_model_not_installed_falls_back_to_what_is(monkeypatch) -> None:
    monkeypatch.setattr(config, "ONE_LOCAL_MODEL", True)
    monkeypatch.setattr(config, "LLM_MODEL", "not-pulled:1b")
    assert _local(Listing(INSTALLED)) == tuple(INSTALLED)


# -- the council's workers ---------------------------------------------------------


def test_a_worker_gets_the_model_its_layers_and_its_thinking(tmp_path, monkeypatch):
    monkeypatch.setenv("AIOS_LLM_MODEL", NINE)
    monkeypatch.setenv("AIOS_OLLAMA_NUM_GPU", "qwen3.5:9b=18")
    monkeypatch.setenv("AIOS_LLM_THINK", "false")
    monkeypatch.setenv("AIOS_ONE_LOCAL_MODEL", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    env = ControlledSubprocessBackend(tmp_path / "runtime")._restricted_environment()
    assert env["AIOS_LLM_MODEL"] == NINE
    assert env["AIOS_OLLAMA_NUM_GPU"] == "qwen3.5:9b=18"
    assert env["AIOS_LLM_THINK"] == "false"
    assert env["AIOS_ONE_LOCAL_MODEL"] == "1"
    assert "OPENAI_API_KEY" not in env
