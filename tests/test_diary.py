"""The two additions to yesterday's diary, made in one hour."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from aios.application.observability import own_words

from tools import gagos_daily as _g

START = datetime(2026, 12, 28, tzinfo=timezone(timedelta(hours=5, minutes=30)))
END = START + timedelta(days=1)
NOW = datetime(2026, 12, 29, 7).astimezone()
FACTS = [
    {"text": "Nothing broke that I know of.", "proof": ["The watch ran."]},
    {"text": "My hour ran 2 times.", "proof": ["Two hours ran."]},
    {"text": "You did not talk to me.", "proof": ["No requests."]},
]
WORDS = "I know of nothing that broke."


def _line(at, project, *tools, kind="assistant", padding="") -> bytes:
    return (
        json.dumps(
            {
                "type": kind,
                "cwd": f"C:/private-parent/{project}",
                "message": {
                    "content": [
                        {"type": "text", "text": "MESSAGE_SECRET" + padding},
                        *[
                            {"type": "tool_use", "name": name, "input": args}
                            for name, args in tools
                        ],
                    ],
                },
                "timestamp": at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            }
        ).encode()
        + b"\r\n"
    )


def _record(home, project, name, *lines):
    path = home / "projects" / project / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(lines))
    os.utime(path, (END.timestamp(), END.timestamp()))
    return path


def test_claude_bisects_and_counts_only_the_day_without_leaking(tmp_path, monkeypatch):
    from aios.application.observability import claude_code

    command = (
        "Bash",
        {
            "command": "COMMAND_SECRET https://x.example/secret",
            "timestamp": "2030-01-01T00:00:00Z",
        },
    )
    read = ("Read", {"file_path": "C:/private-parent/first/private-file.txt"})
    key = ("Edit", {"file_path": "C:/private-parent/first/.aws/custom.json"})
    old = _line(START - timedelta(seconds=1), "first", command, padding="x" * 1024)
    late = _line(END, "first", command, padding="x" * 1024)
    path = _record(
        tmp_path,
        "first",
        "one.jsonl",
        old * 10_000,
        _line(START, "first", command, read, read, key),
        b'{"type":"assistant","message":{"content":[{"type":"tool_use"}\r\n',
        _line(
            START + timedelta(minutes=10),
            "first",
            ("Grep", {"pattern": "SEARCH_SECRET"}),
        ),
        _line(START + timedelta(minutes=11), "first"),
        _line(START + timedelta(minutes=12), "first", command, kind="user"),
        late * 10_000,
    )
    _record(
        tmp_path,
        "second",
        "nested/two.jsonl",
        _line(START + timedelta(minutes=30), "second", ("PowerShell", {})),
        _line(
            START + timedelta(minutes=40),
            "second",
            ("NotebookEdit", {"notebook_path": "notes.ipynb"}),
        ),
    )
    stale = _record(tmp_path, "first", "stale.jsonl", _line(START, "first", command))
    os.utime(stale, (START.timestamp(), START.timestamp()))
    unreadable = _record(
        tmp_path, "first", "locked.jsonl", _line(START, "first", command)
    )

    opened = Path.open
    nbytes = 0

    class Counted:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.stream.close()

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def __iter__(self):
            return iter(self.readline, b"")

        def readline(self, *args):
            nonlocal nbytes
            line = self.stream.readline(*args)
            nbytes += len(line)
            return line

        def read(self, *args):
            nonlocal nbytes
            data = self.stream.read(*args)
            nbytes += len(data)
            return data

    def counted(self, *args, **kwargs):
        assert self != stale
        if self == unreadable:
            raise PermissionError("unreadable")
        return Counted(opened(self, *args, **kwargs))

    def loads(line):
        assert b'"tool_use"' in line
        return json.loads(line)

    monkeypatch.setattr(Path, "open", counted)
    monkeypatch.setattr(claude_code, "json", SimpleNamespace(loads=loads))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    item = claude_code.observed(START, END)
    assert nbytes < path.stat().st_size // 100
    assert item["text"] == (
        "Claude Code worked here for about 20 minutes: 2 commands, 1 file read, "
        "2 files written. It touched 1 file that looks like a key."
    )
    proof = " ".join(item["proof"])
    assert "00:00" in proof and "00:40" in proof and "custom.json" in proof
    assert proof.index("first") < proof.index("second")
    assert "I only read the record Claude Code keeps itself; I do not stop it." in proof
    for secret in (
        "MESSAGE_SECRET",
        "COMMAND_SECRET",
        "SEARCH_SECRET",
        "https://",
        "private-parent",
        "private-file.txt",
        "notes.ipynb",
        ".aws",
    ):
        assert secret not in str(item)


def test_claude_has_no_item_without_a_step(tmp_path, monkeypatch):
    from aios.application.observability import claude_code

    _record(tmp_path, "only", "one.jsonl", _line(START, "only"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_code.observed(START, END) is None


def test_claude_rounds_hours_and_leaves_unmeasured_gaps_out(tmp_path, monkeypatch):
    from aios.application.observability import claude_code

    _record(
        tmp_path,
        "first",
        "one.jsonl",
        *(
            _line(START + timedelta(minutes=minute), "first", ("Bash", {}))
            for minute in (0, 10, 20, 30, 55, 65, 75, 85, 86)
        ),
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_code.observed(START, END)["text"] == (
        "Claude Code worked here for about 1 hour: 9 commands."
    )


@pytest.mark.parametrize(
    ("fact", "accepted", "refused"),
    [
        ("I saw it go. It went.", "I saw it go, and it went.", "I saw it go. It went."),
        ("I saw it go.", "I saw it go.", "I saw it\ngo."),
        ("I saw it go.", "I saw it go.", "I saw."),
        ("I saw it go.", "I saw it go.", "I saw it go " + "slowly " * 31 + "away."),
        ("I ran 1,330 times.", "I ran 1330 times.", "I ran 1331 times."),
        ("I ran at 06:45.", "At 06:45 I ran.", "At 06:46 I ran."),
        ("I ran 3 laps at 6 am.", "I ran at 6 am.", "I ran at 3 am."),
        ("I wrote #5 in 5 minutes.", "I wrote #5.", "I wrote #6."),
        ("I ran 2 times.", "I ran twice.", "I ran once."),
        ("I ran twenty times.", "I ran twenty times.", "I ran nineteen times."),
        ("I ran at home.", "I ran at home.", "I ran twenty-one times."),
        ("I ran 12 times.", "I ran a dozen times.", "I ran a hundred times."),
        ("I ran 0.5 hours.", "I ran half an hour.", "I ran a dozen hours."),
        ("I ran.", "I ran with ollama.", "I ran with Ollama."),
        ("I ran at home.", "I ran at home.", "I ran at h0me."),
        ("I ran at home.", "I ran at home.", "I ran at my_home."),
        ("I ran at home.", "I ran at home.", "I ran at /home."),
        ("I ran at home.", "I ran at home.", "I ran at home.py."),
        ("I ran.", "I ran here.", "I ran for you."),
        ("You rang my bell.", "You rang my bell.", "They rang my bell."),
        ("The hour ran.", "The hour ran.", "My hour ran."),
        ("My hour ran.", "My hour ran.", "The hour ran."),
        ("Code ran on its own.", "Code ran on its own.", "Claude Code ran on its own."),
        (
            "Claude Code ran on its own.",
            "Claude Code ran on its own.",
            "Code ran on its own.",
        ),
        ("My hour ran.", "My hour ran.", "My hour never ran."),
        ("My hour did not run.", "My hour didn't run.", "My hour did run."),
        *[
            (f"I saw it {bad}.", f"I saw it {bad}.", "I saw it work.")
            for bad in (
                "failed",
                "broke",
                "rang",
                "refused",
                "rejected",
                "trouble",
                "key",
                "slept",
            )
        ],
    ],
)
def test_keeps_to_refuses_each_change(fact, accepted, refused):
    from aios.application.observability.own_words import keeps_to

    assert keeps_to(fact, accepted)
    assert not keeps_to(fact, refused)


def test_own_words_keep_the_count_as_proof_and_require_an_exact_match():
    from aios.application.observability.own_words import in_own_words

    said = {FACTS[0]["text"]: WORDS, FACTS[1]["text"]: "You ran 2 times."}
    edited = in_own_words(FACTS, said)
    assert edited == [
        {"text": WORDS, "proof": [FACTS[0]["text"], *FACTS[0]["proof"]]},
        *FACTS[1:],
    ]
    changed = [{**FACTS[0], "text": "I know nothing that broke yesterday."}, *FACTS[1:]]
    assert in_own_words(changed, said) == changed


@pytest.fixture
def diary_files(tmp_path, monkeypatch):
    morning = NOW.replace(hour=0)
    _record(
        tmp_path,
        "first",
        "one.jsonl",
        _line(morning - timedelta(hours=1), "first", ("Bash", {})),
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("AIOS_GAGOS_WATCHES_CLAUDE_CODE", raising=False)
    monkeypatch.setattr(_g, "ledger_path", lambda: tmp_path / "ledger.db")
    return tmp_path / "diary.json"


def test_diary_keeps_the_observation_when_the_model_is_away(diary_files, capsys):
    from aios.api.routes import gagos_tasks

    def away(prompt, request_id):
        raw = diary_files.read_text(encoding="utf-8")
        assert "Claude Code worked here" in raw
        calls.append(prompt)
        raise RuntimeError("PRIVATE_MODEL_ERROR")

    calls = []
    for hour in range(5):
        _g.diary_hour(now=NOW + timedelta(hours=hour), complete=away, told=FACTS)
    assert len(calls) == 3 and len(set(calls)) == 1
    told = gagos_tasks.yesterday(NOW, diary_files.with_name("ledger.db"))
    assert "Claude Code worked here" in told[3]["text"]
    printed = capsys.readouterr().out
    assert "RuntimeError" in printed and "PRIVATE_MODEL_ERROR" not in printed


def test_diary_asks_once_when_done_and_the_route_and_morning_tell_it(
    diary_files, monkeypatch
):
    from aios.api.routes import gagos_tasks
    from tools import health_watch

    ledger = diary_files.with_name("ledger.db")
    monkeypatch.setattr(gagos_tasks, "three", lambda day: FACTS.copy())
    monkeypatch.setattr(gagos_tasks, "where_the_thirty_days_stand", lambda now: None)
    assert gagos_tasks.yesterday(NOW, ledger) == FACTS

    def complete(prompt, request_id):
        calls.append(prompt)
        assert all(f"{i}. {item['text']}" in prompt for i, item in enumerate(FACTS, 1))
        assert "4. Claude Code worked here" in prompt and "The watch ran" not in prompt
        return f"1. {WORDS}\n2. I ran 20 times.\n3. You didn't talk to me.\n4. Claude Code worked here."

    calls = []
    _g.diary_hour(now=NOW, complete=complete)
    _g.diary_hour(now=NOW + timedelta(hours=1), complete=complete)
    assert len(calls) == 1
    told = gagos_tasks.yesterday(NOW, ledger)
    assert [item["text"] for item in told] == [
        WORDS,
        FACTS[1]["text"],
        "You didn't talk to me.",
        "Claude Code worked here.",
    ]
    assert told[0]["proof"][0] == FACTS[0]["text"]
    _, (morning,), _ = health_watch.check_morning(
        {}, read=lambda at: gagos_tasks.yesterday(at, ledger), now=NOW
    )
    assert morning.detail.splitlines() == [item["text"] for item in told]
    assert len(gagos_tasks.yesterday(NOW + timedelta(days=1), ledger)) == 3


def test_diary_switch_stops_watching_and_the_hour_has_its_own_try(
    diary_files, monkeypatch
):
    monkeypatch.setenv("AIOS_GAGOS_WATCHES_CLAUDE_CODE", "0")
    _g.diary_hour(
        now=NOW, path=diary_files, complete=lambda *_: f"1. {WORDS}", told=FACTS
    )
    assert "Claude Code" not in diary_files.read_text(encoding="utf-8")
    source = (Path(_g.__file__).parent / "gagos_daily_parts/day.py").read_text(
        encoding="utf-8"
    )
    between = source.split("_g.outward_hour(picture)", 1)[1].split("rc = 0", 1)[0]
    assert (
        "\n        try:\n            _g.diary_hour()\n        except Exception"
        in between
    )


def test_diary_calls_the_local_gateway_with_the_default_ollama_options(
    diary_files, monkeypatch
):
    from aios import config
    from aios.api import deps
    from aios.application.intelligence import gateway
    from aios.core.llm import OllamaClient

    seen = []
    targets = []
    stopped = False

    def check_stop():
        if stopped:
            raise RuntimeError("stopped")

    def chat(self, messages, *, tools, model):
        assert tools is None and model == self.model == config.LLM_MODEL
        assert self._options(model) == OllamaClient()._options(config.LLM_MODEL)
        assert self._local_opener is not None
        seen.append(messages)
        return {"content": f"1. {WORDS}"}

    snapshot = SimpleNamespace(
        ratified_by_operator_id="operator", snapshot_digest="a" * 64
    )
    monkeypatch.setattr(
        deps,
        "get_constitution_authority",
        lambda: SimpleNamespace(get_active_snapshot=lambda: snapshot),
    )
    monkeypatch.setattr(
        deps,
        "get_emergency_stop",
        lambda: SimpleNamespace(assert_operational=check_stop),
    )
    monkeypatch.setattr(
        gateway,
        "_record_context",
        lambda context, store: targets.append(context.privacy_classification),
    )
    monkeypatch.setattr(OllamaClient, "chat", chat)
    stopped = True
    assert _g.diary_hour(now=NOW, path=diary_files, told=FACTS) is None
    assert seen == [] and targets == []
    stopped = False
    assert _g.diary_hour(now=NOW, path=diary_files, told=FACTS) == {
        FACTS[0]["text"]: WORDS
    }
    assert len(seen) == 1 and targets == ["local"]

    legacy_provider = SimpleNamespace(complete=lambda prompt, system: "Legacy reply.")
    legacy = _g._governed(legacy_provider, "Check an existing caller.")
    assert (
        legacy("A harmless question.", "Answer plainly.", "old-caller")
        == "Legacy reply."
    )
    assert targets == ["local", "cloud"]


def test_diary_ignores_a_broken_entry_and_keeps_only_the_last_60_days(
    diary_files, monkeypatch
):
    from aios.api.routes import gagos_tasks
    from aios.operations.diary import Diary

    monkeypatch.setattr(gagos_tasks, "three", lambda day: FACTS.copy())
    monkeypatch.setattr(gagos_tasks, "where_the_thirty_days_stand", lambda now: None)
    yesterday = NOW.date() - timedelta(days=1)
    Diary(diary_files).updated(
        yesterday, claude="broken", said="broken", tries="broken"
    ).write()
    assert gagos_tasks.yesterday(NOW, diary_files.with_name("ledger.db")) == FACTS
    kept = Diary(diary_files)
    for age in range(64, -1, -1):
        kept = kept.updated(yesterday - timedelta(days=age), claude=None)
    kept.write()
    assert len(Diary.read(diary_files).days) == 60


@pytest.mark.parametrize("tools", [(), (("Bash", {}),)])
def test_claude_skips_a_broken_late_line(tmp_path, monkeypatch, tools):
    from aios.application.observability import claude_code

    broken = _line(END, "first", *tools).replace(b'"cwd":', b'"cwd"')
    _record(
        tmp_path,
        "first",
        "one.jsonl",
        _line(START, "first", ("Bash", {})),
        broken,
        _line(START + timedelta(minutes=10), "first", ("Bash", {})),
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_code.observed(START, END)["text"] == (
        "Claude Code worked here for about 10 minutes: 2 commands."
    )


def test_keeps_to_checks_claude_code_with_extra_spaces():
    from aios.application.observability.own_words import keeps_to

    fact = "I told Claude and Code."
    assert keeps_to(fact, "I told Claude and Code.")
    assert not keeps_to(fact, "I told Claude  Code.")


def test_diary_ignores_deeply_broken_json(diary_files, monkeypatch):
    from aios.api.routes import gagos_tasks

    ledger = diary_files.with_name("ledger.db")
    monkeypatch.setattr(gagos_tasks, "counted_yesterday", lambda *_: FACTS.copy())
    monkeypatch.setattr(gagos_tasks, "where_the_thirty_days_stand", lambda now: None)
    diary_files.write_text('{"days":' + "[" * 10_000, encoding="utf-8")
    assert gagos_tasks.yesterday(NOW, ledger) == FACTS


def test_diary_does_not_grant_extra_tries_for_a_negative_count(diary_files):
    from aios.operations.diary import Diary

    day = NOW.date() - timedelta(days=1)
    Diary(diary_files).updated(day, tries=-2).write()
    calls = []

    def away(*_):
        calls.append(None)
        raise OSError

    for hour in range(5):
        _g.diary_hour(now=NOW + timedelta(hours=hour), complete=away, told=FACTS)
    assert len(calls) == 3


def test_claude_does_not_seek_past_steps_on_a_broken_old_line(tmp_path, monkeypatch):
    from aios.application.observability import claude_code

    tool = ("Bash", {})
    step = _line(START, "first", tool, padding="x" * 1024)
    broken = _line(START - timedelta(days=1), "first", padding="x" * 1024)
    broken = broken.replace(b'"cwd":', b'"cwd"')
    _record(tmp_path, "first", "one.jsonl", step * 31, broken, step * 29)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_code.observed(START, END)["text"].endswith("60 commands.")


def test_who_asked_whom_is_never_turned_around() -> None:
    fact = "You asked me 3 questions."
    assert own_words.keeps_to(fact, "You came to me with 3 questions.")
    assert not own_words.keeps_to(fact, "I asked you 3 questions.")


def test_what_a_number_counts_stays_the_same() -> None:
    from aios.application.observability.own_words import keeps_to

    fact = "My hour ran 24 times, and I wrote no code."
    assert keeps_to(fact, "I woke 24 times for my hour and wrote no code.")
    assert not keeps_to(fact, "I ran for 24 hours and wrote no code.")
    waited = (
        "You asked me 1 question. The longest wait for a first word was 35 seconds."
    )
    assert keeps_to(
        waited, "You asked me one question and waited 35 seconds for a word."
    )
    assert not keeps_to(
        waited, "You asked me one question and waited 35 minutes for a word."
    )
