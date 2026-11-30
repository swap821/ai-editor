# Section VIII authorization: Pass 3 leaves code names run together alone

**Applied by the operator himself, 2026-11-30.**
- 2026-11-30, choosing among the options for the spoken brief's seventh refusal, his choice: "Both" (work around it now, and write the proposal for the real fix).
- The coding agent wrote the proposal, this patch and this record. The operator applied the frozen change, ran its tests, and committed it. The agent did not apply it.

## Frozen paths changed under this authorization

- `aios/security/secret_scanner.py`

Named verbatim because `scripts/check_frozen_core.py` requires it.

## What changes

In Pass 3 (the sliding window) only, a window whose base64-alphabet characters hold no digit, `+` or `/`, and of whose letters at most a quarter are capitals, is not redacted: it has the shape of code names run together (`fetchGagosBrief.mockResolvedValue`), not of a key.

**Unchanged:** Pass 1 (named formats) and Pass 2 (whole tokens, with the camelCase rule of 2026-11-29), Pass 3's keyword gate, its thresholds and every other window.

Measured in `docs/security/PROPOSAL_PASS3_CODE_NAMES.md`, without writing the frozen file:
- Code slices scrubbed near a keyword fall from 132 to 76 in `frontend/src` and from 168 to 73 in `aios/`.
- Of 9,000 random keys broken once near a keyword (Pass 3's own class), 6 more go uncaught, all letters-only; no base64 or base62 key is lost.

## Spine

Organ 3 (Secret Scanner) is in the frozen spine, and this file is its entrypoint.
- Its evidence goes stale at this commit.
- Once this is on master, the operator re-signs it at his own terminal, as on 2026-11-29: `phase4_attach_ledger.py --operator-spine --organs 3`, then `spine_release_attest.py sign --organs 1,2,3,4,5` with his key `4bbd28a7`, using evidence gathered at master.
