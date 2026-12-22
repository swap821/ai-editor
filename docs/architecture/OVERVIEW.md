# GAGOS: architecture, roles and organs

Moved from the README on 2026-12-22. [Back to the README](../../README.md).

## Architecture

GAGOS separates **human authority**, **deterministic governance**, **local coordination**, **frontier intelligence**, **bounded execution**, and **verified learning**.

```mermaid
flowchart TD
    HUMAN["👑 Human Sovereign<br/>Purpose · Taste · Approval · Correction · Veto"]

    CONTROL["Sovereign Control Plane<br/>Identity · Constitution · Policy · Scope · Capabilities<br/>Privacy · Budgets · Emergency Stop · Audit"]

    REPRESENTATION["Human Representation Layer<br/>Goal · Constraints · Project Context · Approved Preferences<br/>Corrections · Uncertainty · Communication Style"]

    CLERK["Local AI Clerk<br/>Classify · Structure · Redact · Prepare · Route · Abstain<br/>Explain · Record Provenance · Reuse Verified Skills"]

    GATEWAY["Constitutional Intelligence Gateway<br/>Privacy · Model Qualification · Routing · Cost · Health<br/>Context Minimisation · Secret Protection · Provenance"]

    LOCAL["Local Inference<br/>Ollama Clerical Models"]

    FRONTIER["Frontier Cloud Intelligence<br/>Claude · GPT · Gemini · Bedrock"]

    COUNCIL["Queen Council + Worker Foundry<br/>Permanent Deliberative Organs · Temporary Mission Workers<br/>Plan · Critique · Research · Build · Inspect · Test"]

    EXECUTION["Isolated Execution Plane<br/>Staged Workspace · Tool Limits · Resource Limits<br/>No Implicit Authority · No Silent Host Fallback"]

    PROOF["Proof, Promotion and Recovery<br/>Evidence · Verification · Checkpoint · Promotion · Rollback"]

    LEARNING["Memory and Learning<br/>Verified Trajectories · Candidate Skills · Human Activation<br/>Local Reuse · Confidence · Demotion · Escalation"]

    MIRROR["Living Mirror<br/>Truthful Operational State · Approvals · Evidence · Health"]

    HUMAN --> CONTROL
    CONTROL --> REPRESENTATION
    REPRESENTATION --> CLERK
    CLERK --> GATEWAY

    GATEWAY --> LOCAL
    GATEWAY --> FRONTIER

    LOCAL --> COUNCIL
    FRONTIER --> COUNCIL

    COUNCIL --> EXECUTION
    EXECUTION --> PROOF
    PROOF --> LEARNING
    LEARNING --> MIRROR
    MIRROR -. "Human judgement and control" .-> HUMAN
```

### Authority model

| Layer | Responsibility | Authority |
|---|---|---|
| **Human Sovereign** | Goals, values, correction, approval, and veto | Final |
| **Control Plane** | Identity, policy, privacy, scope, and capabilities | Deterministic |
| **Local Clerk** | Classification, preparation, routing, and explanation | Advisory |
| **Frontier Models** | Advanced reasoning and candidate solutions | Advisory |
| **Queen Council** | Permanent specialist deliberation | Advisory |
| **Temporary Workers** | Mission-bound research, coding, testing, and inspection | Bounded |
| **Executor** | Performs specifically authorised effects | Exact capability only |
| **Verification Authority** | Determines whether evidence satisfies requirements | Deterministic |
| **Memory Authority** | Controls provenance, promotion, contradiction, and reuse | Governed |
| **Living Mirror** | Displays real operational state | Observational only |

---

## The Local Clerk and Frontier Brains

GAGOS does not assume that a small local model can replace frontier intelligence.

A compact model running through Ollama is intended to act as a **local clerk**, not as the system’s supreme brain.

### Local clerk responsibilities

The clerk may:

- Classify requests
- Extract structured information
- Prepare briefings for stronger models
- Select previously verified skills
- Check whether context is complete
- Summarise model disagreement
- Validate structured output
- Explain routing decisions
- Abstain when a task exceeds its qualified role
- Escalate difficult work to frontier intelligence

The clerk receives no unrestricted shell, filesystem, Git, network, or mutation authority.

### Frontier-model responsibilities

Powerful cloud models may provide:

- Complex reasoning
- Architecture analysis
- Code generation
- Security critique
- Research
- Alternative approaches
- Failure diagnosis
- Candidate procedures
- Constitutional criticism

Their intelligence may exceed the local model’s or the human operator’s in a particular domain.

Their authority remains zero by default.

### GAGOS responsibilities

GAGOS governs the relationship between them:

```text
The local clerk coordinates.

Cloud models contribute powerful intelligence.

Deterministic services enforce authority.

The human remains sovereign.
```

---

## Major System Organs

### Sovereign control plane

The deterministic control spine manages:

- Operator identity
- Device and session context
- Constitution and policy
- GREEN, YELLOW, and RED classifications
- Exact capabilities
- Scope enforcement
- Privacy rules
- Resource and cost budgets
- Emergency stop
- Audit and revocation

### Human representation

The system maintains a structured, correctable interpretation of:

- Human goal
- Desired outcome
- Constraints
- Explicit decisions
- Project context
- Approved preferences
- Assumptions
- Unknowns
- Communication style

Interpretation remains advisory.

It does not grant authority or establish external truth.

### Constitutional intelligence gateway

Every local or cloud model call is intended to pass through a governed boundary responsible for:

- Context minimisation
- Secret scanning and redaction
- Privacy classification
- Provider eligibility
- Model qualification
- Cost and budget checks
- Health and availability
- Fallback policy
- Request and response provenance

### Queen Council

Permanent specialist organs support:

- Planning
- Security
- Memory
- Testing
- Routing
- Reflection
- Critique
- Project understanding

Queens deliberate and constrain work.

They do not receive unrestricted execution authority.

### Temporary Worker Foundry

Temporary workers are created for bounded missions such as:

- Research
- Coding
- Testing
- Inspection
- Debugging
- Review

They receive limited context, scope, tools, time, and resources.

They return evidence and then dissolve.

### Isolated execution plane

Approved mutations are intended to cross one execution boundary into a staged workspace with:

- Explicit project scope
- Resource limits
- Bounded output
- No network by default
- No secret access by default
- Process-tree termination
- No silent fallback to unrestricted host execution

### Evidence and verification

GAGOS distinguishes model claims from authoritative evidence.

Verification may include:

- Tests
- Builds
- Type checks
- Linting
- Security scans
- File and workspace digests
- Structured execution receipts
- Target-specific verification strength
- Post-promotion checks

### Provenance-aware memory

Memory types remain distinct:

- Working memory
- Conversation state
- Episodic memory
- Semantic retrieval
- Verified facts
- Project knowledge
- Procedural skills
- Mistake memory
- Reflection lessons
- Development curriculum
- Advisory swarm patterns

Memory records retain source, confidence, verification status, contradiction, and supersession lineage.

### Frontier-to-local learning

A successful cloud-assisted workflow can become locally reusable only through:

```text
frontier proposal
→ governed mission
→ execution evidence
→ authoritative verification
→ successful promotion
→ expert trajectory
→ candidate skill
→ human activation
→ qualified local reuse
```

Failure, environment drift, policy changes, or contradictory evidence can reduce confidence, suspend, or revoke the skill.

### Emergency control and recovery

The system is designed to support:

- Capability revocation
- Queued-mission cancellation
- Active-worker termination
- Autonomy disablement
- Evidence preservation
- Persistent emergency-stop state
- Checkpointing
- Promotion rollback
- Crash-safe resumption

### Truthful Living Mirror

The frontend is intended to behave as the system’s body—not as fictional AI animation.

Operational states such as:

- Listening
- Deliberating
- Waiting for approval
- Executing
- Verifying
- Blocked
- Repairing
- Recovering
- Learning
- Resting

must originate from canonical backend state or be clearly labelled as ambient presentation.

---

## Repository Structure

```text
ai-editor/
│
├── aios/
│   ├── api/                 # FastAPI routes and application adapters
│   ├── application/         # Authorities and use-case orchestration
│   ├── council/             # Permanent Queen Council runtime
│   ├── core/                # Model selection and core coordination
│   ├── domain/              # Typed missions, evidence, learning, capabilities
│   ├── infrastructure/      # Persistence, migrations, provider adapters
│   ├── memory/              # Episodic, semantic, factual, and skill stores
│   ├── policy/              # Constitution and deterministic policy
│   ├── runtime/             # Cortex, workers, budgets, and execution support
│   └── security/            # Security gateway and protected control spine
│
├── frontend/
│   └── src/
│       ├── components/      # Shared interface components
│       ├── superbrain/      # Living 3D organism and reaction system
│       └── workbench/       # Conversation, files, code, and governance
│
├── tests/                   # Unit, integration, adversarial, and release tests
├── tools/                   # Audit, qualification, and proof utilities
├── docs/                    # Architecture, plans, ADRs, and operations
├── release/                 # Explicitly labelled release evidence and fixtures
├── .aios/                   # Builder continuity and convergence ledgers
└── docker-compose.yml       # Local control-plane and service topology
```
