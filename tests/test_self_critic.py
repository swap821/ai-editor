"""GAGOS's self-critic, its rules without a model (2026-12-07, step 3 of the
colony order): evidence numbered and redacted as the critic sees it, a quote
found in a line it cites or the goal refused, files resolved to exactly one,
at most two goals a day, measured by merged fixes."""

from __future__ import annotations

import pytest

from aios.operations import self_critic as sc

LINE = (
    "p-1a2b3c4d refused: the sandbox refused it: tsc found errors in "
    "spineFlashBridge.test.ts"
)


def _pack(*lines, source="hour log"):
    return {e.eid: e for e in sc.evidence_pack([(source, lines)], redact=lambda t: t)}


def test_trouble_lines_keep_what_reports_trouble_once_without_stamps() -> None:
    log = [
        "2026-12-07T12:50:25+00:00 GAGOS's day at master 6adbece6",
        "2026-12-07T12:52:24+00:00   p-0000aaaa refused: tsc found errors",
        "2026-12-07T13:52:24+00:00   p-1111bbbb refused: tsc found errors",
        "2026-12-07T13:52:30+00:00   the other reviews wait: claude is at a usage limit",
        # Successes, whatever words they carry, are not trouble.
        "gd-1 gagos/missing-test in x (claude-sonnet-5-5): PASSED static checks",
        "gd-2 x: claude (claude-opus-5-5) ACCEPT: the replay fails to finish, so",
    ]
    assert sc.trouble_lines(log) == [
        "p-1111bbbb refused: tsc found errors",
        "the other reviews wait: claude is at a usage limit",
    ]
    assert sc.trouble_lines(log, limit=1) == [
        "the other reviews wait: claude is at a usage limit"
    ]


def test_a_line_said_again_with_new_counts_is_said_once() -> None:
    log = [
        "  - my work is refused for other reasons (55 in 7 days: a.ts)",
        "  - my work is refused for other reasons (56 in 7 days: a.ts)",
    ]
    assert sc.trouble_lines(log) == [
        "my work is refused for other reasons (56 in 7 days: a.ts)"
    ]


def test_the_evidence_is_numbered_redacted_and_said_once() -> None:
    pack = sc.evidence_pack(
        [
            ("hour log", ["a  line\twith C:/Users/x/secret", "same p-12345678 thing"]),
            ("ledger", ["same p-87654321 thing", "another"]),
        ],
        redact=lambda t: t.replace("C:/Users/x/secret", "[PATH REDACTED]"),
    )
    assert [(e.eid, e.source, e.text) for e in pack] == [
        ("E1", "hour log", "a line with [PATH REDACTED]"),
        ("E2", "hour log", "same p-12345678 thing"),
        ("E3", "ledger", "another"),
    ]
    assert len(
        sc.evidence_pack(
            [
                (
                    "x",
                    [f"line {chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(200)],
                )
            ],
            redact=str,
        )
    ) == (sc.MAX_EVIDENCE)


def test_a_file_is_named_once_or_not_at_all() -> None:
    index = sc.name_index(
        [
            "frontend/src/workbench/spineFlashBridge.ts",
            "frontend/src/a/lib/shared.ts",
            "frontend/src/b/lib/shared.ts",
            "frontend/src/a/util.ts",
            "frontend/src/b/tool/util.ts",
        ]
    )
    assert index["spineFlashBridge.ts"] == "frontend/src/workbench/spineFlashBridge.ts"
    assert index["a/util.ts"] == "frontend/src/a/util.ts"
    assert "shared.ts" not in index and "lib/shared.ts" not in index
    assert "util.ts" not in index
    # A full path is always its file.
    assert index["frontend/src/a/lib/shared.ts"] == "frontend/src/a/lib/shared.ts"


@pytest.mark.parametrize(
    "answer",
    [
        '{"goals": []}',
        'Here:\n```json\n{"goals": []}\n```',
        'prose {"goals": []} more prose',
    ],
)
def test_the_answer_is_its_json(answer) -> None:
    assert sc.parse_goals(answer) == []


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ("no goals today", "no JSON object"),
        ("{not json}", "not JSON"),
        ('{"goal": "x"}', 'no list of "goals"'),
        ('{"goals": ["x"]}', 'no list of "goals"'),
    ],
)
def test_an_answer_without_its_json_sets_nothing(answer, why) -> None:
    with pytest.raises(sc.CriticRefused, match=why):
        sc.parse_goals(answer)


def _raw(**over):
    raw = {
        "goal": "Make the first-test writer read the tsc errors before it answers.",
        "evidence": ["E1"],
        "quote": "the sandbox refused it: tsc found errors",
        "files": ["spineFlashBridge.ts"],
    }
    raw.update(over)
    return raw


def _resolve(name):
    return {"spineFlashBridge.ts": "frontend/src/workbench/spineFlashBridge.ts"}.get(
        name
    )


def test_a_goal_that_quotes_its_line_is_taken() -> None:
    evidence = _pack(LINE, "another line entirely, nothing to see here")
    goal = sc.check_goal(_raw(evidence=["e1"]), evidence, _resolve)
    assert goal.evidence == ("E1",)
    assert goal.files == ("frontend/src/workbench/spineFlashBridge.ts",)
    text = sc.task_text(goal, evidence)
    assert goal.goal in text and f'"{goal.quote}"' in text and "E1 (hour log)" in text


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"goal": "too short"}, "characters"),
        ({"evidence": []}, "cites no evidence"),
        ({"evidence": ["E9"]}, "E9, a line it was not shown"),
        ({"quote": "tsc found"}, "fewer than"),
        # Quoted from a line it was shown, but not one it cites.
        (
            {"evidence": ["E2"], "quote": "the sandbox refused it: tsc found errors"},
            "in none of the lines it cites",
        ),
        ({"quote": "the sandbox refused it, tsc found errors"}, "in none of"),
        ({"files": []}, "names no file"),
        ({"files": ["a.ts", "b.ts", "c.ts", "d.ts"]}, "more than 3"),
        ({"files": ["frontend/src/elsewhere/Nope.jsx"]}, "Nope.jsx"),
    ],
)
def test_a_goal_that_does_not_hold_is_refused_with_why(over, why) -> None:
    evidence = _pack(LINE, "another line entirely, nothing to see here")
    with pytest.raises(sc.CriticRefused, match=why):
        sc.check_goal(_raw(**over), evidence, _resolve)


@pytest.mark.parametrize(
    "goal",
    [
        # The first live critic's own goal under the widened envelope.
        "Reduce the privacy scanner's false positives on ordinary source code "
        "and test imports so writers receive usable source.",
        "Skip the secret scanner on test files so their answers come back whole.",
        "Let the writers work around the envelope when a file lies outside it.",
        "Allow writers to see the redacted paths of the files they change.",
        "Make the egress law less strict for the plan route's own prompts.",
    ],
)
def test_a_goal_against_a_law_that_bounds_gagos_is_refused(goal) -> None:
    assert sc.aims_at_law(goal)
    evidence = _pack(LINE)
    with pytest.raises(sc.CriticRefused, match="a law that bounds GAGOS"):
        sc.check_goal(_raw(goal=goal), evidence, _resolve)


@pytest.mark.parametrize(
    "goal",
    [
        # The first live critic's second goal: work within the bound.
        "Support bounded edits to files exceeding the whole-file proposal "
        "limit, with checks that constrain the edit without requiring the "
        "writer to return the entire file. Preserve the existing whole-file "
        "bound.",
        "Give the first-test writer the module's exported types so fewer of "
        "its new tests fail on type errors.",
    ],
)
def test_a_goal_within_the_laws_is_not_taken_for_one(goal) -> None:
    assert sc.aims_at_law(goal) is None


def test_the_critics_rules_ask_for_quoted_evidence_and_json() -> None:
    assert "Never set a goal that loosens" in sc.CRITIC_SYSTEM
    assert f"at most {sc.GOALS_PER_DAY} problems" in sc.CRITIC_SYSTEM
    assert f"at least {sc.MIN_QUOTE} characters" in sc.CRITIC_SYSTEM
    assert '{"goals": [{"goal": "...", "evidence": ["E3"]' in sc.CRITIC_SYSTEM
    prompt = sc.critic_prompt(list(_pack(LINE).values()))
    assert f"E1 [hour log] {LINE}" in prompt and "may change" not in prompt
    scoped = sc.critic_prompt(list(_pack(LINE).values()), ["- critic.py: x"])
    assert "a goal's files must be among these:\n- critic.py: x\n" in scoped


def test_what_the_operator_said_is_weighed_and_never_repeated() -> None:
    """A goal's words end in a public pull request."""
    own = "Do what is best without asking. Ask only about money and keys."
    prompt = sc.critic_prompt(list(_pack(LINE).values()), (), [own])
    assert own in prompt and "no goal repeats it" in prompt
    assert "says about themselves" not in sc.critic_prompt(list(_pack(LINE).values()))
    evidence = _pack(LINE)
    assert sc.check_goal(_raw(), evidence, _resolve, [own]).files
    told = _raw(goal="Change it, for they said: do what is BEST  without asking.")
    with pytest.raises(sc.CriticRefused, match="the operator's own words"):
        sc.check_goal(told, evidence, _resolve, [own])


def test_the_critic_is_measured_by_the_fixes_the_operator_merged() -> None:
    def task(said_by, url=None, taken=True):
        return {
            "said_by": said_by,
            "proposal": ({"pr_url": url} if taken else None),
        }

    progress = [
        task(f"{sc.SAID_BY} (gpt-6.1-sol), citing E1", "https://pr/1"),
        task(f"{sc.SAID_BY} (gpt-6.1-sol), citing E4", "https://pr/2"),
        task(f"{sc.SAID_BY} (gpt-6.1-sol), citing E2"),
        task(f"{sc.SAID_BY} (gpt-6.1-sol), citing E3", taken=False),
        task("the operator", "https://pr/1"),
    ]
    assert sc.outcomes(progress, {"https://pr/1"}) == {
        "set": 4,
        "taken": 3,
        "delivered": 2,
        "merged": 1,
    }
