# The daily backend

*2026-10-29, the operator's ask: "make the daily animal boring".*

The daily backend is started by one tool, with every setting the operator has chosen.
Before this, the settings lived in an agent's scratch script, and a backend started any other way failed silently:
- its scope identity differed, so every reflex he had earned stopped matching;
- or the live learning key was missing, so an activation could not be signed;
- or it inherited his user-wide `AIOS_ROUTER_CLOUD_TASKS=reasoning,coding`, so a coding turn on `auto` went to the cloud first.

## Use

From the repository root, in PowerShell:

```
.venv\Scripts\python.exe tools\daily_backend.py up       # start, then check
.venv\Scripts\python.exe tools\daily_backend.py check    # would each reflex serve?
.venv\Scripts\python.exe tools\daily_backend.py status
.venv\Scripts\python.exe tools\daily_backend.py down
.venv\Scripts\python.exe tools\daily_backend.py seal     # once, the operator's act: see "The signed record"
```

`up` does the following, in order:
0. Makes sure the face answers (see "The face" below). This comes first because the face does not depend on the backend, and a refusal in the steps below must not leave him without one.
1. Starts Ollama if it is down, and Docker Desktop if it is not reachable.
2. Refuses if the sandbox image for the current `requirements.txt` is not built, and prints the build command.
3. Reads the keys it needs from Windows Credential Manager, in memory only.
4. Starts the executor service on :8081 and the backend on :8000, writes `data/services/daily.json`, and runs `check`.

## The face

*2026-11-03, the operator's ask: "plz honestly do all than we will be ready for D14".* The frontend dev server on :5173 used to be started by hand, so after a reboot it was simply gone.

Since 2026-12-27 the face is a finished program and no longer Vite's workshop. The workshop exchanged pieces of the page while it was open, each time a merge changed the face. `up` builds the face when its files changed (about 5 seconds, up to 1.3 GB of memory for them), beside the one that is served, and puts it in place whole, in `data/services/face`. A page that is open stays as it is, and its parts are served for three more days. When the backend is back after the update, the page sees that a newer face is served and loads itself anew, as soon as nobody has touched it for a minute, GAGOS is not answering, and no result or window is open (`frontend/src/workbench/hooks/useNewerFace.js`). The conversation stays (`useKeptConversation.js`).

| Command | What it does about the face |
|---|---|
| `up` | Builds the finished face when its files changed. If `http://localhost:5173` does not answer, starts `vite preview` on it from `frontend/`: no window, detached, output to `data/services/frontend.log`. Records its pid under `face` in `data/services/daily.json` and reports it. If something already answers, it leaves it alone and says so; a server he started by hand is not recorded as ours. A workshop this tool started gives way to the finished face when nobody uses GAGOS. What cannot be built leaves the face from before, and where there is none, or the finished one does not answer, the workshop starts (`npm run dev -- --port 5173 --strictPort`). If `frontend/node_modules` is missing it starts nothing and says to run `npm ci` (never `npm install`). |
| `status` | Prints the face's health, and the pid when this tool started it. |
| `down` | Stops only a face this tool started, the whole process tree. It does so only while that face still answers: a pid recorded before a reboot may belong to another process by now. |

The face's start does not change `up`'s exit code or anything about the backend: a face that is not up is reported, and the backend's own result decides the exit code.

The watchdog task `\GAGOS\backend` already runs `up` every 15 minutes, so the face now comes back after every reboot and after any crash, with no change to his scheduled tasks. `--strictPort` makes a busy :5173 a visible failure in `frontend.log` instead of a silent move to :5174.

## After the operator's merge

`up` runs every 15 minutes, and since 2026-12-23 it also brings this checkout to master by itself: the operator merges, and nobody has to write "merged" any more. It takes the merge (`--ff-only`), stops the backend it started, starts the new code in a new process, and tells the operator "Your merge is live: ..." as a Windows notification. Before it says so it looks at the face in a headless browser (`tools/face_check.py`, up to a minute) and adds what is wrong when the being is not there.

It waits for the next quarter-hour while

- GitHub has not passed the required checks (the pull request's own count for its merge, when the files are the same);
- GAGOS works its hour (`data/gagos_daily/job.lock`), or the hour begins within 12 minutes;
- GAGOS was used in the last 10 minutes, or a permission is open;
- Docker does not answer, or more than 3 minutes of this run are gone: the scheduled starter ends a run after 15, and an update with its undoing takes up to 11.

This is asked again right before anything changes, because GitHub's answer takes a while.

It leaves the step to a person when files were changed here by hand, when master does not continue what runs here, or when something must be installed or built first (`requirements*.txt`, `package-lock.json`, a Dockerfile). The operator is told so once, and the reason stands in `data/services/gagos_backend_job.log` as `master: ...`. When git refuses the merge (an untracked file is in the way), nothing is stopped, the operator is told, and it is not tried again.

A merge that does not start is undone with `git reset --keep` (which refuses rather than lose a change), what ran before starts again, and the operator is told. The same merge is not tried twice (`refused_master` in `daily.json`); the next one is.

What an update is about to do is written down first (`updating` in `daily.json`). When a power cut ends it halfway, the next `up` finishes it: the new code is started if it is here already, and undone if it does not answer.

## The signed record

GAGOS writes what matters into one signed record (`data/aios_audit.db`), entry upon entry, each with the hash of the one before. Until 2026-12-27 it could not be proven: its first 351 entries are older than the signatures, and every process after them signed with a key it threw away. A record that is always red tells nobody when somebody really changes it.

`seal` draws a line. It runs only in the operator's own terminal, asks for the word `seal`, and then

1. makes the key `AIOS_AUDIT_PRIVATE_KEY` inside Windows' key store, when there is none; nobody sees it;
2. stops the backend, which would go on signing with a key of its own;
3. keeps the old record, every entry, as `aios_audit.sealed-<when>.db`, read-only;
4. begins the new one. Its first line says which file was closed, how many entries it holds, the digest of all of them, and what was wrong with it;
5. starts the backend again, with the key.

If anything fails on the way, the old record is back in its place. The frozen logger is unchanged; the line is `aios/operations/audit_seal.py`.

From there on:

- GAGOS signs one line for each of its hours: every goal, mission, change, review, delivery and merge its ledger gained since the line before (`tools/gagos_daily_parts/record.py`). An hour that fails before its line is in the next one.
- The health watch asks once a day whether every entry stands as it was written, the closed files included, and rings when one does not.
- The morning message names the lines of the day before as proof.
- Claude Code and Codex are started without any of GAGOS's keys.

Every process that writes into the record needs the key: the backend and the hour take it from the key store. A line under any other key breaks the record. It can then be closed the same way, and what was wrong stands in the next one's first line for good: nothing is hidden by it.

What it does not protect against: somebody who holds the operator's own Windows login can use the key too. Only a digest kept outside this laptop helps there.

## What it sets

| Setting | Value | Decided |
|---|---|---|
| `AIOS_SCOPE_ROOTS` | `training_ground;lab;work`, in that order | 2026-10-28 (`WORK_SCOPE.md`) |
| `AIOS_TASK_SCOPE` | `work\things`: what he asks for that is not GAGOS itself is made there | 2026-12-27; `work\ai-editor` from 2026-10-29 |
| `AIOS_CONTAINER_IMAGE` | `aios-verify:<first 12 of the sha256 of requirements.txt followed by Dockerfile.verify>` | 2026-10-28; the recipe since 2026-12-08 |
| `AIOS_EXECUTOR_TIMEOUT_S` | `120` | 2026-10-28 |
| `AIOS_REPLAY_APPROVED_COMMANDS` | `1` | 2026-10-19 |
| `AIOS_ROUTER_CLOUD_TASKS` | `reasoning,coding`, his own user-wide choice; `--cloud-tasks ""` keeps every turn local | 2026-11-03 |
| `AIOS_PLAN_CLAUDE_MODELS` | `claude-sonnet-5-5,claude-haiku-5-5`, through Claude Code on his plan | 2026-11-03 |
| `AIOS_PLAN_CODEX_MODELS` | `gpt-6.1-sol,gpt-6.1-terra,gpt-6-luna`, through Codex on his plan | 2026-11-03 |
| `AIOS_PLAN_JOB_MODEL` | `claude-opus-5-5`: it chooses which files a job of his touches (`aios/operations/job_scout.py`), and nothing else | 2026-12-27 |

`AIOS_ROUTER_CLOUD_TASKS` is always set by the tool, so a value inherited from the user environment never decides where a turn goes.

On 2026-11-03 the operator connected his own plans to the counter ("connect codex models to counter also and C"; `aios/core/plan_cli.py`). Reasoning and coding turns on `auto` may now go to them; general and fast turns stay local. Opus is left out: it would spend the plan he shares with his own sessions fastest.

The user-wide `reasoning,coding` still reaches every other process he starts. Removing it is his choice:

```
[Environment]::SetEnvironmentVariable('AIOS_ROUTER_CLOUD_TASKS', $null, 'User')
```

Separately, Bedrock is no longer offered when no credential could sign a request (`aios/core/bedrock.py::credentials_available`). With `auto` opted into the cloud and no AWS key loaded, a turn now goes straight to the local model, and no Bedrock attempt is made or ledgered.

## The audit key

The audit chain signs every entry with `AIOS_AUDIT_PRIVATE_KEY`. Until it is stored, the following holds:
- Every backend start signs with a throwaway key. The daily backend's log says so: "ephemeral Ed25519 key pair".
- The frozen audit logger's trust anchor is the public half of this seed, so without the seed there is no anchor, and the live chain can never verify.
- Until 2026-10-29 the keystore did not even know the name.

Now `up` loads it when it is stored. Storing it is the operator's act:

```
.venv\Scripts\python.exe -m aios.launcher keys generate AIOS_AUDIT_PRIVATE_KEY
```

From then on, new entries are signed by one key that survives restarts.

The entries already written stay unverifiable: 351 unsigned June entries, and the rest signed by throwaway keys. Fixing those is the operator-signed epoch boundary in `docs/security/PROPOSAL_AUDIT_EPOCH_BOUNDARY.md`. That proposal changes frozen code, so it is his decision.

## What `check` says, and what to do

`check` is read-only and calls no model. It asks `Cerebellum.readiness`, under the scope binding the backend uses, whether each learned reflex would serve its own request now. It exits 0 only when at least one reflex is ready and the sandbox image is present.

| Reason shown | Meaning | What brings it back |
|---|---|---|
| `not applicable: ...` (a scope) | The backend runs under a different scope identity from the one the reflex was earned in | Start the backend with this tool |
| `would ask for approval: replay of approved commands is off` | Started without `AIOS_REPLAY_APPROVED_COMMANDS=1` | Start it with this tool |
| `would ask for approval: no approval of exactly this command ...` | No recorded approval of that exact command, by him, in this workspace | Approve that exact command once in a normal turn |
| `stale, and the first matching turn will withdraw it` | A file the skill touches changed since he activated it | Review the change, then re-activate with `tools/activate_skills.py`, **before** the matching request. A matching turn withdraws it, and after that only re-activation brings it back |
| `its skill is not active ...` | The skill was suspended or retired | Re-activate it; that is his act |
| `... is RED here` | The command is refused outright | Nothing; RED is never replayed |

Since 2026-12-27 the four reflexes earned in `work/ai-editor` say `not applicable`: they run tests of that old copy, and work no longer happens there. `check` therefore exits 1 until a reflex is earned in `work/things`. Whether an update to master holds is judged by the backend's own answer, not by `check`.

## Proving it

- **Earning:** a reflex is earned on a real test with the operator's proof script, run as `--target tests/<file>`: three approved turns, his activation, then a request served with zero model calls.
- **Serving:** `--serve-only --target ...` proves already-earned reflexes still serve after a restart.
- **Records:** the exact bytes of each script he runs are committed with its record under `docs/learning/`.
