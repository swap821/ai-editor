"""The frontend's stylesheets as their tests read them.

A stylesheet split for GAGOS's file bound (frontend plan F3, 2026-12-01) is
read here as all its parts, concatenated in the order the app imports them, so
a test that checks a rule still sees the cascade the browser applies.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH = ROOT / "frontend" / "src" / "workbench"

#: GagosChrome.jsx imports these, in this order.
GAGOS_CHROME_CSS_PARTS = (
    WORKBENCH / "GagosChrome.css",
    WORKBENCH / "GagosChrome.conversation.css",
)


def gagos_chrome_css() -> str:
    return "".join(part.read_text(encoding="utf-8") for part in GAGOS_CHROME_CSS_PARTS)


SUPERBRAIN = ROOT / "frontend" / "src" / "superbrain"

#: SuperbrainApp.jsx imports these, in this order (the palette canon; its
#: :root tokens stay in superbrain.css).
SUPERBRAIN_CSS_PARTS = (
    SUPERBRAIN / "superbrain.css",
    SUPERBRAIN / "superbrain.panels.css",
)


def superbrain_css() -> str:
    return "".join(part.read_text(encoding="utf-8") for part in SUPERBRAIN_CSS_PARTS)
