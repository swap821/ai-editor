"""The file tools GAGOS gives a Codex agent in place of its own (2026-12-08):
confined to the agent's copy, refusing in GAGOS's own words, never naming a
path of the operator's machine."""

from __future__ import annotations

import io
import json
import os

import pytest

from tools import gagos_crew_files as files
from tools import gagos_crew_mcp as mcp


@pytest.fixture()
def copy(tmp_path):
    root = tmp_path / "copy"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (root / "src" / "win.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "dep.js").write_text("two\n", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("OUTSIDE-CANARY\n", encoding="utf-8")
    return root


def test_every_way_out_is_refused_without_a_path(copy, tmp_path) -> None:
    tools = files.file_tools(copy)
    outside = str(tmp_path / "outside.txt")
    for name, args in (
        ("read_file", {"path": outside}),
        ("read_file", {"path": "../outside.txt"}),
        ("read_file", {"path": "src/../../outside.txt"}),
        ("search", {"pattern": "CANARY", "path": ".."}),
        ("list_files", {"path": ".."}),
        ("write_file", {"path": "../new.txt", "content": "x"}),
        ("edit_file", {"path": outside, "old_string": "O", "new_string": "X"}),
    ):
        with pytest.raises(files.ToolRefused) as refused:
            tools[name](args)
        assert str(tmp_path) not in str(refused.value)
    assert not (tmp_path / "new.txt").exists()
    assert (tmp_path / "outside.txt").read_text(encoding="utf-8") == "OUTSIDE-CANARY\n"


def test_a_link_out_of_the_copy_is_refused(copy, tmp_path) -> None:
    try:
        os.symlink(tmp_path / "outside.txt", copy / "src" / "link.txt")
    except OSError:
        pytest.skip("this machine may not make a symbolic link")
    with pytest.raises(files.ToolRefused):
        files.read_file(copy, {"path": "src/link.txt"})
    assert "CANARY" not in files.search(copy, {"pattern": "CANARY"})


def test_it_reads_its_own_copy_by_line(copy) -> None:
    assert files.read_file(copy, {"path": "src/a.py"}).splitlines() == [
        "     1\tone",
        "     2\ttwo",
        "     3\tthree",
    ]
    part = files.read_file(copy, {"path": "src/a.py", "offset": 2, "limit": 1})
    assert part.splitlines() == ["     2\ttwo", "(1 more lines: read on with offset)"]
    absolute = files.read_file(copy, {"path": str(copy / "src" / "a.py")})
    assert "three" in absolute


def test_it_lists_and_searches_without_the_dependencies(copy) -> None:
    assert files.list_files(copy, {}).splitlines() == ["src/a.py", "src/win.py"]
    assert files.list_files(copy, {"pattern": "a.*"}) == "src/a.py"
    assert files.search(copy, {"pattern": "^tw"}) == "src/a.py:2: two"
    assert files.search(copy, {"pattern": "nothing"}) == "(no matches)"
    with pytest.raises(files.ToolRefused):
        files.search(copy, {"pattern": "("})


def test_it_writes_and_edits_inside_keeping_line_endings(copy) -> None:
    assert files.write_file(copy, {"path": "src/new/b.py", "content": "b\n"}) == (
        "wrote src/new/b.py"
    )
    assert (copy / "src" / "new" / "b.py").read_text(encoding="utf-8") == "b\n"
    files.edit_file(
        copy, {"path": "src/win.py", "old_string": "y = 2", "new_string": "y = 3"}
    )
    assert (copy / "src" / "win.py").read_bytes() == b"x = 1\r\ny = 3\r\n"
    (copy / "src" / "twice.py").write_text("z\nz\n", encoding="utf-8")
    with pytest.raises(files.ToolRefused, match="2 times"):
        files.edit_file(
            copy, {"path": "src/twice.py", "old_string": "z", "new_string": "w"}
        )
    files.edit_file(
        copy,
        {
            "path": "src/twice.py",
            "old_string": "z",
            "new_string": "w",
            "replace_all": True,
        },
    )
    assert (copy / "src" / "twice.py").read_text(encoding="utf-8") == "w\nw\n"
    with pytest.raises(files.ToolRefused, match="not in the file"):
        files.edit_file(
            copy, {"path": "src/a.py", "old_string": "nine", "new_string": "x"}
        )


def test_the_server_offers_them_only_when_asked_and_says_refusals(copy) -> None:
    def talk(tools, *messages):
        out = io.StringIO()
        stdin = io.StringIO("".join(json.dumps(m) + "\n" for m in messages))
        mcp.serve(stdin, out, tools)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    [alone] = talk({"run_tests": lambda a: "PASSED"}, listing)
    assert [t["name"] for t in alone["result"]["tools"]] == ["run_tests"]
    tools = {"run_tests": lambda a: "PASSED", **files.file_tools(copy)}
    [offered, refused] = talk(
        tools,
        listing,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"path": "../outside.txt"}},
        },
    )
    assert [t["name"] for t in offered["result"]["tools"]] == [
        "run_tests",
        "read_file",
        "list_files",
        "search",
        "write_file",
        "edit_file",
    ]
    assert all(t["inputSchema"]["type"] == "object" for t in offered["result"]["tools"])
    assert refused["result"]["isError"] is True
    assert refused["result"]["content"][0]["text"] == (
        "refused: that path is outside your workspace"
    )
