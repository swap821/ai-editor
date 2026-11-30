# Proposal: Pass 3 leaves code names run together alone

**Status: Propose. It awaits the operator's Human Review → Approve.**
- Written 2026-11-30 by the coding agent, at the operator's choice "Both": work around the spoken brief's refusals now, and write the proposal for the real fix.
- `aios/security/secret_scanner.py` is frozen core (AGENTS.md §VIII). Applying any change to it is RED; only the operator can.
- Every number below was measured on master `42520ad0` without writing the frozen file: the rule was patched in memory, for one process only.

## Observe

**The spoken brief was refused seven times as "scrubbed on its way back from the writer (HIGH_ENTROPY)".** The sixth refusal happened at master with the camelCase rule (#765). Since #769 a refusal quotes where the scanner took its secret, and the seventh one named it:

```
ief once, at the first click or key', async (
     fet<REDACTED:HIGH_ENTROPY:739284a3>Value({
```

Part of `fetchGagosBrief.mockResolvedValue` was redacted because the word "key" sat nearby.

**The cause is Pass 3, the sliding window** (`_sliding_window_entropy_scan`). It redacts a 20–80 character window when all three hold:
- at least 95% of its characters are in the base64 alphabet;
- their entropy is at least 4.0;
- a keyword is within 50 characters (`secret`, `token`, `key`, `password`, `credential`, `auth`, `api`, `private`, `access`, `bearer`, `connect`).

A dotted camelCase name has one non-alphabet character in 25, mixed case lifts its entropy, and keywords like "key", "access" and "connect" appear constantly in code. Windows start every fifth character, so the same line is scrubbed at one offset and not another. That is why the three target files scan clean whole while a writer's snippet of them does not.

**What Pass 3 actually catches.** It was written for "Base64-encoded secrets that span whitespace or token boundaries". Measured: of 8,000 random keys broken by a space or dot every 8 characters, it caught **none**, because no window reaches 95% base64. What it does catch is a key broken **once**, two halves each too short for Pass 2. That is the class measured below.

## Propose

In Pass 3 only, a window whose base64-alphabet characters hold **no digit, `+` or `/`**, and of whose letters **at most a quarter are capitals**, is not redacted. That is the shape of code names run together, not of a key: random letters are about half capitals.

```diff
--- a/aios/security/secret_scanner.py
+++ b/aios/security/secret_scanner.py
@@ (after _is_camel_case_name)
+def _is_code_names(candidate: str) -> bool:
+    if re.search(r"[0-9+/]", candidate):
+        return False
+    letters = [c for c in candidate if c.isalpha()]
+    return bool(letters) and sum(c.isupper() for c in letters) * 4 <= len(letters)
@@ Pass 3, _sliding_window_entropy_scan
             if _is_false_positive_base64(candidate):
                 continue
+            if _is_code_names(candidate):
+                continue
```

**Unchanged:** Pass 1's named formats, Pass 2 with its camelCase rule, Pass 3's keyword gate and thresholds, and every window with a digit, `+` or `/`.

## Test (measured, read-only)

**Real code**, in 12-line slices that contain a keyword, each scanned at all five window alignments:

| | Today | With the rule |
|---|---|---|
| `frontend/src`, 1,631 slices: scrubbed somewhere | 132 | **76** |
| `aios/`, 4,338 slices: scrubbed somewhere | 168 | **73** |
| the spoken brief's three refused snippets | 3 of 3 | **0 of 3** |
| real lines in `frontend/src` + `aios/` flagged at some but not all alignments | many | **2**, both `aios/security/audit_logger.py` declarations with `Ed25519` |

**Pass 3's own catch class:** 3,000 random keys of each alphabet, broken once by `.`, `-`, `_` or `:` into two halves of 10–19 characters, written after "the access key is". The same sample was used for both columns.

| Alphabet | Caught today | Caught with the rule |
|---|---|---|
| base64 | 2,581 | **2,581** |
| base62 | 2,669 | **2,669** |
| letters only | 2,581 | **2,575** (6 fewer) |

**Named secrets, unchanged:** `AKIAIOSFODNN7EXAMPLE` (AWS_ACCESS_KEY), a `ghp_` token (GITHUB_TOKEN), `password = CorrectHorseBatteryStapleMountain` (ASSIGNED_SECRET) and a random 32-character key (HIGH_ENTROPY).

## Risks, honestly

- **6 of 9,000 broken-once keys go uncaught,** all letters-only with mostly lowercase letters. A real key of that shape split exactly once, near a keyword, would pass Pass 3. Pass 2 still catches it unbroken.
- **The rule frees about half of Pass 3's hits on code, not all.** The rest contain digits or paths with `/`, and keep being redacted. GAGOS's alignment-aware masking (`mask_redact`) still handles what reaches a writer; an answer that comes back scrubbed is still refused, and now says where (#769).
- **A behaviour #765 pinned changes.** `EmergencyStopHardWiringAuthority` was still redacted by Pass 3 because "auth" is inside it. With this rule it is not; the patch updates that test with the rule.

## To apply (the operator's acts)

1. Apply the patch: the scanner diff, `tests/test_secret_scanner_pass3_code_names.py`, the updated `tests/test_secret_scanner_camel_case.py`, and the §VIII record `release/section-viii/2026-11-30-scanner-pass3-code-names.md`. `scripts/check_frozen_core.py` requires the record in the same diff. Commit, push and open the PR.
2. After the merge, the spine re-sign, as on 2026-11-29: the agent gathers evidence at master; you run `phase4_attach_ledger.py --operator-spine --organs 3`, then `spine_release_attest.py sign --organs 1,2,3,4,5` with your key `4bbd28a7`.
3. The mask-alignment tests' fixture is moved off a line this rule frees, in this proposal's own PR. It passes with today's scanner and with the rule.
