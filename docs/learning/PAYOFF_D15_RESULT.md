# D15 result: a playbook per rule, ON against OFF

*Dated evidence, written 2026-12-06. Do not rewrite: add a superseded banner if
anything changes. Design: `PAYOFF_PREREGISTRATION.md` D15, with deviations D16,
D17 and D18. Data: `data/gagos_daily/ledger.db` (proposals, reviews, playbook).
The analysis is `d15_analysis` in `tools/gagos_daily.py`, unchanged since #615
(`20dd6250`, 2026-11-11, before any data), and so is `outcome_of`.
`python tools/gagos_daily.py d15 --final` reproduces every number in the
verdict below.*

## Verdict

**D15 is not met. Harm was not seen.**

| | ON (shown the playbook) | OFF |
|---|---|---|
| Decided proposals | 126 | 114 |
| Accepted | 61 (48.4%) | 55 (48.2%) |

| Member | Test | p | Holm p | Met |
|---|---|---|---|---|
| H1, acceptance ON greater than OFF | one-sided Fisher exact | 0.541 | 1.0 | no |
| H1c, per finding ever accepted, ON greater than OFF (164 findings) | one-sided Fisher exact | 0.545 | 1.0 | no |
| Harm, acceptance ON lower than OFF | one-sided Fisher exact | 0.562 | (uncorrected) | not seen |

**Effect:** ON minus OFF = +0.2 percentage points, 95% interval −12.3 to +12.6
(Newcombe's hybrid score interval).

**What the interval says.** The preregistration warned that a null would most
likely mean "too few": about 135 decided per arm were needed to detect a rise
from 50% to 65% with 80% power. The run reached 126 and 114, close to that.
The interval's upper end, +12.6 points, sits below the +15-point lift the run
was sized to find. So this is not only "too few". The data argue against a lift
of the size hoped for, though a smaller one (up to about 12 points) is not
ruled out.

## The population

| | |
|---|---|
| Stopping rule | 240 decided proposals, or 30 days after the first batch, whichever first |
| Reached | **2026-12-01 17:34:29 UTC**, the 240th decided proposal (the 30 days would have ended 2026-12-11) |
| Window | 2026-11-11 03:54 UTC to 2026-12-01 17:34 UTC |
| Decided per day | 213 of the 240 in the first three days (11-11: 131, 11-12: 60, 11-13: 22), then a few a day as the findings ran out |
| Order | each proposal at its last review, or at the proposal itself when no reviewer saw it (a refusal) |
| Writers | GAGOS's Claude writers (Sonnet, Haiku) on the operator's plan, and Codex (GPT) |

## Descriptive, as pre-registered (no tests)

**First tests across D17** (#666 merged 2026-11-13 17:45 UTC: the reviewer
judges what a first test means):

| Period | ON | OFF |
|---|---|---|
| Before #666 | 39/76 | 38/70 |
| After #666 | 4/17 | 2/11 |

No difference in either period. Acceptance of first tests fell after #666, as
D17 expected.

**Per rule:**

| Rule | ON | OFF |
|---|---|---|
| `gagos/missing-test` | 43/93 | 40/81 |
| `@typescript-eslint/no-explicit-any` | 7/11 | 4/11 |
| `react-hooks/exhaustive-deps` | 3/4 | 2/9 |
| `no-unused-vars` | 5/9 | 3/4 |
| `F401` | 2/2 | 5/7 |
| `@typescript-eslint/no-unused-vars` | 1/1 | 1/2 |
| `E402`, `E741`, `F821` | 0/6 | none |

**Per writer family:** Claude ON 52/107, OFF 51/94; Codex (GPT) ON 9/19, OFF
4/20. The Codex difference is small numbers, and the Claude one points the
other way.

**Attempts until accepted, per file and rule:**

| | 1st | 2nd | 3rd | 4th | never |
|---|---|---|---|---|---|
| ON | 45 | 13 | 2 | 1 | 20 |
| OFF | 45 | 9 | 1 | 0 | 19 |

A 4th attempt is possible when the file changed between attempts: a new base
is a new finding.

**The playbook's entries** (as of 2026-12-06, so credit includes the 20 ON
proposals decided after the stop):
- 259 entries written across 10 rules; 70 active, 189 retired. Of the retired,
  175 were pushed out by the cap of 8 active entries, 10 harmed more than they
  helped, and 4 were retired by the reflector.
- Credit over all entries: helpful 541, harmful 489. Over the 70 active: 137
  and 58.

## After the stop

Nothing saw the stopping rule reached. The code compared no count with 240,
the daily PR body showed only the counts, and the chief reviewer's watch
(Claude) read the counts without checking them against the rule. GAGOS's
reviewers were also out from 2026-12-01 to 12-06. So GAGOS went on assigning
arms and showing playbooks for five days: 34 more proposals were decided (ON
20, OFF 14). They are outside the one analysis, and no rate is computed for
them. `d15 --final` would also have analysed all 274. It now takes the
population as it stood at the stop (D18).

## What follows

As pre-registered ("Not met: reported with the effect size, and the playbook
stays off by default after the run"):
- **The playbook is off by default** from the PR that records this
  (`D15_PLAYBOOK_ON = False`). No writer is shown entries, no finding is given
  an arm, no finding waits for a reflection, and the reflector is not called.
  Turning it on again is the operator's decision.
- **The counter's recall does not get this design.** That was the next step
  only if H1 were met.
- **The 259 entries and their credit stay in the ledger.** The operator decided
  on 2026-11-11 that D15 runs to its stopping rule and then folds into the
  skill system. That is a separate decision, not part of this result.

## What this does not claim

This says nothing about the local model or about the counter's turns. It
measured short, rule-specific strategy notes shown to strong writers on
GAGOS's own recurring findings, over three weeks of work dominated by first
tests (174 of the 240).
