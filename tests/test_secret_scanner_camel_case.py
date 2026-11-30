"""Pass 2 leaves camelCase names alone; every secret shape is still caught (§VIII, 2026-11)."""

import pytest

from aios.security.secret_scanner import scan_and_redact


@pytest.mark.parametrize(
    "name",
    [
        "ExpertCouncilDashboard",
        "deriveTurnMetabolismSnapshot",
        "waitingOnlyBriefShowsNoEmptyHeading",
        "LivingWorkspaceShell",
    ],
)
def test_a_camel_case_name_is_not_a_secret(name: str) -> None:
    assert scan_and_redact(f"const x = {name};").findings == ()


@pytest.mark.parametrize(
    "text, label",
    [
        ("AKIAIOSFODNN7EXAMPLE", "AWS_ACCESS_KEY"),
        ("ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5", "GITHUB_TOKEN"),
        ("password = CorrectHorseBatteryStapleMountain", "ASSIGNED_SECRET"),
        ("xK9mQ2vR7pL4wN8sT3yB6hJ1dF5gZ0cA", "HIGH_ENTROPY"),
        ("qWeRtYuIoPaSdFgHjKlZxCvBnM", "HIGH_ENTROPY"),
    ],
)
def test_every_secret_shape_is_still_caught(text: str, label: str) -> None:
    assert label in scan_and_redact(text).findings


def test_a_name_with_a_secret_keyword_inside_is_not_a_secret_either() -> None:
    """Until 2026-11-30 Pass 3 read the name itself ("auth" in Authority) and
    redacted it; since its code-names rule, a name is not a secret in any pass."""
    assert scan_and_redact("x = EmergencyStopHardWiringAuthority;").findings == ()
