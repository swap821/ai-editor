"""Security Queen wrapper around the deterministic security gateway."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path
from typing import Any

from aios.council.queen_verdict import highest_risk
from aios.council.sandbox_spec import declared, sandbox_files
from aios.domain.capabilities.envelope import EnvelopeError, normalise_path
from aios.runtime.contracts import MissionContract, QueenVerdict, RiskLevel
from aios.security.gateway import Zone, classify

_ALLOWED_TOOLS = {
    "read_file",
    "write_file",
    "run_command",
    "request_approval",
    "request_plan",
    "request_change",
}

_PROTECTED_PATTERNS = (
    "aios/security/",
    "aios/core/executor.py",
    "aios/core/approvals.py",
    "aios/core/verifier.py",
    "aios/core/self_apply.py",
)


class SecurityQueen:
    """Classify a MissionContract without changing the frozen security core."""

    name = "security"

    def review(self, contract: MissionContract) -> QueenVerdict:
        checks: list[dict[str, Any]] = []
        constraints: list[str] = []
        risks: list[RiskLevel] = [contract.risk_level]
        deny_reasons: list[str] = []

        unknown_tools = sorted(set(contract.allowed_tools) - _ALLOWED_TOOLS)
        if unknown_tools:
            deny_reasons.append(f"Unknown allowed tool(s): {', '.join(unknown_tools)}")
            risks.append("RED")

        for tool in contract.allowed_tools:
            if tool in {"write_file", "run_command"}:
                risks.append("YELLOW")
                constraints.append(f"{tool} remains contract-gated and auditable.")
            if tool == "request_change":
                model_policy = contract.metadata.get("model_policy")
                if not isinstance(model_policy, dict) or not model_policy.get("mode"):
                    deny_reasons.append(
                        "request_change requires explicit metadata.model_policy"
                    )
                    risks.append("RED")
                else:
                    risks.append("YELLOW")
                    constraints.append(
                        "request_change remains IntelligenceGateway-gated with explicit model policy."
                    )

        for rule in contract.allowed_files:
            normalized = self._normalize_path_rule(rule)
            if self._looks_unsafe_path_rule(normalized):
                deny_reasons.append(f"Unsafe allowed file rule: {rule}")
                risks.append("RED")
            if self._matches_protected_foundation(normalized):
                deny_reasons.append(f"Protected foundation file is allowed: {rule}")
                risks.append("RED")

        if declared(contract):
            # The sandbox verifies only files the mission may change, each
            # safe and outside the protected foundation; a malformed
            # declaration is refused, never read as "no sandbox".
            sandbox = sandbox_files(contract)
            allowed = {self._normalize_path_rule(r) for r in contract.allowed_files}
            if not sandbox:
                deny_reasons.append("Malformed sandbox_verification declaration")
                risks.append("RED")
            for path in sandbox:
                normalized = self._normalize_path_rule(path)
                if (
                    self._looks_unsafe_path_rule(normalized)
                    or self._matches_protected_foundation(normalized)
                    or normalized not in allowed
                ):
                    deny_reasons.append(
                        f"Sandbox verification names a file outside the mission: {path}"
                    )
                    risks.append("RED")
            if sandbox:
                checks.append({"kind": "sandbox_verification", "files": list(sandbox)})

        for command in contract.verification_commands:
            gateway_command = self._gateway_command_for_verification(command)
            result = classify(gateway_command)
            checks.append(
                {
                    "kind": "verification_command",
                    "command": command,
                    "gateway_command": gateway_command,
                    "zone": result.zone.value,
                    "reason": result.reason,
                }
            )
            if result.zone is Zone.RED:
                deny_reasons.append(
                    f"Verification command blocked by gateway: {result.reason}"
                )
                risks.append("RED")
            elif result.zone is Zone.YELLOW:
                risks.append("YELLOW")
                constraints.append("Verification command requires approval semantics.")

        risk = highest_risk(risks)
        if deny_reasons:
            return QueenVerdict(
                queen=self.name,
                verdict="deny",
                risk="RED",
                reason="; ".join(deny_reasons),
                constraints=constraints,
                confidence=0.94,
                metadata={"gateway_checks": checks},
            )

        verdict = (
            "allow_with_approval"
            if risk == "YELLOW" or contract.requires_approval
            else "allow"
        )
        return QueenVerdict(
            queen=self.name,
            verdict=verdict,
            risk=risk,
            reason="MissionContract passed deterministic security review.",
            constraints=constraints,
            confidence=0.9,
            metadata={"gateway_checks": checks},
        )

    def _gateway_command_for_verification(self, command: str) -> str:
        """Normalize trusted pytest invocations before gateway classification."""

        try:
            parts = shlex.split(command, posix=os.name != "nt")
        except ValueError:
            return command
        if len(parts) >= 3:
            executable = Path(parts[0]).name.lower()
            if executable in {"python", "python.exe"} and parts[1:3] == [
                "-m",
                "pytest",
            ]:
                return " ".join(["python", "-m", "pytest", *parts[3:]])
        return command

    def _normalize_path_rule(self, rule: str) -> str:
        """One POSIX spelling of *rule*: backslashes as slashes, surrounding
        space trimmed, repeated slashes collapsed, ``.`` segments dropped
        (``aios//security/x.py`` and ``aios/./security/x.py`` are
        ``aios/security/x.py`` to git and the file system, 2026-12-15). Only
        those: until 2026-11-12 this was ``lstrip("./")``, which also ate a
        dotfile's own dot (``.env`` was read as ``env``). A leading slash and
        one trailing slash (a directory rule) are kept."""
        text = re.sub(r"/{2,}", "/", rule.replace("\\", "/").strip())
        lead = "/" if text.startswith("/") else ""
        trail = text.endswith("/")
        parts = [p for p in text.split("/") if p not in ("", ".")]
        return lead + "/".join(parts) + ("/" if trail and parts else "")

    def _looks_unsafe_path_rule(self, rule: str) -> bool:
        if not rule:
            return True
        # An empty segment (two slashes in a row) or a "." segment is another
        # spelling of a plainer path that the protected-foundation match would
        # not see: refuse it. One trailing slash names a directory and is fine.
        segments = rule.replace("\\", "/")
        if segments.endswith("/"):
            segments = segments[:-1]
        if any(part in ("", ".") for part in segments.split("/")):
            return True
        path = Path(rule)
        if path.is_absolute() or rule.startswith("../") or "/../" in rule:
            return True
        if len(rule) >= 2 and rule[1] == ":":
            return True
        # What Windows reads as another path (2026-11-12): ":" streams, 8.3
        # short names ("SECURI~1"), segments ending in a dot or a space
        # ("security." IS "security"), wildcards and control characters. The
        # same rules GAGOS's envelope applies, from the same place.
        try:
            normalise_path(rule)
        except EnvelopeError:
            return True
        return False

    def _matches_protected_foundation(self, rule: str) -> bool:
        # Case-insensitive (2026-11-12): on Windows "AIOS/SECURITY/x.py" is
        # aios/security/x.py, and a case-sensitive match let it through.
        clean = rule.rstrip("/").lower()
        for protected in _PROTECTED_PATTERNS:
            protected_clean = protected.rstrip("/").lower()
            if clean == protected_clean or clean.startswith(f"{protected_clean}/"):
                return True
        return False


__all__ = ["SecurityQueen"]
