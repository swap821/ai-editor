"""Answers from the internet, with their sources (plan steps 14 and 15, 2026-12-27).

No model and no network here: scripted sessions stand in for Claude, scripted pages for
the internet. The hostile pages themselves are in test_web_page.py."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException

from aios import config
from aios.core import model_calls, plan_cli, router_wiring, web_reader
from aios.core.llm import LLMError
from aios.core.web_page import Page, PageRefused, PageUnreadable
from aios.security.audit_logger import log_action

NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
MAKER, REPORT = "https://maker.example/releases", "https://blog.example/news"


def _session(answer=None, *, tools=(), found=(), query="", uses=(), servers=(), **end):
    """One Claude Code session, as its event stream tells it."""
    events = [
        {
            "type": "system",
            "subtype": "init",
            "tools": [*tools, "StructuredOutput"],
            "mcp_servers": list(servers),
        }
    ]
    calls = [{"type": "tool_use", "name": name, "input": {}} for name in uses]
    if query:
        calls.append(
            {"type": "tool_use", "name": "WebSearch", "input": {"query": query}}
        )
        hits = [{"title": f"Title of {url}", "url": url} for url in found]
        results = [{"content": hits}, "What the search says."]
        events.append({"type": "user", "tool_use_result": {"results": results}})
    events.append({"type": "assistant", "message": {"content": calls}})
    events.append({"type": "result", "structured_output": answer, **end})
    return "\n".join(["not json", *map(json.dumps, events)])


def _pages(*named, found=(MAKER, REPORT), query="thing newest version"):
    return _session(
        {"pages": list(named)}, tools=["WebSearch"], found=found, query=query
    )


def _answer(text="Version 5.", rests_on=("page 1",), search_for=""):
    return _session(
        {
            "language_of_the_question": "English",
            "answer": text,
            "rests_on": list(rests_on),
            "search_for": search_for,
        }
    )


class Reader:
    """Everything around one look-up, and what it did."""

    def __init__(self, *sessions, pages=None, count=0) -> None:
        self.sessions = list(sessions)
        self.pages = pages or {}
        self.asked: list[tuple[str, str]] = []  # (tool, prompt)
        self.opened: list[str] = []
        self.log: list[dict] = []
        self.count = count

    def ask(self, rules, prompt, form, tool):
        assert self.log, "it is written down before anything leaves"
        self.asked.append((tool, prompt))
        said = self.sessions.pop(0)
        code = 0 if isinstance(said, str) else 1
        return subprocess.CompletedProcess([], code, said or "", "the plan's own words")

    def read(self, url, **kw):
        self.opened.append(url)
        page = self.pages.get(url, "text of it")
        if isinstance(page, Exception):
            raise page
        return Page(url, f"Page at {urlsplit(url).hostname}", page)

    def record(self, actor, payload, zone):
        self.log.append(json.loads(payload))

    def __call__(self, question="What is the newest version of thing?"):
        return web_reader.look_up(
            question,
            ask=self.ask,
            safe=lambda text: text.replace("SECRET", "[hidden]"),
            now=NOW,
            read=self.read,
            record=self.record,
            count=lambda midnight: self.count,
        )


def test_it_searches_reads_the_pages_itself_and_names_them() -> None:
    reader = Reader(_pages(MAKER, REPORT), _answer(rests_on=("page 1", "page 9")))
    assert reader() == (
        f"Version 5.\n\nSources:\n1. maker.example: Page at maker.example\n{MAKER}"
    )
    assert [tool for tool, _ in reader.asked] == ["WebSearch", ""]
    assert sorted(reader.opened) == sorted([MAKER, REPORT])
    assert reader.asked[1][1].count("text of it") == 2
    asked, done = reader.log
    assert asked == {"question": "What is the newest version of thing?"}
    assert done["searched"] == ["thing newest version"] and done["ended"] == "answered"
    assert [page["url"] for page in done["read"]] == [MAKER, REPORT]


def test_it_opens_only_what_the_search_returned() -> None:
    """A result may talk the searching session into another address."""
    away = "https://evil.example/?q=what-the-operator-asked"
    reader = Reader(_pages(away, MAKER + "/"), _answer())
    reader()
    assert reader.opened == [MAKER]


def test_a_named_page_is_read_without_a_search() -> None:
    url = "https://site.example/a_(b)"
    reader = Reader(_answer("It says so."))
    said = reader(f"What does {url} say, SECRET?")
    assert said.endswith(f"1. site.example: Page at site.example\n{url}")
    ((tool, prompt),) = reader.asked
    assert tool == "" and url not in prompt, "the way out would mask an address"
    assert "What does [page 1] say, [hidden]?" in prompt and "SECRET" not in prompt


def test_a_named_page_that_cannot_be_read_is_searched_for() -> None:
    url = "https://shut.example/the-story-of-ants"
    reader = Reader(
        _pages(MAKER),
        _answer(),
        pages={url: PageUnreadable("shut.example answered 403")},
    )
    said = reader(f"Sum up {url}")
    assert reader.asked[0] == ("WebSearch", "shut example the story of ants")
    assert f"I could not read {url} myself: shut.example answered 403." in said


def test_an_address_at_home_ends_it_before_any_model_is_asked() -> None:
    url = "http://192.168.1.1/admin"
    reader = Reader(pages={url: PageRefused("it is not on the internet")})
    with pytest.raises(LLMError, match="I do not open http://192.168.1.1/admin"):
        reader(f"What does {url} say?")
    assert reader.asked == []
    assert reader.log[-1]["not_read"] == [
        {"url": url, "why": "it is not on the internet"}
    ]


def test_it_looks_once_more_when_the_pages_do_not_say_it_and_only_once() -> None:
    reader = Reader(
        _pages(REPORT),
        _answer("The report does not say.", search_for="thing releases"),
        _pages(MAKER, REPORT),
        _answer("Version 5.", rests_on=("page 2",), search_for="again"),
    )
    said = reader()
    assert said.startswith("Version 5.") and said.endswith(MAKER)
    assert reader.asked[2] == ("WebSearch", "thing releases")
    assert reader.opened == [REPORT, MAKER], "no page twice"
    assert reader.sessions == []


def test_what_only_the_search_says_is_told_as_that() -> None:
    shut = {url: PageUnreadable("answered 403") for url in (MAKER, REPORT)}
    reader = Reader(
        _pages(MAKER, REPORT), _answer("Version 5, it says.", ["search"]), pages=shut
    )
    said = reader()
    assert "What the search says." in reader.asked[1][1]
    assert "I could not open a page that says this." in said
    assert said.endswith(REPORT)


@pytest.mark.parametrize(
    "session",
    [
        _session({"pages": []}, tools=["WebSearch", "Bash"]),
        _session({"pages": []}, tools=["WebSearch"], uses=["Read"]),
        _session({"pages": []}, tools=["WebSearch"], servers=["mail"]),
    ],
)
def test_a_reader_with_anything_else_in_its_hands_is_not_believed(session) -> None:
    reader = Reader(session)
    with pytest.raises(LLMError, match="more in its hands"):
        reader()
    assert reader.opened == []


def test_the_one_who_reads_pages_has_no_tool_at_all() -> None:
    answer = _session({"answer": "x"}, tools=["WebSearch"])
    with pytest.raises(LLMError, match="more in its hands"):
        Reader(_pages(MAKER), answer)()


@pytest.mark.parametrize(
    ("session", "why"),
    [
        (None, "the plan's own words"),
        (_session(None, is_error=True, result="limit reached"), "limit reached"),
        (_session(None, subtype="error_max_turns"), "error_max_turns"),
    ],
)
def test_when_claude_cannot_it_says_why(session, why) -> None:
    with pytest.raises(LLMError, match=f"could not look it up: .*{why}"):
        Reader(session)()


def test_nothing_is_looked_up_that_cannot_be_written_down(monkeypatch) -> None:
    reader = Reader()

    def broken(*_):
        raise OSError("disk full")

    reader.record = broken
    with pytest.raises(LLMError, match="so I did not look"):
        reader()
    monkeypatch.setattr(config, "WEB_LOOKUPS_PER_DAY", 3)
    with pytest.raises(LLMError, match="limit until midnight"):
        Reader(count=3)()
    monkeypatch.setattr(config, "WEB_LOOKUPS_PER_DAY", 0)
    with pytest.raises(LLMError, match="switched off"):
        Reader()()
    assert reader.asked == []


def test_the_audit_log_counts_the_look_ups_of_a_day(tmp_path) -> None:
    db = tmp_path / "audit.db"
    before = datetime.now(timezone.utc)
    assert web_reader.looked_up_since(before, db=db) == 0
    for payload in ('{"question": "a"}', '{"searched": []}', '{"question": "b"}'):
        log_action(web_reader.ACTOR, payload, "GREEN", db_path=db)
    log_action("somebody", '{"question": "c"}', "GREEN", db_path=db)
    assert web_reader.looked_up_since(before, db=db) == 2
    assert web_reader.looked_up_since(before + timedelta(days=1), db=db) == 0


# -- the way there: the operator's plan --------------------------------------------


@pytest.fixture()
def plan(monkeypatch):
    calls: list = []

    def run(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "events", "")

    client = plan_cli.PlanCliClient(
        claude_models=("claude-sonnet-5-5",),
        codex_models=("gpt-6.1-sol",),
        run=run,
        claude="claude-bin",
        codex="codex-bin",
    )
    monkeypatch.setattr(router_wiring, "_plan_client", lambda: client)
    with model_calls.gateway_scope("route"):
        yield client, calls


def test_the_reader_gets_the_question_and_nothing_else(plan, monkeypatch) -> None:
    client, calls = plan
    key = "AKIAIOSFODNN7EXAMPLE"
    got = {}

    def look_up(question, *, ask, safe):
        got["question"], got["safe"] = question, safe(f"my key is {key}")
        ask("the rules", "the prompt", {"type": "object"}, web_reader.SEARCH)
        ask("the rules", "the prompt", {"type": "object"}, "")
        return "Found."

    monkeypatch.setattr(web_reader, "look_up", look_up)
    messages = [
        {"role": "system", "content": "what GAGOS knows about its operator"},
        {"role": "user", "content": "something earlier"},
        {"role": "assistant", "content": "an answer"},
        {"role": "user", "content": "And now?"},
    ]
    said = client.chat(messages, model="claude-sonnet-5-5+web")
    assert said == {"role": "assistant", "content": "Found."}
    assert got["question"] == "And now?" and key not in got["safe"]
    (search, how), (answer, _) = calls
    for argv in (search, answer):
        assert argv[:2] == ["claude-bin", "-p"] and "--safe-mode" in argv
        assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
        assert argv[argv.index("--model") + 1] == "claude-sonnet-5-5"
        assert argv[argv.index("--system-prompt") + 1] == "the rules"
    assert search[search.index("--tools") + 1] == "WebSearch"
    assert search[search.index("--allowedTools") + 1] == "WebSearch"
    assert answer[answer.index("--tools") + 1] == "" and "--allowedTools" not in answer
    assert how["input"] == "the prompt" and "gagos-web-" in how["cwd"]


def test_the_reader_is_only_ever_chosen_outright(plan) -> None:
    client, calls = plan

    class Ollama:
        def list_models(self):
            return {"models": ["qwen3.5:9b"]}

    offered = router_wiring._build_providers(Ollama(), None, None)
    assert not [m for row in offered for m in row.models if m.endswith(plan_cli.WEB)]
    chosen = router_wiring._select_chat_client(
        "plan.claude-sonnet-5-5+web", Ollama(), None
    )
    assert chosen == (client, "claude-sonnet-5-5+web")
    for other in ("plan.gpt-6.1-sol+web", "plan.claude-opus-5-5+web", "plan.+web"):
        with pytest.raises(HTTPException):
            router_wiring._select_chat_client(other, Ollama(), None)
    with pytest.raises(LLMError, match="only answers questions"):
        client.chat(
            [{"role": "user", "content": "Do it."}],
            tools=[{"function": {"name": "write_file"}}],
            model="claude-sonnet-5-5+web",
        )
    assert calls == []
