from datetime import datetime, timezone

from aios.operations.governance_lessons import MIN_OCCURRENCES, recurring


NOW = datetime(2026, 11, 24, tzinfo=timezone.utc)


def rows_for(text):
    return [
        {
            "source": "goal_mission",
            "ref": str(index),
            "subject": str(index),
            "text": text,
            "created_at": NOW.isoformat(),
        }
        for index in range(MIN_OCCURRENCES)
    ]


def test_counts_old_envelope_refusal():
    found = recurring(rows_for("the envelope's 5 missions are used"), now=NOW)
    assert len(found) == 1
    assert found[0].friction.key == "envelope-slots-used"
    assert found[0].count == MIN_OCCURRENCES


def test_counts_standing_envelope_refusal():
    found = recurring(
        rows_for(
            "today's 5 missions are used; "
            "the standing envelope opens again at 00:00 UTC"
        ),
        now=NOW,
    )
    assert len(found) == 1
    assert found[0].friction.key == "envelope-slots-used"
    assert found[0].count == MIN_OCCURRENCES


def test_counts_refusal_with_different_reopening_notice():
    found = recurring(
        rows_for("today's 5 missions are used; try again tomorrow"),
        now=NOW,
    )
    assert len(found) == 1
    assert found[0].friction.key == "envelope-slots-used"
    assert found[0].count == MIN_OCCURRENCES


def test_does_not_count_unrelated_refusal():
    rows = rows_for("the envelope's 5 missions are used")
    rows.extend(rows_for("the goal was refused for another reason"))
    found = recurring(rows, now=NOW)
    assert len(found) == 1
    assert found[0].friction.key == "envelope-slots-used"
    assert found[0].count == MIN_OCCURRENCES
