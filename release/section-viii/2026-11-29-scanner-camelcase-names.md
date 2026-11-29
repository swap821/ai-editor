# §VIII authorization: a camelCase name is not a secret in Pass 2

**Applied by the operator himself, 2026-11-29.**
- 2026-11-28, choosing among the options for the scanner proposal, his choice: "Write a scanner fix for you to apply".
- 2026-11-29, his words: "Complete all open things and give me shell codes which I have to run".
- The coding agent wrote the proposal, this patch and this record. The operator applied the frozen change, ran its tests, and committed it. The agent did not apply it.

## Frozen paths changed under this authorization

- `aios/security/secret_scanner.py`

Named verbatim because `scripts/check_frozen_core.py` requires it.

## What changes

In Pass 2 only, a token that is wholly a camelCase or PascalCase name (letters only; each word after the first one capital then lowercase) is not redacted.

**Unchanged:**
- Pass 1's named credential formats (`AWS_ACCESS_KEY`, `GITHUB_TOKEN`, `ASSIGNED_SECRET`, ...).
- Pass 3, the context-gated window. A name with a secret keyword inside it stays redacted; for example, "auth" is inside `...Authority`.
- The threshold, the minimum length and every other token shape.

The evidence, measured without writing the frozen file, is in `docs/security/PROPOSAL_ENTROPY_CAMELCASE_NAMES.md`:
- 30 of the 33 flagged camelCase names in `frontend/src` are freed;
- 249 of 189,461 redacted letters-only random keys would be exempted;
- 2 of 193,544 base62 keys, and 0 of 194,107 base64url keys, would be exempted.

## Why

GAGOS's writers' answers pass the secret policy on their way back, and an answer that comes back altered is refused (`refuse_scrubbed`).
- The spoken brief the operator chose on 2026-11-24 was refused this way on 2026-11-28.
- `GagosChrome.jsx` itself carries a flagged name, `ExpertCouncilDashboard`.

## Spine

Organ 3 (Secret Scanner) is in the frozen spine, and this file is its entrypoint.
- Its evidence goes stale at this commit.
- Once this is on master, the operator re-signs it at his own terminal with `scripts/phase4_attach_ledger.py --operator-spine --organs 3`, then `scripts/spine_release_attest.py sign --organs 1,2,3,4,5`, using evidence gathered at master.
