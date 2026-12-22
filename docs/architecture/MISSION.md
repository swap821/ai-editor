# How a GAGOS mission works

Moved from the README on 2026-12-22. [Back to the README](../../README.md).

## How a Mission Works

Consider this request:

> Inspect the project, find the cause of a failing frontend test, repair it without modifying the backend, verify the result, and explain what was learned.

A mature GAGOS mission follows this sequence:

```text
01  The human declares the goal
        ↓
02  Shared understanding identifies constraints and uncertainty
        ↓
03  The local clerk classifies the task and prepares a briefing
        ↓
04  Privacy policy determines what may leave the machine
        ↓
05  The gateway selects a qualified frontier model
        ↓
06  The model proposes a plan or candidate change
        ↓
07  GAGOS creates a mission contract with exact scope
        ↓
08  The human reviews and approves the requested authority
        ↓
09  Temporary workers operate in a staged isolated workspace
        ↓
10  Execution produces structured receipts and evidence
        ↓
11  Independent verification checks the declared requirements
        ↓
12  Verified work is promoted, or failed work is rejected
        ↓
13  Post-promotion checks pass—or rollback restores the baseline
        ↓
14  The successful expert trajectory becomes a candidate skill
        ↓
15  The human decides whether that skill may become active
        ↓
16  The local clerk may reuse the skill under matching conditions
        ↓
17  Drift, uncertainty, or failure causes frontier escalation
```

The result is not merely:

> AI edited a file.

The intended result is:

> A known principal performed a specific action inside an exact mission and scope, under a known constitution and policy, using a narrow capability, inside a controlled environment, produced inspectable evidence, passed a declared verification standard, and remained reversible by the human.

---

## Where each step stands on 2026-12-22

| Steps | State |
| --- | --- |
| 1 | Goals come mostly from the chief reviewer's audits. The human has written 12 of 167. |
| 2 to 7 | Run in GAGOS's hourly work. The clerk's model sometimes times out on the laptop. |
| 8 | Mostly one standing signature: scoped, capped per day, expiring, revocable. |
| 9 to 11 | Run. Workers act in a masked copy, tests run in a sealed container, and two reviewers from two providers must both accept. |
| 12 | Runs as a pull request. The human merges. |
| 13 | A repair was promoted with a checkpoint once, on 2026-10-19, in a side copy. |
| 14 and 15 | 10 successful trajectories recorded; 5 mission skills activated under a standing envelope. |
| 16 and 17 | Not in real work yet: no recorded reuse of a mission skill, and so no escalation from one. |

The evidence and its dates are in [HONEST_STATE.md](../../HONEST_STATE.md).
