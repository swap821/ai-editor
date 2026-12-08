"""Regression guards for FRONTEND_BEAUTIFICATION_BLUEPRINT waves 0-1."""

from __future__ import annotations

from tests.frontend_stylesheets import gagos_chrome_css

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKENS_CSS = ROOT / "frontend" / "src" / "styles" / "tokens.css"
COUNCIL_DASHBOARD_CSS = ROOT / "frontend" / "src" / "workbench" / "CouncilDashboard.css"
# The divergent cyan W1.2 removed lived in ui/CyberCursor.module.css. That file
# was deleted as dead code on 2026-11-30 (frontend plan F2), so the check now
# covers every superbrain component stylesheet: the literal may not come back
# anywhere there.
# The boot overlay's stylesheet (ui/BootSequence.module.css) went with the
# overlay on 2026-12-08 (frontend plan Phase R: the body arrives on its own).
# Its three off-palette literals are now refused in every superbrain
# component stylesheet, the same way.
SUPERBRAIN_COMPONENT_CSS = ROOT / "frontend" / "src" / "superbrain" / "components"
CSS_CANON_PATH = ROOT / "tools" / "check_css_canon.py"

_spec = importlib.util.spec_from_file_location("check_css_canon", CSS_CANON_PATH)
assert _spec and _spec.loader
css_canon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(css_canon)


def test_wave0_defines_poster_tetrad_tokens() -> None:
    css = TOKENS_CSS.read_text(encoding="utf-8")

    assert "--neon-cyan:   #7bf5fb;" in css
    assert "--neon-purple: #b06eff;" in css
    assert "--neon-green:  #54f0a0;" in css
    assert "--neon-orange: #ff7e40;" in css


def test_wave0_reduced_motion_disables_mic_pseudo_pulse() -> None:
    css = gagos_chrome_css()

    assert (
        ".gagos-mic.is-listening, .gagos-mic.is-listening::after { animation: none; }"
        in css
    )


def test_wave1_removes_off_tetrad_chrome_literals() -> None:
    workbench_css = gagos_chrome_css() + COUNCIL_DASHBOARD_CSS.read_text(
        encoding="utf-8"
    )
    component_css = "".join(
        path.read_text(encoding="utf-8")
        for path in sorted(SUPERBRAIN_COMPONENT_CSS.rglob("*.css"))
    )
    assert component_css, "no superbrain component stylesheet was read"
    assert "rgba(96, 165, 250" not in workbench_css
    assert "#5ce1e6" not in component_css.lower()
    assert "92, 225, 230" not in component_css
    assert "#5ee1ff" not in component_css.lower()
    assert "94, 225, 255" not in component_css
    assert "#2fe6c8" not in component_css.lower()


def test_wave1_canon_guard_scans_superbrain_component_css() -> None:
    assert "frontend/src/superbrain/components/**/*.css" in css_canon.RENOVATABLE_GLOBS
