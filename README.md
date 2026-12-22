<div align="center">

# GAGOS

## A Local-First Sovereign Intelligence Operating System

**Small local clerk. Powerful replaceable AI brains. Deterministic authority. Human sovereignty.**

[What it is](#what-gagos-is) ·
[What works today](#what-works-today) ·
[The finish line](#the-finish-line) ·
[Start it](#start-it) ·
[How it works](#how-it-works) ·
[Read more](#read-more)

</div>

---

> **How can a human safely use intelligence greater than their own without surrendering authority to it?**

## What GAGOS Is

**GAGOS — Governed Agentic Guided Operating System** — is one person's AI operating system. It runs on a single Windows laptop, and it has two halves:

- **The governor.** It decides which AI may take part, what each one may see, which files and tools are in reach, what needs a human's yes, and what counts as proof.
- **The companion.** A living 3D body you talk to. The aim is that it knows its own state, speaks first when something needs you, and gets on with its work in between.

The language model is **not** the operating system. Models supply intelligence, and any of them can be replaced. GAGOS keeps the authority, the memory and the evidence. The human keeps the last word.

GAGOS is also its own first project. Every hour it looks for work on its own code. AI workers write and test a change, two reviewers from two different providers must both accept it, and GAGOS opens a pull request. The human merges.

### The idea in four lines

| | |
| --- | --- |
| **Intelligence is not authority.** | Models may plan, propose and criticise. They may not authorise themselves. |
| **Proposal is not execution.** | Real effects need an exact scope, a narrow permission and an approved path. |
| **Model narration is not evidence.** | Tests, receipts and digests decide whether something worked, not a model saying so. |
| **Memory is not automatically truth.** | Trust is earned through evidence or a human's approval, and it keeps its source. |

---

## What Works Today

> **Alpha research prototype. Not production-ready, and not in daily use yet.**
>
> Checked on 2026-12-22 at `efee4bd6`. For anything newer, read [HONEST_STATE.md](HONEST_STATE.md), the project's dated log.

### Works

- **It improves itself, in small steps.** 82 of its own pull requests were merged between 2026-11-02 and 2026-12-22. 71% of the changes in them only touch tests.
- **Isolation holds against a real Docker daemon.** The project folder is mounted read-only, and only the declared work folders are writable. This is checked on every push.
- **Permissions are exact.** Each one is bound to a person, a mission and a payload, it expires, and it can be used once.
- **Attacks that once worked stay closed.** 504 tests in `tests/adversarial/` replay them. That is a regression suite, not proof against new attacks.
- **Every production model call goes through one gateway.** A call that skipped it is refused before it leaves the machine ([docs/ONE_GATEWAY.md](docs/ONE_GATEWAY.md)).
- **It can be rebuilt from a backup.** The one drill took 8 minutes, on 2026-10-19, on the same laptop.

### Doesn't work yet

- **It is slow to talk to.** With the laptop's own local model, a plain question takes about 50 seconds.
- **Learning has not paid off.** Five pre-registered experiments found no benefit from lessons or playbooks, and no harm ([docs/learning](docs/learning)). 19 of 93 learned skills are active, and none has been reused since 2026-10-30.
- **The code editor cannot save.** Ctrl+S only proposes an edit, and nothing picks the proposal up.
- **The cage does not cover the agents that build GAGOS.** Claude Code and Codex sessions work outside its gateway. A bridge for them exists, but it is not connected.
- **The living body is far from finished.** It has 3 of the 100 points on [its own acceptance list](docs/frontend/LIVING_BEING_ACCEPTANCE_LEDGER_2026-09-24.md).
- **Nobody outside this repository has checked it.** No other engineer has installed GAGOS, run a mission or reproduced its evidence. This is the largest untested claim in the project.

57 of GAGOS's 59 parts ("organs") meet their written checks. Read that number as "the checks pass", not as "the feature is good" or "someone uses it".

---

## The Finish Line

A part of GAGOS is complete only when it is:

```text
reachable
+ enforced
+ durable
+ observable
+ tested
+ integrated
+ live-proven
+ used
```

**Used** was added on 2026-12-22. Until then the list asked only for proof, and a thing can be fully proven and still help nobody.

From 2026-12-22 to 2027-01-21 there is one goal, and no new organ, experiment or ledger is added:

1. On 20 of the 30 days, GAGOS gives its human something they needed.
2. The human types the request below, and GAGOS does it from start to finish.

> Inspect the project, find the cause of a failing frontend test, repair it without modifying the backend, verify the result, and explain what was learned.

---

## Start It

You need Git, Python 3.11 or newer, and Node.js 20.19+ or 22.12+. [Ollama](https://ollama.com) runs the local model. Docker Desktop is needed only for isolated execution.

**1. Install.** In Windows PowerShell:

```powershell
git clone https://github.com/swap821/ai-editor.git
cd ai-editor
./install.ps1
ollama pull qwen2.5:3b
```

On Linux or macOS, run `scripts/install.sh` instead of `./install.ps1`. The installer creates `.venv`, installs GAGOS, writes a `.env` with a fresh key and runs a health check.

**2. Start the backend.**

```powershell
.venv\Scripts\python.exe -m aios
```

**3. Start the face**, in a second terminal:

```powershell
cd frontend
npm ci
npm run dev
```

**4. Claim the operator seat.** Open the address Vite prints, click **Sign in**, and claim sovereignty. GAGOS allows one operator and shows the credential once, so keep it in a password manager. Until you do this, it refuses your requests.

**Cloud egress is off by default.** `AIOS_ROUTER_CLOUD_TASKS` ships empty, so nothing leaves your machine until you name a task class there, such as `reasoning,coding`, and give a provider's key. These settings come from your system environment, not from `.env`:

```env
# Hard local-only: overrides any inherited value.
AIOS_ROUTER_CLOUD_TASKS=""
```

The swarm's cloud burst follows the same law: the runtime profile's `swarm_cloud_burst` must allow it as well (`AIOS_SWARM_CLOUD_BURST` is retired and ignored). Never commit real credentials.

The installer has not been run by anyone else on a clean machine yet. If a step fails for you, please open an issue. Manual steps, cloud models and every setting are in [docs/INSTALL.md](docs/INSTALL.md).

---

## How It Works

```text
you ask
  → the local clerk sorts the request
  → privacy rules decide what may leave the machine
  → a qualified model proposes a change
  → GAGOS writes a contract with an exact scope
  → you approve that authority
  → temporary workers act in an isolated copy
  → evidence comes back, and independent checks judge it
  → the result is promoted, or rolled back
  → what worked may become a skill the clerk can reuse
```

The full flow has 17 steps. This is where they stand on 2026-12-22:

| Steps | State |
| --- | --- |
| 1 to 12: goal, clerk, privacy, model, contract, approval, isolated work, evidence, checks, result | Run in GAGOS's hourly work. The approval is mostly one standing signature that is scoped, capped and expiring. |
| 13 to 15: rollback, saving a skill, activating it | Have run only a few times. |
| 16 and 17: the clerk reuses a skill, and escalates when it goes stale | Not in real work yet. |

All 17 steps are in [docs/architecture/MISSION.md](docs/architecture/MISSION.md). The diagram, the roles and the organs are in [docs/architecture/OVERVIEW.md](docs/architecture/OVERVIEW.md).

---

## The Laws

These are engineering constraints, not branding.

| Law | Invariant |
| --- | --- |
| **I** | The authenticated human is the final authority. |
| **II** | Intelligence never grants itself authority. |
| **III** | Models may propose actions but may not approve them. |
| **IV** | RED actions remain blocked even when requested persuasively. |
| **V** | Every side effect must be attributable to a principal and mission. |
| **VI** | Authority must be exact, narrow, expiring, revocable, and non-replayable. |
| **VII** | Cloud transmission requires deterministic privacy permission. |
| **VIII** | Untrusted work must not execute directly inside the control plane. |
| **IX** | Evidence must precede promotion and trusted learning. |
| **X** | Unknown or unavailable state must never be displayed as success. |
| **XI** | Cortex and frontend events may report authority but never create it. |
| **XII** | Important mutations must remain auditable and recoverable. |
| **XIII** | A model may propose constitutional change but may not ratify it. |
| **XIV** | The human may stop, revoke, correct, reject, and roll back. |

Known break on 2026-12-22, Law X: the council panel's **Approve & apply** button changes nothing and shows no error.

---

## What GAGOS Does Not Claim

GAGOS does not claim to solve model alignment, to make autonomous action safe in general, to replace an operating-system kernel or a frontier model, or to be ready for more than one operator. It has no formal verification or regulatory approval, and it is not safe for medical, military, financial or critical-infrastructure control.

The defensible claim is narrower:

> **GAGOS is a single-operator systems prototype demonstrating how powerful replaceable AI models can be governed through local constitutional control, bounded authority, isolation, provenance, verification, recovery, and human veto.**

---

## Read More

| Document | What it holds |
| --- | --- |
| [HONEST_STATE.md](HONEST_STATE.md) | The dated log of what is true, failures included |
| [docs/HISTORY.md](docs/HISTORY.md) | How it got here from 2026-06-01, with the claims that turned out wrong |
| [docs/INSTALL.md](docs/INSTALL.md) | Manual installation and every setting |
| [docs/architecture/OVERVIEW.md](docs/architecture/OVERVIEW.md) | Diagram, roles, organs, repository layout |
| [docs/architecture/MISSION.md](docs/architecture/MISSION.md) | The 17 steps and where each one stands |
| [docs/architecture/VERIFICATION.md](docs/architecture/VERIFICATION.md) | How to check it, the security model, what a green run means |
| [docs/architecture/PRINCIPLES.md](docs/architecture/PRINCIPLES.md) | The full thesis, development rules, open questions, contributing |
| [SECURITY.md](SECURITY.md) | How to report a security problem |

---

## Builder's Note

GAGOS began with one concern:

> Giving a powerful model more tools does not automatically create a trustworthy system.

I am not trying to outperform frontier AI laboratories or recreate their models.

The local model does not need to become the greatest intelligence. It needs to become a reliable clerk.

The cloud model does not need to become the sovereign. It needs to remain a replaceable expert.

The system does not need to trust either one blindly. It needs to preserve evidence, enforce authority, and remain accountable to the human.

---

<div align="center">

**Many models may think.**  
**Temporary workers may act.**  
**Evidence must return.**  
**Learning must be earned.**  
**Authority remains with the human.**

<br>

Built by **Kumar Swapnil** · Licensed under the [Apache License 2.0](LICENSE)

</div>
