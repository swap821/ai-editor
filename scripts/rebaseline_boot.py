"""The operator's re-baseline of the boot attestation: trust the security
spine as it is now.

A TAMPERED boot stays TAMPERED, every boot after it, until this runs (the
operator's decision, 2026-12-19). It shows what it would trust, then asks him
to type approve, and writes only the hash it showed him.

It refuses unless BOTH its input and its output are a terminal: a re-baseline
is his act, and a captured output or a fed input means something other than
him at the keyboard is running it. A heuristic, worth what heuristics are
worth: it stops scripts and agents that pipe or redirect, not one that drives
a real console by UI automation (and Windows reports a NUL stream as a
terminal; input() then fails and nothing is written). There is no environment
switch around it; the tests pass their own terminal check and prompt to
:func:`main` -- a seam that reaches no further than importing rebaseline(),
which any code able to write the log could already do.

Usage, in a plain terminal at the repository root:

    python scripts/rebaseline_boot.py
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path
from typing import Callable, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aios.boot_attestation import attestation_state, rebaseline  # noqa: E402


def _at_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def main(
    project_root: Path = REPO_ROOT,
    *,
    at_terminal: Optional[Callable[[], bool]] = None,
    ask: Callable[[str], str] = input,
) -> int:
    if not (at_terminal or _at_terminal)():
        print(
            "refusing to re-baseline: input or output is not a terminal, so this\n"
            "is being run by something other than a person at the keyboard. A\n"
            "re-baseline is the operator's own act; run this in a plain terminal\n"
            "with no agent attached.",
            file=sys.stderr,
        )
        return 2

    state = attestation_state(project_root)
    shown = state["current_hash"]
    print("Boot attestation of the security spine (aios/security/*.py):")
    print()
    print(f"  last boot        {state['last_ts'] or 'never'}")
    print(f"  last integrity   {state['last_integrity'] or 'none yet'}")
    print(f"  trusted baseline {state['baseline_hash'] or 'none'}")
    print(f"  spine now        {shown}")
    print(f"  files            {len(state['files'])}: {', '.join(state['files'])}")
    print()
    if not state["tampered"] and state["baseline_hash"] == shown:
        print("The spine already matches the trusted baseline; nothing to do.")
        return 0
    print("Approving trusts the spine as it is NOW, the hash shown above: the next")
    print("boot reads valid. Check the change first: git log -- aios/security")
    print()
    reply = ask("Type the word approve to re-baseline, anything else to abort: ")
    if reply.strip() != "approve":
        print("aborted; nothing was written")
        return 1
    try:
        entry = rebaseline(
            project_root,
            by=f"the operator at a terminal (user {getpass.getuser()})",
            expected_hash=shown,
        )
    except ValueError as exc:
        print(f"not re-baselined: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        # A boot appended in the instant after the entry was written.
        print(f"re-baseline written, but check it: {exc}", file=sys.stderr)
        return 1
    print(f"re-baselined at {entry['ts']}: {entry['baseline_hash']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
