"""The operator's re-baseline of the boot attestation: trust the security
spine as it is now.

A TAMPERED boot stays TAMPERED, every boot after it, until this runs (the
operator's decision, 2026-12-19). It shows what it would trust, then asks him
to type approve. It refuses when its output is not a terminal: a re-baseline
is his act, and a captured stdout means something other than him is running
it. AIOS_REBASELINE_ALLOW_NONTTY exists only so the test suite can reach the
rest of the function.

Usage, in a plain terminal at the repository root:

    python scripts/rebaseline_boot.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aios.boot_attestation import attestation_state, rebaseline  # noqa: E402


def main(project_root: Path = REPO_ROOT) -> int:
    if not sys.stdout.isatty() and not os.environ.get("AIOS_REBASELINE_ALLOW_NONTTY"):
        print(
            "refusing to re-baseline: stdout is not a terminal, so this output is\n"
            "being captured. A re-baseline is the operator's own act; run this in a\n"
            "plain terminal with no agent attached.",
            file=sys.stderr,
        )
        return 2

    state = attestation_state(project_root)
    print("Boot attestation of the security spine (aios/security/*.py):")
    print()
    print(f"  last boot        {state['last_ts'] or 'never'}")
    print(f"  last integrity   {state['last_integrity'] or 'none yet'}")
    print(f"  trusted baseline {state['baseline_hash'] or 'none'}")
    print(f"  spine now        {state['current_hash']}")
    print(f"  files            {len(state['files'])}: {', '.join(state['files'])}")
    print()
    if not state["tampered"] and state["baseline_hash"] == state["current_hash"]:
        print("The spine already matches the trusted baseline; nothing to do.")
        return 0
    print("Approving trusts the spine as it is NOW: the next boot reads valid.")
    print("Check the change to aios/security/ first (git log -- aios/security).")
    print()
    reply = input(
        "Type the word approve to re-baseline, anything else to abort: "
    ).strip()
    if reply != "approve":
        print("aborted; nothing was written")
        return 1
    entry = rebaseline(project_root, by="the operator (terminal)")
    print(f"re-baselined at {entry['ts']}: {entry['baseline_hash']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
