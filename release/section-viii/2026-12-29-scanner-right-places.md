# Section VIII authorization: what follows a hidden secret keeps its own place

**Prepared by the coding agent on the operator's word. It takes effect only when the operator merges it.**
- 2026-12-29: asked "May I repair and remove the seven small ones as described, and prepare the five in the security core as separate pull requests that change nothing until you merge them?", the operator answered: "yes".

## Frozen paths changed under this authorization

- `aios/security/secret_scanner.py`

Named verbatim because `scripts/check_frozen_core.py` requires it.

## What changes

A marker is longer or shorter than the secret it hides. The scanner now remembers for each character where it stood in the original text. So the third pass (secrets broken over several lines), and the search for words around a possible AWS key, look at the right place also after the first marker.

Added on 2 January 2027, after a comparison with today's scanner: everything the third pass marks is now hidden. Before, a stretch that was partly hidden already was skipped, and its tail stayed readable.

**Unchanged:** every pattern, threshold and rule about what counts as a secret.

## Measured

787 random texts with 4,664 made-up secrets, today's scanner against this one:

| | today | this change |
|---|---|---|
| readable characters of secrets | 23,496 | 11,563 |
| harmless passages damaged, of 1,324 | 105 | 38 |

1,642 secrets show less, 2,742 the same, 280 more. Those 280 are pieces which no rule recognises; today a misplaced marker covers them by chance.

## Spine

Organ 3 (Secret Scanner) is in the frozen spine, and this file is its entrypoint.
- Its evidence goes stale at this commit.
- Once the core changes of 29 December are on master, the operator re-signs once at their own terminal, with evidence gathered at master.
