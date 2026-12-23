"""Single-operator enrollment and server-side authentication service."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from typing import TYPE_CHECKING

from aios import config
from aios.core.session_manager import SessionManager
from aios.domain.identity.models import (
    AuthenticationResult,
    EnrollmentResult,
    Principal,
    PrincipalType,
)
from aios.infrastructure.identity.sqlite_store import (
    IdentityStore,
    chosen_secret_hash,
    credential_digest,
    secret_matches,
)

if TYPE_CHECKING:
    from aios.application.governance.constitution_authority import (
        ConstitutionAuthority,
    )


class IdentityError(RuntimeError):
    """Base error for identity lifecycle failures."""


class AlreadyEnrolled(IdentityError):
    """Raised when bootstrap enrollment would create a second operator."""


class InvalidCredential(IdentityError):
    """Raised for invalid enrollment/re-authentication material."""


#: Shortest secret the operator may CHOOSE in a local reset. Enrollment
#: generates its own (token_urlsafe: 43 and 32 characters).
MIN_CHOSEN_SECRET_LENGTH = 20


def _check_chosen_secret(value: str, what: str) -> None:
    if not isinstance(value, str) or len(value.strip()) < MIN_CHOSEN_SECRET_LENGTH:
        raise ValueError(
            f"the new {what} must be at least {MIN_CHOSEN_SECRET_LENGTH} characters"
        )


class IdentityDegraded(IdentityError):
    """Raised when the identity store itself is failing, not merely absent.

    Distinct from returning ``None`` (no valid session): ``None`` means "this
    caller isn't authenticated," which is routine and recoverable by logging
    in. This means the durable identity store could not answer the question
    at all (e.g. the SQLite database is locked, corrupted, or unreachable),
    so no NEW capability can be safely authorized until it recovers -- an
    already-issued, in-flight action is untouched since nothing on its
    execution path re-checks identity mid-flight.
    """


class IdentityAuthority:
    """Authoritative single-operator identity service."""

    def __init__(
        self,
        *,
        identity_db_path: str | Path,
        session_db_path: str | Path,
        constitution_authority: "ConstitutionAuthority | None" = None,
    ) -> None:
        self.store = IdentityStore(identity_db_path)
        self.sessions = SessionManager(
            max_age=config.OPERATOR_SIGN_IN_S, store_path=session_db_path
        )
        if constitution_authority is None:
            # Default to an authority backed by THIS service's own identity
            # store. That is deliberate, and stronger than accepting an
            # injected one unconditionally: the authority's enrollment check
            # and this service's own view of "who is enrolled" then cannot
            # disagree, because they are literally the same store. An
            # authority wired to a different identity store could refuse a
            # principal this service just authenticated.
            from aios.application.governance.constitution_authority import (
                ConstitutionAuthority,
            )
            from aios.infrastructure.governance.constitution_snapshot_store import (
                ConstitutionSnapshotStore,
            )

            constitution_authority = ConstitutionAuthority(
                ConstitutionSnapshotStore(config.CONSTITUTION_SNAPSHOT_DB_PATH),
                identity_store=self.store,
            )
        self._constitution_authority = constitution_authority

    @property
    def constitution_authority(self) -> "ConstitutionAuthority":
        """The authority that stamps this service's Principals.

        Exposed so callers that hold an authenticated Principal from THIS
        service resolve the constitution through the same authority that
        stamped it. Reaching for the process singleton instead would let a
        caller check a principal against an identity store that never enrolled
        it -- which surfaces as a spurious "operator identity changed" refusal.
        """
        return self._constitution_authority

    def is_enrolled(self) -> bool:
        return self.store.operator() is not None

    def enroll_operator(self, *, display_name: str) -> EnrollmentResult:
        display_name = display_name.strip()
        if not display_name:
            raise ValueError("display_name is required")
        if self.is_enrolled():
            raise AlreadyEnrolled("the single Human Sovereign is already enrolled")
        operator_id = f"operator:{uuid.uuid4().hex}"
        credential = secrets.token_urlsafe(32)
        recovery_code = secrets.token_urlsafe(24)
        try:
            self.store.create_operator(
                operator_id=operator_id,
                display_name=display_name,
                credential_digest_value=credential_digest(credential),
                recovery_digest_value=credential_digest(recovery_code),
            )
        except sqlite3.IntegrityError as exc:
            # The singleton constraint is the authority under concurrent
            # first-run requests; surface it as the same domain error as the
            # preflight check rather than leaking SQLite details.
            raise AlreadyEnrolled(
                "the single Human Sovereign is already enrolled"
            ) from exc
        self.store.create_device(
            device_id=f"device:{uuid.uuid4().hex}",
            operator_id=operator_id,
        )
        return EnrollmentResult(operator_id, credential, recovery_code)

    def reset_secrets_locally(self, credential: str, recovery_code: str) -> str:
        """The operator's local reset when BOTH secrets are lost.

        Driven only by ``tools/operator_recover.py`` (interactive terminal, the
        operator types both secrets, nothing is printed). Its proof is local
        access to this machine's identity store -- which already lets anyone
        delete that store and enroll a different operator -- so it grants
        nothing that access did not, and unlike re-enrolling it keeps the
        operator id. Returns that id.
        """
        operator = self.store.operator()
        if operator is None:
            raise IdentityError("no operator is enrolled: enroll instead of resetting")
        _check_chosen_secret(credential, "credential")
        _check_chosen_secret(recovery_code, "recovery code")
        self._rotate_secrets(
            operator, credential, recovery_code, event_type="local_secret_reset"
        )
        return str(operator["operator_id"])

    def _rotate_secrets(
        self,
        operator: dict[str, object],
        credential: str,
        recovery_code: str,
        *,
        event_type: str,
    ) -> None:
        """Replace digests in place, revoke every session, record the event.

        One function, so the recovery-code route (a follow-up: it needs the
        edge allowlist, the policy kernel and an action type) reuses it.
        """
        if credential == recovery_code:
            raise ValueError("the credential and the recovery code must differ")
        operator_id = str(operator["operator_id"])
        if not self.store.rotate_operator_secrets(
            operator_id=operator_id,
            # Typed by a human: salted scrypt, never the bare SHA-256 that
            # enrollment uses for its generated tokens.
            credential_digest_value=chosen_secret_hash(credential),
            recovery_digest_value=chosen_secret_hash(recovery_code),
        ):
            raise IdentityError("the operator record changed; nothing was replaced")
        # Every live session is stamped with the current generation, so bumping
        # it revokes them all: whoever held the old credential is logged out.
        self.store.bump_session_generation(operator_id)
        self.store.record_authentication_event(
            event_id=uuid.uuid4().hex,
            operator_id=operator_id,
            event_type=event_type,
            session_hash=None,
            strength="operator",
            purpose=event_type,
            expires_at=time.time(),
        )

    def authenticate_credential(self, credential: str) -> AuthenticationResult:
        operator = self._operator_for_credential(credential)
        return self._open_authenticated_session(operator, event_type="login")

    def reauthenticate(
        self, session_cookie: str, credential: str
    ) -> AuthenticationResult:
        current = self.get_authenticated_principal(session_cookie)
        if current is None:
            raise InvalidCredential("a valid authenticated session is required")
        operator = self._operator_for_credential(credential)
        if operator["operator_id"] != current.principal_id:
            raise InvalidCredential(
                "credential does not match the authenticated operator"
            )
        device = self.store.device_for_operator(str(operator["operator_id"]))
        if device is None or device["device_id"] != current.device_id:
            raise InvalidCredential("operator device is unavailable or revoked")
        event_id = uuid.uuid4().hex
        generation = self.store.bump_session_generation(str(operator["operator_id"]))
        raw_session = self.sessions.upgrade_session(session_cookie)
        new_cookie = hashlib.sha256(raw_session.encode("utf-8")).hexdigest()
        session = self.sessions.validate_session(new_cookie)
        if session is None:  # pragma: no cover - upgrade_session creates it
            raise IdentityError("session rotation failed closed")
        session.data.update(
            operator_id=operator["operator_id"],
            display_name=operator["display_name"],
            authentication_level="privileged",
            authentication_event_id=event_id,
            signed_in_until=time.time() + config.OPERATOR_SIGN_IN_S,
            device_id=device["device_id"],
            session_generation=generation,
        )
        self.sessions.persist_session(session)
        self.store.record_authentication_event(
            event_id=event_id,
            operator_id=operator["operator_id"],
            event_type="reauthentication",
            session_hash=new_cookie,
            device_id=str(device["device_id"]),
            strength="strong",
            purpose="privileged",
            expires_at=time.time() + 900,
        )
        self.store.touch_device(str(device["device_id"]))
        return AuthenticationResult(
            principal=self._principal_from_session(new_cookie, session),
            session_cookie=new_cookie,
            authentication_event_id=event_id,
        )

    def get_authenticated_principal(
        self, session_cookie: str | None
    ) -> Principal | None:
        if not session_cookie:
            return None
        try:
            session = self.sessions.validate_session(session_cookie)
            if session is None:
                return None
            operator = self.store.operator()
            if (
                operator is None
                or session.data.get("operator_id") != operator["operator_id"]
            ):
                return None
            event_id = str(session.data.get("authentication_event_id") or "")
            event = self.store.authentication_event(event_id)
            if event is None or event.get("session_hash") != session_cookie:
                return None
            now = time.time()
            fresh = float(event.get("expires_at") or 0) > now
            # The fresh key ends after 15 minutes. The sign-in under it does not:
            # the operator was signed out of everything until 2026-12-23.
            if not fresh and float(session.data.get("signed_in_until") or 0) <= now:
                return None
            if event.get("device_id") != session.data.get("device_id"):
                return None
            stamped_generation = int(session.data.get("session_generation") or 0)
            current_generation = self.store.current_session_generation(
                str(operator["operator_id"])
            )
        except sqlite3.Error as exc:
            # Organ 24: a real store-level failure is not "no session" -- it
            # means identity resolution itself is degraded, so the caller
            # must refuse to authorize anything new rather than silently
            # treating this operator as unauthenticated.
            raise IdentityDegraded(
                "identity store is degraded; no new actions can be authorized"
            ) from exc
        if stamped_generation != current_generation:
            # Slice 26: a newer session (login/reauthentication) superseded
            # this one. Fail closed rather than honoring a stale generation.
            return None
        principal = self._principal_from_session(session_cookie, session)
        return (
            principal if fresh else replace(principal, authentication_level="operator")
        )

    def revoke_session(self, session_cookie: str | None) -> None:
        self.sessions.invalidate_session(session_cookie)

    def authentication_event_count(self) -> int:
        return self.store.authentication_event_count()

    def _operator_for_credential(self, credential: str) -> dict[str, object]:
        operator = self.store.operator()
        if operator is None or not isinstance(credential, str) or not credential:
            raise InvalidCredential("invalid operator credential")
        if not secret_matches(credential, str(operator["credential_digest"])):
            raise InvalidCredential("invalid operator credential")
        return operator

    def _open_authenticated_session(
        self, operator: dict[str, object], *, event_type: str
    ) -> AuthenticationResult:
        event_id = uuid.uuid4().hex
        device = self.store.device_for_operator(str(operator["operator_id"]))
        if device is None:
            raise IdentityError(
                "operator has no active device; identity resolution failed closed"
            )
        generation = self.store.bump_session_generation(str(operator["operator_id"]))
        signed_in_until = time.time() + config.OPERATOR_SIGN_IN_S
        raw_session = self.sessions.create_session(
            {
                "operator_id": operator["operator_id"],
                "display_name": operator["display_name"],
                "authentication_level": "operator",
                "authentication_event_id": event_id,
                "device_id": device["device_id"],
                "session_generation": generation,
                "signed_in_until": signed_in_until,
            }
        )
        session_cookie = hashlib.sha256(raw_session.encode("utf-8")).hexdigest()
        self.store.record_authentication_event(
            event_id=event_id,
            operator_id=str(operator["operator_id"]),
            event_type=event_type,
            session_hash=session_cookie,
            device_id=str(device["device_id"]),
            strength="operator",
            purpose="login",
            expires_at=signed_in_until,
        )
        self.store.touch_device(str(device["device_id"]))
        session = self.sessions.validate_session(session_cookie)
        if session is None:  # pragma: no cover - create_session just succeeded
            raise IdentityError("authentication session creation failed closed")
        return AuthenticationResult(
            principal=self._principal_from_session(session_cookie, session),
            session_cookie=session_cookie,
            authentication_event_id=event_id,
        )

    def _principal_from_session(self, session_cookie: str, session) -> Principal:
        authenticated_at = datetime.fromtimestamp(session.created_at, tz=timezone.utc)
        operator_id = str(session.data["operator_id"])
        return Principal(
            principal_id=operator_id,
            principal_type=PrincipalType.OPERATOR,
            display_name=str(session.data["display_name"]),
            session_id=session_cookie,
            authentication_level=str(
                session.data.get("authentication_level", "operator")
            ),
            authenticated_at=authenticated_at,
            device_id=str(session.data.get("device_id", "")),
            authentication_event_id=str(
                session.data.get("authentication_event_id", "")
            ),
            metadata={
                "authentication_event_id": session.data.get("authentication_event_id")
            },
            session_generation=int(session.data.get("session_generation") or 0),
            constitution_digest=self._current_constitution_digest(operator_id),
        )

    def _current_constitution_digest(self, operator_id: str) -> str:
        """Stamp the digest of the constitution active right now (Organ 25).

        This used to rebuild a snapshot from live config on every call, which
        always produced version 1 regardless of any ratified amendment. The
        consequence was not merely a stale display value: because
        `CapabilityAuthority.consume()` compared a binding's digest against a
        digest rebuilt the same way, both sides always agreed and the
        "capability issued under a stale constitution" rejection could never
        fire for a real amendment.

        It now reads the durable chain, so an activated amendment reaches
        every capability minted afterwards.
        """
        return self._constitution_authority.get_active_snapshot(
            operator_id
        ).snapshot_digest


IdentityService = IdentityAuthority

__all__ = ["IdentityAuthority", "IdentityService"]
