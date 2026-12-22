# Installing and configuring GAGOS

Moved from the README on 2026-12-22. [Back to the README](../README.md).

> No one outside this repository has run this on a clean machine yet. If a step
> fails for you, please open an issue.

## Step by step

### Requirements

- Python 3.11 or newer
- Node.js 20.19 or newer in the 20 line, or 22.12 or newer (Vite's own requirement)
- Git
- Optional: Ollama for local models
- Optional: Docker Desktop for isolated-executor development

### 1. Clone

```bash
git clone https://github.com/swap821/ai-editor.git
cd ai-editor
```

### 2. Create the backend environment

#### Windows PowerShell

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
```

`py -3` uses your default interpreter. Any Python 3.11 or newer works --
`requires-python` is `>=3.11`, and 3.12 is verified end to end. `py -3.11`
pinned the exact version and fails outright when 3.11 is registered under a
non-standard tag (for example a uv-managed runtime), even though a usable 3.11
is installed.

#### Linux or macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
```

Any Python 3.11 or newer works; `python3.11` fails on a machine that has a
supported 3.12 or 3.13 but no 3.11.

#### Or use the installer

```bash
scripts/install.sh              # Linux / macOS
./install.ps1                   # Windows PowerShell
```

Either one creates the venv, installs the project, writes a `.env` with a
freshly generated `AIOS_VERIFICATION_AUTHORITY_KEY`, and runs the health check.
Doing that makes step 3 below unnecessary.

#### On a CPU-only Linux machine, add `--cpu-torch`

```bash
scripts/install.sh --cpu-torch
```

Measured 2026-09-07 in a clean container: on Linux, `torch>=2.0` resolves to the
**CUDA** build and pulls **~2.96 GB** of NVIDIA libraries -- cudnn 651 MB,
cublas 543 MB, triton 248 MB and a dozen more -- that a machine without an
NVIDIA GPU never loads. This project pins `faiss-cpu`, so CPU is the intended
target. The flag installs the CPU wheel first, from
`https://download.pytorch.org/whl/cpu`.

Windows already resolves to a CPU build, so the flag is Linux-facing.

### 3. Configure the environment

The repo ships a `.env.example` documenting every setting:

```bash
cp .env.example .env
```

Then generate the one value that is genuinely required:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Put it in `.env` as `AIOS_VERIFICATION_AUTHORITY_KEY`. Council missions and the
verification integrity chain refuse to run without it -- minimum 32 characters,
and known placeholder values are rejected deliberately.

To **apply** changes to a project (maintenance repairs, promotion), two more
keys are required, generated the same way and each different:
`AIOS_PROMOTION_AUTHORITY_KEY` and `AIOS_CHECKPOINT_AUTHORITY_KEY`. Without them
promotion refuses: it fails closed rather than signing rollback points with a
public default (fixed 2026-10-19, #523). The installers still write only the
verification key, so add these two yourself if you need repairs. Everything
else in `.env.example` is optional.

Note on the API edge (corrected 2026-09-06): this used to say that with no
`AIOS_API_TOKEN` set, unauthenticated **loopback** requests are served as the
operator. That was true, and measured: 39 of 68 privileged `GET` routes answered
200 to a caller holding no token, no cookie and no Origin.

It no longer is. Privileged reads now require a **bonded operator session** (the
Sovereign Bond ceremony in the UI). Re-measured against a fresh unbonded
instance:

```
6 of 59 probeable GET routes served    /api/v1/auth/session
                                       /api/v1/models/{auto,bedrock,gemini,local}
                                       /api/v1/mirror/governance  (self-censoring)
53 refused                             401
```

Two honest caveats. The refusal count reflects a **default-deny edge** rather
than 53 individual authorization decisions -- `/api/v1/no-such-route` returns 401
too. That is the better architecture, since it cannot be forgotten on route 54,
but the load-bearing claim is the numerator: only those six are served.
And this covers **reads**; what a process can do once it holds a real operator
credential is a separate question.

### 4. Optional local clerk model

Install Ollama, then pull a compact local model.

Example:

```bash
ollama pull granite3.2:2b
```

Configure it explicitly:

```env
AIOS_LLM_MODEL=granite3.2:2b
OLLAMA_HOST=http://127.0.0.1:11434
```

This is an example model, not a claim that every role or installation is already qualified.

Production roles should depend on actual qualification evidence.

### 5. Start the backend

```bash
python -m aios
```

The default local API address is:

```text
http://127.0.0.1:8000
```

### 6. Start the frontend

Open another terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite.

### 7. Claim the operator seat

Click **Sign in** and claim the seat (the Sovereign Bond). GAGOS allows one
operator and shows the credential once: keep it in a password manager. Until
you do this, it refuses your requests with 401.

---

## Configuration

The runtime configuration source is `aios/config.py`.

**Guardrails are never read from `.env`.** `AIOS_SCOPE_ROOTS`,
`AIOS_ROUTER_CLOUD_TASKS`, `AIOS_EARNED_AUTONOMY*` and `AIOS_MAX_RED_ACTIONS`
are frozen-core values (`aios/security/limits.py`), resolved from the real
process environment before `.env` is loaded, because `.env` is a file an agent
can write (`tests/test_guardrails_ignore_dotenv.py`). Set them in your own
environment, for example in PowerShell, persistently for your user:

```powershell
[Environment]::SetEnvironmentVariable("AIOS_ROUTER_CLOUD_TASKS", "reasoning,coding", "User")
```

then open a new terminal. In `.env` they do nothing.

Common settings include (the first and third blocks are guardrails, see above):

```env
# Explicit project scope
AIOS_SCOPE_ROOTS=training_ground;lab

# Local inference
AIOS_LLM_MODEL=granite3.2:2b
OLLAMA_HOST=http://127.0.0.1:11434

# Cloud-eligible task classes. Cloud egress is OFF by default: this ships
# empty, so nothing leaves the machine until you name a class here. Opting in
# still requires real provider credentials.
AIOS_ROUTER_CLOUD_TASKS=reasoning,coding

# Hard local-only posture. Same as the shipped default; set it explicitly to
# override a value inherited from the environment or an older .env.
AIOS_ROUTER_CLOUD_TASKS=""

# Worker limits
AIOS_SWARM_MAX_WORKERS=4
AIOS_COUNCIL_MAX_CONCURRENT_WORKERS=4

# Swarm cloud burst follows the same law since 2026-11-10: the runtime profile's
# swarm_cloud_burst (only AIOS_RUNTIME_PROFILE=autonomous allows it) AND the
# subtask's class named in AIOS_ROUTER_CLOUD_TASKS above. Its own switch,
# AIOS_SWARM_CLOUD_BURST, is retired and ignored.
# The ceiling over every metered cloud call, USD per month (refused past it).
AIOS_CLOUD_MONTHLY_USD=100

# Execution boundary
AIOS_APPROVED_EXECUTION_BACKEND=container

# Local API
AIOS_API_HOST=127.0.0.1
AIOS_API_PORT=8000
```

Cloud-provider availability does not automatically permit cloud transmission.

Privacy classification, operator policy, cost limits, provider health, mission constraints, and the security control plane must also allow the route.

> Never commit real credentials.
