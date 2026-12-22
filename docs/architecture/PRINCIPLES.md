# The thesis, the rules and the open questions

Moved from the README on 2026-12-22. [Back to the README](../../README.md).

## The Problem

Most agentic systems focus on increasing what a model can do:

```text
more reasoning
+ more tools
+ more memory
+ more autonomy
```

But greater intelligence does not automatically create legitimate authority.

A model may be better than its operator at coding, architecture, research, or analysis. That does not make it the owner of:

- The operator’s machine
- The operator’s data
- The operator’s project
- The operator’s risk tolerance
- The operator’s final goals
- Its own permissions

GAGOS starts from a different question:

> **How can a human safely use intelligence greater than their own without surrendering authority to it?**

Its answer is structural:

```text
Intelligence may be powerful and replaceable.

Authority must remain deterministic, narrow,
inspectable, revocable, and human-controlled.
```

---

## Core Thesis

GAGOS is based on four separations.

### Intelligence is not authority

Models may plan, propose, critique, explain, and generate candidate work.

They may not authorize themselves.

### Proposal is not execution

Generated code or a persuasive answer is only a proposal.

Real effects require a governed mission, exact scope, valid capability, and approved execution path.

### Model narration is not evidence

A model claiming that work succeeded does not make it true.

Tests, receipts, digests, verification results, and runtime observations determine whether a result is trusted.

### Memory is not automatically truth

Conversation history, generated text, repeated claims, and model output begin as unverified information.

Trusted memory must retain provenance and be earned through evidence, verification, or explicit human approval.

---

## What GAGOS Aims to Demonstrate

At single-operator scale, the completed V1 aims to demonstrate that:

- A small local model can operate as a persistent constitutional clerk
- Frontier models can remain powerful but replaceable
- Intelligence and authority can be structurally separated
- Sensitive context can be minimised or blocked before cloud use
- Models cannot approve their own actions
- Human approval can be bound to an exact payload and scope
- Untrusted work can execute in an isolated staged environment
- Model claims can be challenged by independent verification
- Failed promotion can trigger rollback
- Successful frontier workflows can become candidate local skills
- Local skills can abstain and escalate when conditions change
- The human can inspect, correct, revoke, stop, and recover the system

---

## Development Principles

> **Build the system that supervises intelligence—not the illusion that intelligence supervises itself.**

Priorities:

1. Authority before autonomy
2. Identity before delegation
3. Privacy before cloud use
4. Isolation before execution
5. Evidence before memory
6. Verification before promotion
7. Recovery before mutation
8. Truth before animation
9. Provenance before learning
10. Coherence before feature count

A new subsystem must have:

- A clear responsibility
- One state owner
- One production authority path
- Typed contracts
- Real callers
- Risk classification
- Tests
- Observability
- Failure behaviour
- Recovery behaviour
- A reason existing organs cannot perform the same function

Do not add another agent merely because an LLM can generate one.

---

## Research Direction

GAGOS asks several falsifiable engineering questions:

1. Can a small local model serve as a reliable constitutional clerk without pretending to be frontier intelligence?
2. Can replaceable frontier models provide advanced reasoning without receiving authority?
3. Can exact capabilities prevent approval from becoming a vague reusable permission?
4. Can verification prevent persuasive but incorrect model output from becoming trusted experience?
5. Can successful frontier trajectories become safe local procedures?
6. Can failed or stale procedures automatically lose trust?
7. Can permanent deliberative organs and temporary workers outperform a flat swarm?
8. Can a living interface remain visually expressive without fabricating operational state?
9. Can an AI system improve its governance through proposals while reserving constitutional ratification for the human?
10. Can one developer demonstrate a small but complete institution for governing superior machine intelligence?

The project does not treat these questions as solved.

It turns them into code, failure cases, tests, and runtime evidence.

---

## Contributing

High-value contributions include:

- Finding authority or capability bypasses
- Improving local-clerk qualification
- Eliminating direct provider-call paths
- Strengthening secret protection
- Improving isolated execution
- Adding adversarial verification
- Testing rollback and crash recovery
- Detecting stale or fabricated frontend state
- Improving memory contradiction handling
- Testing skill demotion and drift
- Simplifying duplicated control paths
- Improving cross-platform installation
- Improving accessibility and reduced motion
- Producing honest live-runtime evidence

Before opening a pull request:

```bash
python -m pytest -q --cov=aios --cov-fail-under=85

cd frontend
npm run typecheck
npm run lint
npm run test:coverage
npm run build
```

> Never weaken a security invariant merely to make a test green.
