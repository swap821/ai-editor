# Face UI live re-capture, 2026-12-13/14 (organs 20, 48, 49, 51)

Captured on the operator's laptop against his running backend and face. The
face is the Vite dev server at http://localhost:5173/, served from the live
checkout.

- **State 1** (signed out): 2026-12-13T20:33:36Z, backend code
  `fccfa7b3e5716a9c49f76593e2f94c798fc70e1f`.
- **States 2 and 3, and the Sovereign State panel:** 2026-12-14T03:39-03:41Z,
  backend code `8d9bfc05d462cf65c6a96febd2c7b6187b1cc0d5`. The backend was restarted on that
  code at 03:23Z.

**What differs between the two commits.** No file under `frontend/src` differs
between them (`git diff --stat fccfa7b3 8d9bfc05 -- frontend/src` is empty).
The backend's changes are in GAGOS's daily-work ledger and writer prompt and in
the mission envelope (`aios/maintenance/daily_work_parts/ledger_writes.py`,
`proposing.py`, `aios/domain/capabilities/envelope.py`). None is in the
session, mirror or Sovereign State routes.

**What the face served.** Its packages were those installed for the
`fccfa7b3` lockfile: `npm ci` had not been run in the live checkout after
#891 and #892 bumped `frontend/package.json` and `package-lock.json` (`motion`
14 to 15, `jsdom`, `lucide-react`, `react-resizable-panels` and others). So the
source was master's, but the dependencies were the previous lockfile's.

## How it was captured (the boundary)

- **The browser:** GAGOS's own journey Chrome (`tools/gagos_journeys.py`), a
  real, headed window on the operator's desktop, in GAGOS's journey profile,
  not headless.
- **The sign-in:** the operator signed in himself in that window. No credential
  was typed by an agent.
- **What the agent did:** the page was read through Chrome DevTools on
  127.0.0.1 (DOM text only). The agent clicked only view controls, each matched
  by its exact text, behind a guard refusing any control whose text reads as
  an action:
  - the sovereign-bond panel's close (✕);
  - "Governance" in the expert Workspaces menu;
  - the dashboard's "Sovereign State" tab.

  It never clicked Approve, Allow, Accept, Reject, Revoke, Rotate session,
  Release session or Emergency stop, and typed nothing.
- **The disconnected state** was made by emulating the browser tab offline
  (`Network.emulateNetworkConditions`), not by stopping the backend, which
  kept serving GAGOS throughout. To the page this is the backend being
  unreachable.
- **Operator ids** are replaced by `operator:<id>`.

## The three states (organs 20 and 48)

== state 1 (signed out) 2026-12-13T20:33:36+00:00 backend code fccfa7b3
GAGOS has no live state to show; the organism is in its resting view.
Skip to the chat
GAGOS has no live state to show; the organism is in its resting view.
reachable
approval protected
Sign in
How you work
Guided
Expert / Mirror
Guided front door
Focus
Transcript
EN
Emergency stop
Details
Not signed in
More connection details
Try again

== state 2 (signed in, connected) 2026-12-14T03:39:27+00:00 backend code 8d9bfc05
{"status": "GAGOS is working.\nSkip to the chat\nGAGOS is working.\nauto\nsupervised\nsovereign\noperator:<id>\nHow you work\nGuid", "liveProjectionReady": true, "signedIn": true, "offlineBadge": false}
GAGOS is working.
Skip to the chat
GAGOS is working.
auto
supervised
sovereign
operator:<id>
How you work
Guided
Expert / Mirror
Full operational mirror
Focus
Transcript
EN
Chat: LOCAL
SWARM
▣ ORGANS · forge (Ctrl+`)
×
Emergency stop
Details
Conversation
WORKSPACES
Live projection ready
More connection details

== state 3 (browser tab emulated offline; backend kept running) offline at 2026-12-14T03:39:36+00:00, restored at 2026-12-14T03:40:01+00:00
before: {"status": "GAGOS is working.\nSkip to the chat\nGAGOS is working.\nauto\nsupervised\nsovereign\noperator:<id>\nHow you work\nGuid", "liveProjectionReady": true, "signedIn": true, "offlineBadge": false}
offline +5s: {"status": "GAGOS is working.\nSkip to the chat\nGAGOS is working.\nauto\nsupervised\nsovereign\noperator:<id>\nHow you work\nGuid", "liveProjectionReady": true, "signedIn": true, "offlineBadge": false}
offline +25s: {"status": "GAGOS is showing a last-known picture; current state is not confirmed.\nSkip to the chat\nGAGOS is offline\nGAGOS", "liveProjectionReady": false, "signedIn": true, "offlineBadge": true}
restored +15s: {"status": "GAGOS is working.\nSkip to the chat\nGAGOS is working.\nauto\nsupervised\nsovereign\noperator:<id>\nHow you work\nGuid", "liveProjectionReady": true, "signedIn": true, "offlineBadge": false}

## Sovereign State, connected (organs 49 and 51)

Read at 2026-12-14T03:41:02+00:00, backend code `8d9bfc05d462`, with the
"Sovereign State" tab selected and the face showing "Live projection ready".
The panel's whole text is in `sovereign-state-connected.txt`. Read from it:
- **Constitution & emergency stop:** OPERATIONAL (version 1, 6 foundation
  laws, stop clear, stop reason unavailable).
- **Pending approvals:** 0 pending ("never exposes a usable bearer token").
- **Provider health:** 0 observed this process; no never-called provider is
  shown as healthy.
- **Isolated executor:** configured yes, reachable yes, runtime docker.

## Found in the same session (not evidence for these organs)

- **Slower offline signal.** At 5 s offline the face still showed "Live
  projection ready" with no offline badge. By 25 s it showed the offline badge
  and "GAGOS is showing a last-known picture; current state is not confirmed."
  On 2026-11-22 the badge was up within 5 s. The signal is right but slower.
  Between 5 and 25 s it was not sampled, so the exact delay is unknown.
- **After sign-in.** On 2026-11-22 the mirror transport stayed "connecting"
  after sign-in until a reload. This time the agent did not see the sign-in
  moment, so it cannot say whether that recurred. When the agent first read
  the page, the face showed "Live projection ready".
