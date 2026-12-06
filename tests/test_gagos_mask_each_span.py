"""One placeholder per redacted stretch of a line (2026-12-06).

``mask_lines`` hid everything from a changed line's first redacted character
to its last behind ONE placeholder. On a line holding two paths, the plans'
scrubbers redact each path alone and let ``', 'src`` out between them, but the
reviewer was shown ``['srcGAGOSMASKQ_0000']``, a one-item list, and it rejected
a correct first test for ``frontend/src/test/gagosChromeStylesheet.js`` twice
("its array holds only one path"). The operator chose a finer mask: one
placeholder per redacted stretch, showing only text the scrubbers already let
out, their final check of the whole prompt still deciding what leaves.
"""

from __future__ import annotations

import re

import pytest

from aios.maintenance import daily_work as dw
from tools import gagos_daily as tool

# The module the reviewer misjudged, as it is.
STYLESHEET = (
    "import { readFileSync } from 'node:fs';\n"
    "\n"
    "export function readGagosChromeStylesheet() {\n"
    "  return ['src/workbench/GagosChrome.css', "
    "'src/workbench/GagosChrome.conversation.css']\n"
    "    .map((path) => readFileSync(path, 'utf8'))\n"
    "    .join('');\n"
    "}\n"
)


def _keys(text: str) -> str:
    """A scrubber that cannot touch a placeholder: ``k_...`` names are keys."""
    return re.sub(r"\bk_\w+", "[CREDENTIAL REDACTED]", text)


def _masked(text: str, redact) -> tuple[str, dict[str, str]]:
    masked, mapping = dw.mask_lines(text, redact)
    assert redact(masked) == masked, "the masked text must survive its scrubbers"
    assert dw.unmask(masked, mapping, masked=masked) == text
    return masked, mapping


def test_the_reviewer_sees_two_paths_where_the_module_has_two() -> None:
    line = STYLESHEET.splitlines()[3]
    assert tool.plan_mask_redact(line) == (
        "  return ['src[PATH REDACTED]', 'src[PATH REDACTED]']"
    ), "the plans' scrubbers changed; re-read what they let out"

    masked, mapping = _masked(STYLESHEET, tool.plan_mask_redact)

    shown = masked.splitlines()[3]
    assert re.fullmatch(
        r"  return \['src(GAGOSMASKQ_\d{4})', 'src(GAGOSMASKQ_\d{4})'\]", shown
    ), shown
    assert sorted(mapping.values()) == [
        "/workbench/GagosChrome.conversation.css",
        "/workbench/GagosChrome.css",
    ]


@pytest.mark.parametrize("redact", [tool.plan_mask_redact, tool.mask_redact])
def test_both_routes_show_two_items_and_hide_every_path(redact) -> None:
    masked, mapping = _masked(STYLESHEET, redact)
    shown = masked.splitlines()[3]
    assert "workbench" not in shown
    assert len(dw.MASK_TOKEN.findall(shown)) == 2
    assert "', '" in shown


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("use(k_one, k_two);", "use(#, #);"),
        ("pair k_one + k_two;", "pair # + #;"),
        ("pair k_one and k_two;", "pair # and #;"),
        ("x = [k_one, 'a', k_two];", "x = [#, 'a', #];"),
    ],
)
def test_text_the_scrubbers_let_out_between_two_stretches_stays(line, shown) -> None:
    masked, mapping = _masked(line + "\n", _keys)
    assert dw.MASK_TOKEN.sub("#", masked) == shown + "\n"
    assert sorted(mapping.values()) == ["k_one", "k_two"]


@pytest.mark.parametrize(
    "line",
    [
        # One non-word character between: may be chance, so it stays hidden.
        "use(k_one,k_two);",
        # Letters only between the two keys.
        "use(k_oneandk_two);",
    ],
)
def test_too_little_between_stays_one_placeholder(line) -> None:
    masked, mapping = _masked(line + "\n", _keys)
    assert len(mapping) == 1
    assert dw.MASK_TOKEN.sub("#", masked) == "use(#);\n"


def test_where_the_scrubbers_only_inserted_text_the_line_stays_one_placeholder() -> (
    None
):
    # Between the two keys the scrubber inserts a marker into unchanged text:
    # a split there would hide no changed character, so the whole span is one.
    def insertion(text: str) -> str:
        return _keys(text).replace(" ;;;", " [x];;;")

    masked, mapping = _masked("a k_one ::: ;;; k_two b\n", insertion)
    assert len(mapping) == 1
    assert masked == "a GAGOSMASKQ_0000 b\n"


def test_an_answer_keeps_each_placeholder_where_it_stands() -> None:
    masked, mapping = _masked("use(k_one, k_two);\n", _keys)
    # The model swaps the arguments: each placeholder restores its own key.
    first, second = dw.MASK_TOKEN.findall(masked)
    answer = masked.replace(f"{first}, {second}", f"{second}, {first}")
    assert dw.unmask(answer, mapping, masked=masked) == "use(k_two, k_one);\n"
