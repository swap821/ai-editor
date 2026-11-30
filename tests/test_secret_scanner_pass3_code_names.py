"""Pass 3 leaves code names run together alone; every secret shape is still caught (section VIII, 2026-11-30)."""

import pytest

from aios.security.secret_scanner import scan_and_redact

# The spoken brief's answers, refused seven times: a long dotted name within
# reach of a word containing "key". Checked at every window alignment.
CODE_NEAR_A_KEYWORD = [
    "  it('speaks at the first click or key', async () => {\n"
    "    fetchGagosBrief.mockResolvedValue({\n      since: '2026-11-23T09:00:00Z',\n",
    "    fireEvent.keyDown(window);\n    fetchGagosBrief.mockResolvedValue({ did: [] });\n",
    "    window.addEventListener('keydown', sayBrief);\n"
    "    fetchGagosBrief.mockResolvedValue({ did: [] });\n",
]


@pytest.mark.parametrize("text", CODE_NEAR_A_KEYWORD)
def test_code_names_near_a_keyword_are_not_secrets(text: str) -> None:
    for shift in range(5):
        assert scan_and_redact(" " * shift + text).findings == ()


@pytest.mark.parametrize(
    "text, label",
    [
        ("AKIAIOSFODNN7EXAMPLE", "AWS_ACCESS_KEY"),
        ("ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5", "GITHUB_TOKEN"),
        ("password = CorrectHorseBatteryStapleMountain", "ASSIGNED_SECRET"),
        ("xK9mQ2vR7pL4wN8sT3yB6hJ1dF5gZ0cA", "HIGH_ENTROPY"),
        # Pass 3's own class: a key broken once, each half too short for Pass 2.
        ("the access key is huJnk3tINj5Grq.6LRrCYUjsqSCn here", "HIGH_ENTROPY"),
        ("the access key is ujzPdeIgxLdGnc.fBAepfJBdKhoO here", "HIGH_ENTROPY"),
    ],
)
def test_every_secret_shape_is_still_caught(text: str, label: str) -> None:
    assert label in scan_and_redact(text).findings
