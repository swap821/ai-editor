"""Stable HTTP recovery identifiers for refusals before a turn starts."""

from fastapi import HTTPException


REJECTION_CODE_HEADER = "X-AIOS-Rejection-Code"
REAUTHENTICATION_REQUIRED = "reauthentication_required"
CONVERSATION_RATE_LIMITED = "conversation_rate_limited"
OPERATOR_SESSION_REQUIRED = "operator_session_required"


def operator_session_required() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="authenticated operator session required",
        headers={REJECTION_CODE_HEADER: OPERATOR_SESSION_REQUIRED},
    )


def strong_reauthentication_required() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail="recent strong Human Sovereign re-authentication required",
        headers={REJECTION_CODE_HEADER: REAUTHENTICATION_REQUIRED},
    )
