"""Memory Queen for the Council Runtime.

Phase 2 echoes contract memory context. Phase 3 ("thinking Queens") optionally
consults an injected retriever over the existing memory engine: it surfaces
relevant prior verified failures and can DEFER (or DENY on a strong match) a
mission that repeats a known failure. It can never grant anything it could not
already — reasoning here only adds caution.

Inside the operator's envelope a relevant prior failure ADVISES instead of
deferring (2026-12-08, his word: "three lessons to workers"): the mission goes
on to approval and its lessons go to the worker. A strong match still denies.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from aios import config
from aios.council.reasoning import CouncilMemoryRetriever
from aios.runtime.contracts import MissionContract, QueenVerdict

_LOGGER = logging.getLogger(__name__)

#: Who originates inside the operator's envelope, and the metadata key the slot
#: it holds rides in (aios.operations.council_origination's GAGOS_ORIGINATOR
#: and originate_goal's ``"envelope"``). Named here, not imported: the council
#: does not import the operations layer. A test holds the two together.
ENVELOPE_ORIGINATOR = "gagos"
ENVELOPE_KEY = "envelope"


def within_envelope(contract: Any) -> bool:
    """True for a mission GAGOS originated inside the operator's envelope:
    it carries the slot it holds. This only reads the slot; organ 9 checks it
    again at approval and at the run."""
    if getattr(contract, "created_by", None) != ENVELOPE_ORIGINATOR:
        return False
    slot = (getattr(contract, "metadata", None) or {}).get(ENVELOPE_KEY)
    return (
        isinstance(slot, Mapping)
        and bool(slot.get("envelope_id"))
        and bool(slot.get("slot_digest"))
    )


class MemoryQueen:
    """Surface reusable memory context and block on known prior failures."""

    name = "memory"

    def __init__(self, retriever: CouncilMemoryRetriever | None = None) -> None:
        # Optional retriever. None (or config.COUNCIL_REASONING off) keeps the
        # Memory Queen a deterministic context echo that never blocks.
        self._retriever = retriever

    def review(self, contract: MissionContract) -> QueenVerdict:
        metadata_context = contract.metadata.get("memory_context", [])
        if isinstance(metadata_context, str):
            metadata_context = [metadata_context]
        hints = [*contract.pheromone_context, *list(metadata_context)]
        constraints = [str(hint) for hint in hints if str(hint).strip()]

        if self._retriever is not None and config.COUNCIL_REASONING:
            return self._review_with_retrieval(contract, constraints)

        reason = (
            f"Loaded {len(constraints)} memory hint(s) into council context."
            if constraints
            else "No reusable memory hints found for this mission."
        )
        return QueenVerdict(
            queen=self.name,
            verdict="allow",
            risk="GREEN",
            reason=reason,
            constraints=constraints,
            confidence=0.65 if constraints else 0.5,
            metadata={"memory_hints": constraints},
        )

    def _review_with_retrieval(
        self,
        contract: MissionContract,
        base_constraints: list[str],
    ) -> QueenVerdict:
        """Consult the retriever; DEFER on a relevant prior failure, DENY on a
        strong one. Both are warnings: they stop nothing, the operator decides
        (2026-12-23). Any retrieval error falls back to a plain allow (fail-open is
        unacceptable for *granting*, but retrieval failure must not block work)."""
        assert self._retriever is not None
        try:
            # Plan Phase 4c: the mission's operator is the principal whose
            # verified failures are consulted.
            # The mission's own files name its code, so a lesson is weighed
            # only when it is about that code (D13's rule): the goal alone may
            # name a file without its directory, and shared words then made
            # five backend lessons "relevant" to a frontend test (2026-11-13).
            query = "\n".join([contract.goal, *contract.allowed_files])
            result = self._retriever.retrieve(
                query, principal=getattr(contract, "operator_id", None)
            )
        except Exception as exc:  # noqa: BLE001 - retrieval must not break deliberation
            _LOGGER.warning("memory_queen_retrieval_fallback", exc_info=exc)
            return QueenVerdict(
                queen=self.name,
                verdict="allow",
                risk="GREEN",
                reason="Memory retrieval unavailable; proceeding on contract context.",
                constraints=base_constraints,
                confidence=0.5,
                metadata={"memory_hints": base_constraints, "retrieval_error": True},
            )

        hints = [*base_constraints, *result.hints]
        cautions = list(result.cautions)
        metadata = {"memory_hints": hints, "cautions": cautions}

        if result.block:
            return QueenVerdict(
                queen=self.name,
                verdict="deny",
                risk="YELLOW",
                reason=(
                    "1 earlier failure looks very much like this job."
                    if len(cautions) == 1
                    else f"{len(cautions)} earlier failures look very much like this job."
                ),
                constraints=[*cautions, *hints],
                confidence=0.9,
                metadata=metadata,
            )
        if cautions and within_envelope(contract):
            # The operator, 2026-12-08, on gt-0303a7fa7b: "three lessons to
            # workers". Inside his envelope no one weighs a deferral: the slot
            # was spent, the goal never tried again, and no hour named it. The
            # lessons now go to the worker (the contract's council verdicts,
            # which GAGOS's writers read as notes) and the mission goes on to
            # approval, where the envelope, the sandbox, both reviewers and
            # promotion judge it as any other. A strong match still warns the
            # operator first, unless the job is theirs or they let it run.
            return QueenVerdict(
                queen=self.name,
                verdict="allow_with_approval",
                risk="YELLOW",
                reason=(
                    f"Advising: {len(cautions)} relevant prior failure(s), given "
                    "to the worker as lessons to weigh."
                ),
                constraints=[*cautions, *hints],
                confidence=0.8,
                metadata={**metadata, "advisory": True},
            )
        if cautions:
            return QueenVerdict(
                queen=self.name,
                verdict="defer",
                risk="YELLOW",
                reason=f"Deferring: {len(cautions)} relevant prior failure(s) to weigh.",
                constraints=[*cautions, *hints],
                confidence=0.8,
                metadata=metadata,
            )
        return QueenVerdict(
            queen=self.name,
            verdict="allow",
            risk="GREEN",
            reason=(
                f"Loaded {len(hints)} memory hint(s); no prior failures match."
                if hints
                else "No reusable memory hints or prior failures found."
            ),
            constraints=hints,
            confidence=0.65 if hints else 0.5,
            metadata=metadata,
        )


__all__ = ["MemoryQueen"]
