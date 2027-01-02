# Section VIII authorization: a late signature is given only to a chain that holds

**Prepared by the coding agent on the operator's word. It takes effect only when the operator merges it.**
- 2026-12-29: asked "May I repair and remove the seven small ones as described, and prepare the five in the security core as separate pull requests that change nothing until you merge them?", the operator answered: "yes".

## Frozen paths changed under this authorization

- `aios/security/audit_logger.py`

Named verbatim because `scripts/check_frozen_core.py` requires it.

## What changes

Before `retroactively_sign_unsinged_entries` signs entries from the time before signing, it now checks the whole chain. It signs nothing when an entry does not match its hash, or when an entry has lost its signature.

**Unchanged:** how entries are written, signed and verified.

## Spine

Organ 4 (Tamper-Evident Audit Logger) is in the frozen spine, and this file is its entrypoint.
- Its evidence goes stale at this commit.
- Once the core changes of 29 December are on master, the operator re-signs once at their own terminal, with evidence gathered at master.
