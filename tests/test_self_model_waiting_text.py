import aios.operations.self_model


def test_waiting_gap_does_not_say_it_cannot_create_files():
    gap = aios.operations.self_model.measure_gaps({"waiting": 11})[0]

    assert "cannot create files" not in gap.what


def test_waiting_gap_says_a_goal_over_those_files_can_do_them():
    gap = aios.operations.self_model.measure_gaps({"waiting": 11})[0]

    assert "a goal over those files can do them" in gap.what
