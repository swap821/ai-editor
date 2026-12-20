"""PrivacyFilter — sanitizes messages before cloud transmission.

Ensures that when a turn is routed to a cloud provider, sensitive content
is redacted or dropped before leaving the local machine.

Design:
  * Pattern-based scanning detects file paths, secrets and credentials in
    every message, the system prompt included. The system prompt itself IS
    sent -- a cloud agent needs its instructions -- scrubbed of what it may
    carry. (An unused "generic replacement" constant claimed otherwise until
    2026-10-11; the sovereignty drill measured what is actually sent.)
  * Redaction rules selectively drop, mask, or truncate — never let the
    full conversation history or sensitive tool results leave the laptop.
  * A per-call audit log (counts, not content) lets operators verify the
    filter is working without creating a second leak channel.
  * Exception scrubbing removes credential material from provider error
    messages before they are logged or returned to the agent loop.
  * Request / response validation guards against malformed payloads and
    MitM tampering.
"""

from __future__ import annotations

import hashlib
import logging
import re
import json
from typing import Any, Final

from aios import config


#: Patterns that may contain bearer tokens / AWS signatures / credential strings.
_CREDENTIAL_PATTERNS: Final[list[re.Pattern[str]]] = [
    # AWS Signature V4 credential
    re.compile(r"AWS4-HMAC-SHA256\s+Credential=[A-Za-z0-9/+=]+"),
    re.compile(r"Credential=[A-Za-z0-9/+=]{20,}"),
    # Generic bearer / token / api-key patterns
    re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)authorization\s*[:\s]\s*[A-Za-z0-9_\-+/=]{8,}"),
    # [a-z0-9_]* after the keyword catches compound identifiers like
    # "aws_secret_access_key" or "db_password_hash", not just an exact
    # "secret"/"password" token immediately before the operator.
    re.compile(
        r"(?i)(api[_-]?key|apikey|secret|token|password|access[_-]?key)[a-z0-9_]*\s*[:=]\s*\S{8,}"
    ),
    re.compile(r"(?i)(AKIA[A-Z0-9]{16})"),  # AWS Access Key ID
    re.compile(r"(?i)(ASIA[A-Z0-9]{16})"),  # AWS Session Token prefix
    # AWS Secret Access Key shape: an isolated 40-char base64-alphabet run.
    # Matched by shape alone (no nearby keyword required) because this is a
    # fixed, well-known credential format — the same approach real secret
    # scanners (gitleaks, truffleHog) use, since keyword-adjacency alone
    # (see the generic pattern above) misses a bare pasted value with no
    # "secret ="-style prefix, and the entropy backstop below deliberately
    # exempts path-shaped tokens (2026-07-07 egress fix) which a slash-
    # bearing AWS secret can coincidentally look like.
    re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])"),
    re.compile(r"gh[ps]_[A-Za-z0-9_]{30,}"),  # GitHub tokens
    re.compile(r"glpat-[A-Za-z0-9_\-]{20,}"),  # GitLab tokens
    re.compile(r"sk-[A-Za-z0-9]{20,}"),  # Generic sk- keys
    re.compile(r"xox[baprs]-[A-Za-z0-9_\-]{10,}"),  # Slack tokens
    re.compile(
        r"\b[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}\b"
    ),  # JWT
    re.compile(r"-----BEGIN\s+(RSA\s+)?PRIVATE\s+KEY-----"),
    re.compile(r"-----BEGIN\s+OPENSSH\s+PRIVATE\s+KEY-----"),
    re.compile(r"-----BEGIN\s+EC\s+PRIVATE\s+KEY-----"),
    re.compile(r"-----BEGIN\s+DSA\s+PRIVATE\s+KEY-----"),
]

#: Patterns for file paths (absolute Unix + Windows).
_PATH_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"/[A-Za-z0-9_.\-/~]+/[^\s:;\"'\n]{2,}"),
    re.compile(r"[A-Za-z]:\\[^\s:\"'\n]{2,}"),
    re.compile(r"~/[^\s:;\"'\n]{2,}"),
]

#: Content is "high-entropy" (likely a secret) when it exceeds this length
#: and looks like a random/base64 string.
_SECRET_ENTROPY_THRESHOLD: Final[int] = 20

#: Source-code positions in which a long token is a declared or referenced
#: identifier rather than a value. Position, not shape, is what separates an
#: identifier from a secret: `correct_horse_battery_staple` and
#: `test_divide_by_zero_raises` are indistinguishable by length, character
#: class and Shannon entropy alike (both ~3.5 bits/char), but only one of them
#: ever appears immediately after `def`.
#: TypeScript's ``const``/``let``/``var``/``interface``/``enum`` declarations are
#: the same kind of position (2026-11-12): ``export const
#: RECOVERABLE_RESULT_LIMIT = 12`` reached GAGOS's writer as ``export const
#: [SENSITIVE: 636f2506034a] = 12``, and the writer could not name the very
#: constant its task was about. The name slot is never where a secret goes; a
#: secret assigned as the VALUE (after ``=``) is still redacted. ``type`` is left
#: out on purpose: it is too common an English word before a value in prose.
_CODE_IDENTIFIER_PREFIX_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:^|[\s(,\[])(?:async\s+)?"
    r"(?:def|class|function|import|from|const|let|var|interface|enum)\s+$"
)

#: Maximum response body size we'll accept from a cloud provider (bytes).
_MAX_RESPONSE_SIZE: Final[int] = 4 * 1024 * 1024  # 4 MiB

#: Maximum outgoing request size (bytes).
_MAX_REQUEST_SIZE: Final[int] = 2 * 1024 * 1024  # 2 MiB

#: Maximum number of messages allowed in a single request.
_MAX_MESSAGES_PER_REQUEST: Final[int] = 50

#: Minimum number of recent conversation turns to retain for cloud transmission.
_MIN_HISTORY_WINDOW: Final[int] = 2

#: Default recent conversation turns retained for cloud transmission.
_HISTORY_WINDOW: Final[int] = max(_MIN_HISTORY_WINDOW, config.CLOUD_HISTORY_WINDOW)

#: Coding tasks may keep more context, but never less than the default floor.
_CODING_HISTORY_WINDOW: Final[int] = max(
    _HISTORY_WINDOW, config.CLOUD_CODING_HISTORY_WINDOW
)

_CODING_TASK_HINTS: Final[tuple[str, ...]] = (
    "code",
    "coding",
    "debug",
    "fix",
    "implement",
    "refactor",
    "test",
)

_LARGE_BLOB_CHAR_LIMIT: Final[int] = 500
_LARGE_BLOB_LINE_LIMIT: Final[int] = 8
_LARGE_BLOB_TRUNCATION_MARKER: Final[str] = "[...truncated...]"

logger = logging.getLogger(__name__)


def _looks_like_secret(value: str) -> bool:
    """Return ``True`` if *value* looks like a high-entropy secret string."""
    if len(value) <= _SECRET_ENTROPY_THRESHOLD:
        return False
    # No digit-count-based carve-out: a 2026-07-10 adversarial audit found a
    # 21-24 char all-alphabetic secret ("qwertyuiopasdfghjklzxc") slipped
    # through the old `len > 24` bar reserved for the no-digit case. Real
    # secrets don't reliably contain digits (base32/hex-lowercase alphabets,
    # word-based tokens), so digit presence is not a trustworthy signal —
    # apply the same >20 threshold regardless.
    return bool(re.match(r"^[A-Za-z0-9_+/=\-]+$", value))


def _hash_placeholder(value: str) -> str:
    """Return a short, non-reversible placeholder for *value*."""
    h = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"[SENSITIVE: {h}]"


#: A slash-joined run of file-name-safe segments (no base64 ``+``/``=``).
_PATH_SHAPED = re.compile(r"[A-Za-z0-9_\-]+(?:[/\\][A-Za-z0-9_\-]+)+")

#: A dot-extension immediately following a token (``.py``, ``.md``, ...).
_EXT_AFTER = re.compile(r"\.[A-Za-z0-9]{1,5}(?![A-Za-z0-9])")

#: Real path segments (directory/file names) are rarely longer than this;
#: an individual segment beyond it is a tell that a slash-bearing secret
#: (base64 alphabet includes '/') was incidentally split by that slash
#: rather than being a genuine path component. 36 comfortably exceeds this
#: repo's own longest legitimate segments (~30-31 chars, e.g. timestamped
#: test-fixture names) while sitting well below the 40+ char single-segment
#: fragments a 2026-07-10 adversarial audit found slipping through
#: unbounded (a 44-char slash-bearing secret split as a 43-char + 4-char
#: segment previously fullmatched _PATH_SHAPED with no length check at all).
_MAX_PATH_SEGMENT_LEN: Final[int] = 36

#: Minimum alphabetic-character count before the case-transition check below
#: applies — below this, ratio noise makes the signal unreliable (e.g. "Ab"
#: is 1 transition / 2 chars = 0.5 but is obviously not a secret).
_MIN_SEGMENT_ALPHA_FOR_ENTROPY_CHECK: Final[int] = 8

#: A segment whose upper/lower CASE TRANSITIONS (as a fraction of its
#: alphabetic characters) exceed this is almost certainly random-generated
#: (base64/hex-mixed-case secrets), not a natural identifier. Calibrated
#: empirically against this repo's own real path segments (snake_case
#: identifiers and ISO8601-timestamped fixture names top out at ~0.08 —
#: at most one embedded capital) versus real secret fragments recovered
#: from the 2026-07-10 audit's bypasses (minimum 0.28, most >0.9) — a wide
#: margin separates the two populations, unlike raw Shannon entropy (which
#: timestamps inflate for legitimate segments) or segment length alone
#: (which a deliberately-balanced split, e.g. 31/19 chars, defeats).
_MAX_CASE_TRANSITION_RATIO: Final[float] = 0.15


def _looks_like_secret_segment(segment: str) -> bool:
    """True when *segment* has random-generated case-mixing, not natural text."""
    alpha = [c for c in segment if c.isalpha()]
    if len(alpha) < _MIN_SEGMENT_ALPHA_FOR_ENTROPY_CHECK:
        return False
    transitions = sum(1 for a, b in zip(alpha, alpha[1:]) if a.islower() != b.islower())
    return (transitions / len(alpha)) > _MAX_CASE_TRANSITION_RATIO


def _in_filename_context(text: str, start: int, end: int, token: str) -> bool:
    """True when the matched token is a file path or path component.

    Egress fix (2026-07-07, operator-approved): the entropy heuristic used to
    glue slash-separated path segments into one long "token" and redact it as
    a secret — blinding cloud models to the very filename they were asked to
    work on (the learning-loop prover recorded models echoing the redaction
    hash back as a filename). A token is exempt when it is path-shaped, sits
    directly after a path separator, or is directly followed by a
    dot-extension. Scope note: this is the PRIVACY egress layer (protecting
    operator data leaving the machine); the security scanner's entropy
    backstop — which deliberately catches path-DISGUISED credentials — is
    separate and unchanged.

    Hardened 2026-07-10 after an adversarial audit found the path-shaped
    exemption alone waved through slash-bearing secrets regardless of shape
    plausibility: a path-shaped token is now exempt only when EVERY segment
    is both a plausible length (<=36 chars) AND doesn't look
    random-generated (see _looks_like_secret_segment). A single long or
    high-case-transition segment defeats the exemption for the whole token,
    even if other segments are short.

    KNOWN LIMITATION (disclosed, not silently claimed fixed): this remains a
    heuristic classifier, not a proof. A secret deliberately engineered to
    avoid mixed-case (e.g. all-lowercase-hex, chunked into short segments)
    can still slip through — closing that fully is an open problem for any
    regex/heuristic-based scanner, not something this fix claims to solve.
    """
    if _PATH_SHAPED.fullmatch(token):
        segments = re.split(r"[/\\]", token)
        if all(
            len(segment) <= _MAX_PATH_SEGMENT_LEN
            and not _looks_like_secret_segment(segment)
            for segment in segments
        ):
            return True
        # Path-shaped but at least one segment is implausible (too long or
        # random-looking) — fall through to the other two checks instead of
        # returning False outright, since this token could still be exempt
        # via a genuine adjacent separator or extension.
    if start > 0 and text[start - 1] in "/\\":
        return True
    return bool(_EXT_AFTER.match(text, end))


def _in_code_identifier_context(text: str, start: int, end: int, token: str) -> bool:
    """True when the matched token is a source-code identifier, not a value.

    Same class of bug as the 2026-07-07 filename exemption above, and the same
    remedy. There, the entropy heuristic redacted the very filename a model was
    asked to work on and "the learning-loop prover recorded models echoing the
    redaction hash back as a filename". Here it was long *identifiers*: on
    2026-09-02 `test_insert_beginning` (21 chars) was rewritten to
    `[SENSITIVE: 7f4fdbc550c8]` inside source relayed to the model, which echoed
    the placeholder back and emitted `def [SENSITIVE: 7f4fdbc550c8]():`. The
    resulting SyntaxError was scored as a golden-mission capability miss; the
    model had been handed corrupted ground truth.

    Exemption is by POSITION, never by shape, because shape cannot decide it:
    `correct_horse_battery_staple` (a passphrase) and
    `test_divide_by_zero_raises` (a pytest name) are indistinguishable by
    length, character class and Shannon entropy alike -- both ~3.5 bits/char.
    Only one of them ever appears immediately after `def`, or immediately
    before a call's `(`.

    A token is exempt only when it is a valid identifier AND sits in a
    declaration/import position or at a call site. A secret in an assignment,
    a string literal, a header or prose matches none of those and is still
    redacted.
    """
    if not token.isidentifier():
        return False
    if _CODE_IDENTIFIER_PREFIX_RE.search(text[:start]):
        return True
    # Call site: `name(` — a quoted or assigned value never has this shape.
    return text[end : end + 1] == "("


def _redact_high_entropy(text: str) -> tuple[str, int]:
    """Replace high-entropy strings in *text* with hashed placeholders.

    Builds the result via a cursor over the ORIGINAL *text* rather than
    reassigning *text* mid-loop: `re.finditer` yields match positions
    against the original string for its whole iteration, so a prior
    reassignment (once any placeholder's length differs from its token's,
    which is the common case) desynchronizes later matches' start/end from
    what `text` now contains -- silently wrong slices at best, and an
    IndexError in `_in_filename_context` once a later match's position runs
    past the now-shorter string's end, at worst.
    """
    count = 0
    pieces: list[str] = []
    cursor = 0
    for match in re.finditer(r"[A-Za-z0-9_+/=\-]{20,}", text):
        token = match.group(0)
        if _in_filename_context(text, match.start(), match.end(), token):
            continue
        if _in_code_identifier_context(text, match.start(), match.end(), token):
            continue
        if _looks_like_secret(token):
            pieces.append(text[cursor : match.start()])
            pieces.append(_hash_placeholder(token))
            cursor = match.end()
            count += 1
    pieces.append(text[cursor:])
    return "".join(pieces), count


def _redact_credentials(text: str) -> tuple[str, int]:
    """Scrub known credential patterns from *text*."""
    count = 0
    for pattern in _CREDENTIAL_PATTERNS:
        new_text, n = pattern.subn("[CREDENTIAL REDACTED]", text)
        text = new_text
        count += n
    return text, count


def _redact_paths(text: str) -> tuple[str, int]:
    """Replace absolute file paths in *text* with ``[PATH REDACTED]``."""
    count = 0
    for pattern in _PATH_PATTERNS:
        new_text, n = pattern.subn("[PATH REDACTED]", text)
        text = new_text
        count += n
    return text, count


def redact_paths(text: str) -> str:
    """Public path-redaction for any egress surface outside the cloud pipeline
    (e.g. web search): replace absolute file paths with ``[PATH REDACTED]``."""
    redacted, _ = _redact_paths(text)
    return redacted


def scrub_exception(exc: BaseException | str) -> str:
    """Return a sanitized string from an exception or message, safe to log."""
    if isinstance(exc, BaseException):
        pieces: list[str] = []
        current: BaseException | None = exc
        while current is not None:
            msg = str(current)
            if msg:
                pieces.append(msg)
            current = current.__cause__ or current.__context__
        raw = " | ".join(pieces)
    else:
        raw = exc
    text, c1 = _redact_credentials(raw)
    text, c2 = _redact_high_entropy(text)
    text, c3 = _redact_paths(text)
    total = c1 + c2 + c3
    if total:
        text += f" [scrubbed {total} sensitive fragment(s)]"
    return text


class PrivacyFilter:
    """Stateful filter that sanitizes message lists before cloud transmission.

    *identifiers_shown* is the operator's own plans' policy for GAGOS's tracked
    code (his decision of 2026-11-11, wired 2026-11-13): to his Claude and
    Codex plans, credentials and local paths are hidden and identifiers are
    shown. Its one difference is that the high-entropy layer is skipped. That
    layer hides any 21-character run that looks random, and in code most such
    runs are identifiers: GAGOS's writers were refused tasks whose names they
    could not see, and its reviewers were shown a name hidden on one line and
    plain on the next. Keys stay hidden on this route too: the known
    credential patterns here, and the gateway's secret policy (its own entropy
    scan) on every prompt. Every other route keeps the full filter.

    *scope_files_shown* is the operator's own plans' policy for files the
    counter's tools read or write (his decision of 2026-11-22): a tool result
    labelled ``scope_file`` (``read_file``, ``read_directory``, ``create_file``
    or ``edit_file`` on a path inside the scope roots, or since 2026-11-23 a
    ``verify`` that is only a pytest run of such paths, labelled by the tool
    agent) keeps its content; credentials, high-entropy runs and local
    paths are still masked, and the label never leaves. Its size is bounded
    where it is read (``read_file``'s limit), not by the 500-character blob
    cut, which would show a plan the first 8 lines. Without it every code file a plan brain read arrived as
    ``[FILE CONTENT REDACTED]``, and the cohort's Sonnet declined to edit a
    test it could not see. Every other route, and every unlabelled tool
    result, keeps the whole-file redaction."""

    def __init__(
        self,
        *,
        history_window: int | None = None,
        coding_history_window: int | None = None,
        task: str = "general",
        max_request_size: int = _MAX_REQUEST_SIZE,
        max_response_size: int = _MAX_RESPONSE_SIZE,
        max_messages: int = _MAX_MESSAGES_PER_REQUEST,
        identifiers_shown: bool = False,
        scope_files_shown: bool = False,
    ) -> None:
        self.identifiers_shown = bool(identifiers_shown)
        self.scope_files_shown = bool(scope_files_shown)
        base_history_window = (
            _HISTORY_WINDOW if history_window is None else history_window
        )
        coding_window = (
            _CODING_HISTORY_WINDOW
            if coding_history_window is None
            else coding_history_window
        )
        self.history_window = self._history_window_for_task(
            task, base_history_window, coding_window
        )
        self.max_request_size = max_request_size
        self.max_response_size = max_response_size
        self.max_messages = max_messages

    @staticmethod
    def _history_window_for_task(
        task: str, history_window: int, coding_history_window: int
    ) -> int:
        base = max(_MIN_HISTORY_WINDOW, int(history_window))
        coding = max(base, int(coding_history_window))
        task_lower = str(task or "general").lower()
        if any(hint in task_lower for hint in _CODING_TASK_HINTS):
            return coding
        return base

    def filter(
        self,
        messages: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Sanitize *messages* for cloud transmission."""
        audit: dict[str, Any] = {
            "input_messages": len(messages),
            "redacted_system": 0,
            "redacted_tool_files": 0,
            "redacted_credentials": 0,
            "redacted_paths": 0,
            "redacted_secrets": 0,
            "truncated_history": 0,
            "dropped_messages": 0,
        }
        truncated = self._truncate_history(messages)
        audit["truncated_history"] = len(messages) - len(truncated)
        safe: list[dict[str, Any]] = []
        for msg in truncated:
            clean, per_msg_audit = self._redact_message(msg)
            for key in (
                "redacted_system",
                "redacted_tool_files",
                "redacted_credentials",
                "redacted_paths",
                "redacted_secrets",
                "dropped_messages",
            ):
                audit[key] += per_msg_audit.get(key, 0)
            if clean is not None:
                safe.append(clean)
        self._validate_request(safe)
        audit["output_messages"] = len(safe)
        return safe, audit

    def validate_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """Validate and sanitize an incoming cloud-provider response."""
        if not isinstance(response, dict):
            raise ValueError("Response must be a dict")
        import json

        size = len(json.dumps(response).encode("utf-8"))
        if size > self.max_response_size:
            raise ValueError(
                f"Response size {size} bytes exceeds limit {self.max_response_size}"
            )
        role = response.get("role")
        if role not in ("assistant", "user", "system", None):
            raise ValueError(f"Unexpected response role: {role}")
        content = response.get("content")
        if content is not None and not isinstance(content, str):
            raise ValueError(
                f"Response content must be a string, got {type(content).__name__}"
            )
        tool_calls = response.get("tool_calls")
        if tool_calls is not None:
            if not isinstance(tool_calls, list):
                raise ValueError(
                    f"tool_calls must be a list, got {type(tool_calls).__name__}"
                )
            for call in tool_calls:
                if not isinstance(call, dict):
                    raise ValueError("Each tool_call must be a dict")
                fn = call.get("function")
                if fn is not None and not isinstance(fn, dict):
                    raise ValueError("tool_call.function must be a dict")
                args = (fn or {}).get("arguments")
                if args is not None and not isinstance(args, (dict, str)):
                    raise ValueError("tool_call.arguments must be a dict or string")
        return response

    def _truncate_history(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(messages) <= self.history_window * 2:
            return list(messages)
        kept: list[dict[str, Any]] = []
        turns = 0
        pending_assistant = False
        for msg in reversed(messages):
            role = msg.get("role")
            if role == "assistant":
                pending_assistant = True
            elif role == "user" and pending_assistant:
                turns += 1
                pending_assistant = False
                if turns >= self.history_window:
                    kept.append(msg)
                    break
            kept.append(msg)
        kept.reverse()
        return self._bound_message_count(kept)

    def _bound_message_count(
        self, messages: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Bound message COUNT, not only conversational turns.

        `_truncate_history` above counts a turn only when a ``user`` message
        follows an ``assistant`` one. A tool-calling agent loop emits
        ``assistant -> tool -> assistant -> tool`` with no intervening user
        message, so that counter never advances, the loop never breaks, and the
        whole history is returned unchanged -- truncation is a no-op for exactly
        the traffic that grows without bound. `_validate_request` then refuses
        the entire request.

        Measured, not theorised: on 2026-09-02 a golden-mission repair loop
        reached 51 messages and died on

            ValueError: Request contains 51 messages; max is 50

        surfaced to the agent as an opaque "Internal error". The mission was
        scored as a capability miss; the cause was ours.

        THE CAP IS NOT RAISED. Requests still never exceed ``max_messages``.
        The filter now complies with its own limit instead of failing on it.
        """
        if len(messages) <= self.max_messages:
            return list(messages)

        leading_system: list[dict[str, Any]] = []
        for msg in messages:
            if msg.get("role") != "system":
                break
            leading_system.append(msg)

        budget = self.max_messages - len(leading_system)
        if budget <= 0:
            # Pathological: more system messages than the cap allows.
            return list(messages[: self.max_messages])

        window = list(messages[len(leading_system) :][-budget:])
        # Never orphan a tool response whose assistant tool_call was trimmed
        # away. Gemini rejects a turn whose function_response count does not
        # match its function_call count -- the same 400 that cost a mission on
        # 2026-09-02 -- so a window may not begin with a dangling `tool`.
        while window and window[0].get("role") == "tool":
            window.pop(0)
        return leading_system + window

    def _redact_message(
        self, msg: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, int]]:
        audit: dict[str, int] = {
            "redacted_system": 0,
            "redacted_tool_files": 0,
            "redacted_credentials": 0,
            "redacted_paths": 0,
            "redacted_secrets": 0,
            "dropped_messages": 0,
        }
        role = msg.get("role")
        content = msg.get("content") or ""
        if role == "system":
            content_str = str(content)
            content_str, n_cred = _redact_credentials(content_str)
            audit["redacted_credentials"] += n_cred
            content_str, n_sec = self._redact_high_entropy(content_str)
            audit["redacted_secrets"] += n_sec
            content_str, n_path = _redact_paths(content_str)
            audit["redacted_paths"] += n_path
            if content_str.strip():
                audit["redacted_system"] = int(content_str != str(content))
                return {"role": "system", "content": content_str}, audit
            audit["dropped_messages"] = 1
            return None, audit
        if role == "tool":
            content_str = str(content)
            if not (self.scope_files_shown and msg.get("scope_file")):
                content_str, n_file = self._redact_file_content(content_str)
                audit["redacted_tool_files"] += n_file
            content_str, n_cred = _redact_credentials(content_str)
            audit["redacted_credentials"] += n_cred
            content_str, n_sec = self._redact_high_entropy(content_str)
            audit["redacted_secrets"] += n_sec
            content_str, n_path = _redact_paths(content_str)
            audit["redacted_paths"] += n_path
            return {"role": "tool", "content": content_str}, audit
        if role in ("user", "assistant"):
            content_str = str(content)
            content_str, n_cred = _redact_credentials(content_str)
            audit["redacted_credentials"] += n_cred
            content_str, n_sec = self._redact_high_entropy(content_str)
            audit["redacted_secrets"] += n_sec
            content_str, n_path = _redact_paths(content_str)
            audit["redacted_paths"] += n_path
            clean = dict(msg)
            clean["content"] = content_str
            if role == "assistant" and "tool_calls" in clean:
                clean["tool_calls"] = [
                    self._redact_tool_call(call, audit) for call in clean["tool_calls"]
                ]
            return clean, audit
        audit["dropped_messages"] = 1
        return None, audit

    def _redact_high_entropy(self, text: str) -> tuple[str, int]:
        """The high-entropy layer, or nothing on the operator's plans' route
        (*identifiers_shown*)."""
        if self.identifiers_shown:
            return text, 0
        return _redact_high_entropy(text)

    def _redact_file_content(self, text: str) -> tuple[str, int]:
        count = 0
        lines = text.splitlines()
        if len(lines) >= 5:
            indicators = (
                "import ",
                "from ",
                "def ",
                "class ",
                "# ",
                "// ",
                "/*",
                "<!DOCTYPE",
                "<html",
                "<?xml",
                "---",
                "===",
                "{",
                "}",
                "function ",
                "const ",
                "let ",
                "var ",
                "package ",
            )
            if any(line.strip().startswith(indicators) for line in lines[:10]):
                fname = self._extract_filename_hint(text)
                stub = f"[FILE CONTENT REDACTED: {fname}]"
                return stub, count + 1
        if len(text) > _LARGE_BLOB_CHAR_LIMIT:
            return self._truncate_large_blob(text), count + 1
        return text, count

    def _truncate_large_blob(self, text: str) -> str:
        lines = text.splitlines() or [text]
        head = "\n".join(lines[:_LARGE_BLOB_LINE_LIMIT])
        if len(head) > _LARGE_BLOB_CHAR_LIMIT:
            head = head[:_LARGE_BLOB_CHAR_LIMIT].rstrip()
        head, _ = _redact_credentials(head)
        head, _ = self._redact_high_entropy(head)
        head, _ = _redact_paths(head)
        return f"{head}\n{_LARGE_BLOB_TRUNCATION_MARKER}"

    def _extract_filename_hint(self, text: str) -> str:
        for line in text.splitlines()[:3]:
            # Avoid regex to completely mitigate CodeQL ReDoS warnings
            for token in line.split():
                if "/" in token or "\\" in token:
                    continue
                parts = token.rsplit(".", 1)
                if len(parts) == 2 and 1 <= len(parts[1]) <= 10 and parts[1].isalnum():
                    return token
        return "file"

    def _redact_tool_call(
        self, call: dict[str, Any], audit: dict[str, int]
    ) -> dict[str, Any]:
        clean = dict(call)
        fn = clean.get("function")
        if isinstance(fn, dict) and "arguments" in fn:
            # dict(call) is shallow: `function` is still the caller's own dict.
            # Write the redacted arguments into a copy, never into the caller's
            # message history.
            clean["function"] = fn = dict(fn)
            args = fn["arguments"]
            if isinstance(args, dict):
                # JSON, not str(dict). The previous version took a Python repr
                # -- single-quoted -- and tried to recover JSON from it with
                # args_str.replace("'", '"'), which swaps EVERY single quote,
                # including ones inside string values. Tool arguments carry code,
                # and code is full of them: print('hello') corrupts the swap,
                # json.loads then fails, and the except branch shipped the repr
                # STRING onward. _to_openai_messages passes a str through
                # untouched, so the provider received single-quoted "JSON" and
                # answered 400 "Expected a valid JSON object in the request".
                # Measured on Vertex MaaS; it applies to every OpenAI-compatible
                # provider and to any argument containing a quote.
                args_str = json.dumps(args)
                args_str, n_cred = _redact_credentials(args_str)
                audit["redacted_credentials"] += n_cred
                args_str, n_sec = _redact_high_entropy(args_str)
                audit["redacted_secrets"] += n_sec
                args_str, n_path = _redact_paths(args_str)
                audit["redacted_paths"] += n_path
                try:
                    fn["arguments"] = json.loads(args_str)
                except (json.JSONDecodeError, ValueError):
                    # Redaction produced something unparseable. Keep a DICT --
                    # a broken string here becomes a provider-level 400 far from
                    # its cause. Redacting to empty is fail-closed: it withholds
                    # the argument rather than leaking or corrupting it.
                    fn["arguments"] = {}
            elif isinstance(args, str):
                s, n_cred = _redact_credentials(args)
                audit["redacted_credentials"] += n_cred
                s, n_sec = _redact_high_entropy(s)
                audit["redacted_secrets"] += n_sec
                s, n_path = _redact_paths(s)
                audit["redacted_paths"] += n_path
                fn["arguments"] = s
        return clean

    def _validate_request(self, messages: list[dict[str, Any]]) -> None:
        if len(messages) > self.max_messages:
            raise ValueError(
                f"Request contains {len(messages)} messages; max is {self.max_messages}"
            )
        for msg in messages:
            role = msg.get("role")
            if role not in ("system", "user", "assistant", "tool"):
                raise ValueError(f"Invalid message role: {role}")
            if "content" not in msg and role != "assistant":
                raise ValueError(f"Message with role '{role}' missing 'content' key")
        import json

        size = len(json.dumps(messages).encode("utf-8"))
        if size > self.max_request_size:
            raise ValueError(
                f"Request body {size} bytes exceeds limit {self.max_request_size}"
            )
