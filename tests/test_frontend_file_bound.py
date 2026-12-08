"""Every frontend source file fits the size GAGOS can work on (frontend plan F3).

GAGOS rewrites a file whole, and refuses any file over ``MAX_FILE_CHARS``
(``tools/gagos_daily.py``). On 2026-11-30 sixteen frontend files were over it,
and GAGOS was refused on its own face: 38 size refusals since 11-16, 11 of them
on GagosChrome.jsx. F3 brings each file under the bound, one at a time.

This is the ratchet. A file still over the bound is listed with its size on
the day it was listed; it may only shrink. No other file may cross the bound.
When a listed file comes under it, its entry must go, so the list only gets
shorter. Sizes count every line ending as CRLF, because GAGOS's own checkout on
the operator's Windows laptop has them; a file that fits there fits anywhere.
"""

from __future__ import annotations

from pathlib import Path

from tools.gagos_daily import MAX_FILE_CHARS

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "frontend" / "src"
EXTENSIONS = {".js", ".jsx", ".ts", ".tsx", ".css"}

#: Still over the bound, with their size (CRLF) on 2026-12-01.
#: Left the list that day: GagosChrome.jsx (71,554 -> 37,646),
#: SuperbrainReactiveEffects.jsx (59,794 -> 33,997), aiosAdapter.ts (56,870 -> 34,480),
#: NodeLattice.tsx (45,728 -> 19,959),
#: GagosChrome.css (66,886 -> 33,387, with GagosChrome.conversation.css),
#: FixtureJourneyPage.test.tsx (74,038 -> 31,954, with .decisions and .phone),
#: livingMirror.css (96,124 -> 32,484, with .phone.css and .wide.css),
#: superbrain.css (53,962 -> 27,002, with superbrain.panels.css; the palette canon, by the operator's go),
#: focusPresenceFraming.test.tsx (104,081 -> 31,886, with .attention, .presenceRegion and .resting),
#: materializedWorkPlaneOwnership.test.tsx (88,081 -> 33,866, with .handoff and .release),
#: workspaceConnectionOverlay.integration.test.tsx (58,707 -> 31,910, with .integration.return),
#: GagosChrome.approvalReplay.test.tsx (73,346 -> 30,976, with .recovery and .stop),
#: GagosChrome.voice.test.tsx (51,272 -> 28,053, with .stream),
#: SuperbrainScene.tsx (104,714 -> 36,888, whole functions into BrainModel, PointerBrainClone,
#:   brainRegionColors, cognitionUniforms, sceneCamera and sceneMarks),
#: MaterializedTab.tsx (117,141 -> 19,778; its frame, orientation and JSX as typed functions,
#:   its skins, shape helpers and constants as modules),
#: SovereignStatePanel.jsx (42,448 -> 32,596, 2026-12-08; its four governance
#:   sections into SovereignGovernanceSections.jsx, its envelope text into sovereignEnvelope.js).
#: The list is empty: every source file is under the bound.
OVER_THE_BOUND: dict[str, int] = {}


def _sizes() -> dict[str, int]:
    out = {}
    for path in SOURCE.rglob("*"):
        if path.is_file() and path.suffix in EXTENSIONS:
            text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
            out[path.relative_to(ROOT).as_posix()] = len(text) + text.count("\n")
    return out


def test_no_other_frontend_file_crosses_the_bound() -> None:
    over = {
        rel: size
        for rel, size in _sizes().items()
        if size > MAX_FILE_CHARS and rel not in OVER_THE_BOUND
    }
    assert not over, (
        f"over GAGOS's {MAX_FILE_CHARS}-character bound (split it, as F3 did "
        f"GagosChrome.jsx): {over}"
    )


def test_a_listed_file_only_shrinks() -> None:
    sizes = _sizes()
    grown = {
        rel: (listed, sizes[rel])
        for rel, listed in OVER_THE_BOUND.items()
        if rel in sizes and sizes[rel] > listed
    }
    assert not grown, f"a file over the bound grew (listed, now): {grown}"


def test_a_file_back_under_the_bound_leaves_the_list() -> None:
    sizes = _sizes()
    done = [
        rel
        for rel in OVER_THE_BOUND
        if rel not in sizes or sizes[rel] <= MAX_FILE_CHARS
    ]
    assert not done, f"now under the bound or gone; take it off OVER_THE_BOUND: {done}"


def test_gagos_chrome_left_the_list_and_stays_off() -> None:
    rel = "frontend/src/workbench/GagosChrome.jsx"
    assert rel not in OVER_THE_BOUND
    assert _sizes()[rel] <= MAX_FILE_CHARS
