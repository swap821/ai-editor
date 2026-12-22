# Checking GAGOS, and what a green check means

Moved from the README on 2026-12-22. [Back to the README](../../README.md).

## Verification

README claims are weaker than executable evidence.

### Backend

```bash
python tools/thesis_audit.py
python -m pytest -q
python -m pytest -q \
  --cov=aios \
  --cov-report=term-missing \
  --cov-report=xml \
  --cov-fail-under=85
```

### Frontend

```bash
cd frontend
npm run typecheck
npm run lint
npm run test:coverage
npm run build
```

### Release declaration

```bash
gagos v1-check --json
gagos v1-check --strict
```

### Evidence rules

- Do not publish old test counts as current truth.
- Do not label fixtures as live evidence.
- Do not claim a provider was tested when it was mocked.
- Do not claim isolation when execution occurred on the host.
- Do not claim rollback without verifying restored state.
- Do not declare a subsystem complete merely because a class exists.
- Pin runtime proof to the exact commit that produced it.

---

## Proven by a runnable check

Each row names the check. The check is the claim.

| Claim | Check |
| --- | --- |
| Container containment holds against a real daemon: the repo root is mounted read-only and only declared scope roots are remounted writable | `AIOS_EXECUTOR_INTEGRATION=1 python -m pytest -rs tests/test_container_containment_integration.py` — runs on every push in `release-authority`; 4 passed, 0 skipped on `9381121` |
| The control plane never receives the Docker socket; only the private Executor Service holds it, by design, and accepts structured jobs alone | `AIOS_EXECUTOR_INTEGRATION=1 python -m pytest tests/test_executor_integration.py` — runs on every push in `release-authority` |
| A ratified constitutional amendment changes enforced behaviour, including at worker spawn | `pytest tests/adversarial/test_control_consistency.py tests/test_governance_red_team_corpus.py` |
| The audit chain rejects a forged key, a stripped signature, and total erasure | `pytest tests/adversarial/test_audit_key_trust.py` |
| Known attacks against every governed boundary stay closed | `python -m pytest tests/adversarial/ -q` — 486 passed, 0 failed on `9381121` |
| Every production model call passes the one gateway: only the provider adapters can reach a model, each records before it sends, a call that passed no entrance is refused before it leaves, and only the gateway can open an entrance (organ 32 green since 2026-10-29, `docs/ONE_GATEWAY.md`) | `pytest tests/test_gateway_enforcement.py tests/test_model_calls.py`; the real-app drive `python tools/model_call_inventory.py` — 74 calls, all gated, with refusing on |

Green here means those specific checks pass. It does not mean the boundary
resists attacks nobody has written yet.

---

## Security Model

GAGOS assumes that:

- Model output may be incorrect or malicious
- Retrieved context may contain prompt injection
- Generated commands may be unsafe
- Provider responses may contain unsupported claims
- Memory may become stale or contradictory
- Approval capabilities may be replayed or tampered with
- Workers may exceed intended scope
- Frontend state may become disconnected from backend truth
- A successful process exit may still be insufficient evidence

Defences include:

- Deterministic policy classification
- Scope locking
- Protected foundation paths
- Secret scanning and redaction
- Prompt-injection detection
- Exact capability binding
- One-use capability consumption
- Rate limiting
- Staged workspaces
- Private execution boundaries
- Verification-strength requirements
- Promotion authority
- Rollback
- Tamper-evident provenance
- Emergency stop
- Fail-closed unknown state

### Adversarial regression suite

Every defence above is asserted by an attack, not by a description of itself.
`tests/adversarial/` holds eleven files, one per boundary, run as part of the
ordinary suite:

```bash
python -m pytest tests/adversarial/ -q
```

Measured on `1c8addf1` (2026-08-31): **486 passed, 0 failed.**

| File | Boundary under attack |
| --- | --- |
| `test_gateway_bypass.py` | Constitutional intelligence gateway |
| `test_sandbox_escape.py` | Isolated execution plane |
| `test_path_containment.py` | Scope lock and protected foundation paths |
| `test_secret_detection.py` | Secret scanning and redaction |
| `test_cloud_privacy.py` | Cloud transmission boundary |
| `test_api_security.py` | HTTP surface, capability binding, replay |
| `test_audit_integrity.py` | Tamper-evident provenance |
| `test_audit_key_trust.py` | Trust anchor of the audit chain |
| `test_autonomy_safety.py` | Autonomy ceiling and approval requirement |
| `test_control_consistency.py` | Agreement between layers that both decide |

#### What a green run means, and what it does not

Each case here is a **reproduction of an attack that once worked**, reduced to a
test at the boundary it defeated. Recent additions came from a single campaign:
a sandboxed command that could write the frozen security spine that judges it;
an audit verifier that trusted verification keys stored in the database it was
verifying, and its two siblings (signature stripping, total erasure); an
authorisation grant that outlived the turn that earned it; and a ratified
constitutional amendment that never reached the worker spawner.

So the suite is a **regression benchmark**. Green means those specific attacks
are closed and stay closed — the day one reopens, this goes red loudly, with the
reproduction attached.

It is deliberately **not** published as an "attack success rate", and the number
above should not be read as one. A corpus derived from already-fixed bugs cannot
measure resistance to attacks nobody has thought of yet; scoring 0% against it is
close to tautological. Its value is in the failing case, not the passing one.

Two further limits, stated rather than buried:

- Container-backed containment tests need a live Docker daemon
  (`AIOS_EXECUTOR_INTEGRATION=1`); without one they assert the constructed
  argv rather than a real boundary.
- `test_control_consistency.py` exists because differential testing — asking
  whether two layers that both decide actually agree — found two containment
  escapes that roughly 450 payload-style attacks had missed. Payload coverage
  and structural coverage are not substitutes for each other.

Security reports should describe the exact threat, boundary, reproduction, and evidence.

See [SECURITY.md](../../SECURITY.md) for reporting guidance.
