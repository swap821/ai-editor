"""Secret detection and redaction: regex patterns plus Shannon-entropy scanning.

Implements the blueprint's "entropy + regex dual scan": a curated set of
credential regexes (AWS, GitHub, OpenAI, generic bearer/assignment) catches
known formats, and an entropy pass catches novel high-randomness tokens the
regexes miss. Detected secrets are replaced with a non-reversible
``<REDACTED:NAME:hash>`` token (an 8-char SHA-256 prefix) so the audit log can
correlate occurrences of the same secret without ever persisting its value.

Hardened (A+) — includes pattern-based detection for structured secrets,
sliding-window entropy for Base64 evasion, and contextual filtering.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from array import array
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Pattern

#: Minimum length for a token to be considered for entropy-based detection.
_ENTROPY_MIN_LEN: int = 20
#: Shannon entropy (bits/char) above which a long token is treated as a secret.
#: ~4.0 cleanly separates random base64/hex credentials from natural-language
#: words and ordinary identifiers, which sit well below it.
_ENTROPY_THRESHOLD: float = 4.0

#: Sliding-window entropy check catches Base64-encoded secrets that span
#: whitespace/token boundaries.  Window size (min, max) characters.
_SLIDE_WINDOW_MIN: int = 20
_SLIDE_WINDOW_MAX: int = 80
#: Fraction of window chars that must be in the base64 alphabet to qualify.
_SLIDE_BASE64_RATIO: float = 0.95

#: Keywords that strengthen confidence when found near a candidate secret.
_CONTEXT_SECRET_KEYWORDS: tuple[str, ...] = (
    "secret",
    "token",
    "key",
    "password",
    "credential",
    "auth",
    "api",
    "private",
    "access",
    "bearer",
    "connect",
)

#: Named credential regexes applied before the entropy pass. Order matters only
#: for the redaction label; each is global (all matches replaced).
#:
#: Hardened patterns — ordered most-specific first to avoid shadowing.
_NAMED_PATTERNS: list[tuple[str, Pattern[str]]] = [
    # ── Private Keys (PEM/SSH) ──────────────────────────────────────────────
    (
        # Any PEM/SSH/PGP private-key block. ``[A-Z0-9 ]*`` covers RSA/EC/DSA/OPENSSH/
        # ENCRYPTED (and any future header); ``( BLOCK)?`` covers PGP key blocks.
        # PEM markers are unambiguous, so this broadening adds zero false positives.
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
            r"[\s\S]*?"
            r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
        ),
    ),
    # ── JWT Tokens (header.payload.signature) ───────────────────────────────
    (
        "JWT_TOKEN",
        re.compile(r"\beyJ[A-Za-z0-9_-]*\.eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]*\b"),
    ),
    # ── Stripe API Keys ─────────────────────────────────────────────────────
    (
        "STRIPE_API_KEY",
        re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9_]{24,}\b"),
    ),
    # ── OpenAI API Keys ─────────────────────────────────────────────────────
    ("OPENAI_API_KEY", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    # ── AWS Access Keys ─────────────────────────────────────────────────────
    (
        "AWS_ACCESS_KEY",
        re.compile(
            r"\b(?:A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}\b"
        ),
    ),
    # ── Bedrock API keys (the newer ABSK… shape) ────────────────────────────
    ("AWS_BEDROCK_KEY", re.compile(r"\bABSK[A-Za-z0-9]{32,}\b")),
    # ── GitHub Tokens ───────────────────────────────────────────────────────
    ("GITHUB_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b")),
    # ── Slack Tokens ────────────────────────────────────────────────────────
    (
        "SLACK_TOKEN",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9_-]+\b"),
    ),
    # ── Google API keys (AIza…). Typical length is 39 chars; allow slack. ───
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    # ── Anthropic API keys (sk-ant-api03-…, sk-ant-api04-…, etc.). ──────────
    ("ANTHROPIC_API_KEY", re.compile(r"\bsk-ant-api[0-9]{2}-[A-Za-z0-9_-]{32,}\b")),
    # ── Bearer tokens ───────────────────────────────────────────────────────
    ("BEARER_TOKEN", re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{20,}=*")),
    # ── AWS Secret Keys (40-char base64; only flagged with AWS context).
    #: Placed AFTER more specific provider patterns so it only acts as a
    #: catch-all fallback for genuine AWS secret material.
    (
        "AWS_SECRET_KEY",
        re.compile(r"\b[A-Za-z0-9/+=]{40}\b"),
    ),
    # ── Database URLs with embedded credentials ─────────────────────────────
    (
        "DATABASE_URL",
        re.compile(
            r"\b(?:postgres|mysql|mongodb|redis)://[^:\s]*:[^@\s]+@\b",
            re.IGNORECASE,
        ),
    ),
    # ── Generic connection strings with embedded credentials ────────────────
    (
        "CONNECTION_STRING",
        re.compile(r"\b[A-Za-z]+(?:\+\w+)?://[^:\s]*:[^@\s]+@\b"),
    ),
    # ── Generic API-key assignment patterns ─────────────────────────────────
    (
        "ASSIGNED_SECRET",
        re.compile(
            r"\b(?:password|passwd|secret|api[_-]?key|apikey|token)\s*[=:]\s*"
            r"['\"]?[A-Za-z0-9\-_]{12,}['\"]?",
            re.IGNORECASE,
        ),
    ),
    # ── Short hex secret, KEYWORD-GATED ─────────────────────────────────────
    #: Closes the short-hex gap below ASSIGNED_SECRET's 12-char floor (e.g.
    #: ``api_key: a1b2c3d4``). The secret keyword + assignment is REQUIRED, so a
    #: bare hex token in prose (a git SHA, an id, a color) is NOT redacted — the
    #: gate keeps false positives near zero. Placed after ASSIGNED_SECRET so longer
    #: values keep that label.
    (
        "SHORT_SECRET",
        re.compile(
            r"\b(?:password|passwd|secret|api[_-]?key|apikey|token)\s*[=:]\s*"
            r"['\"]?[A-Fa-f0-9]{8,}['\"]?",
            re.IGNORECASE,
        ),
    ),
]

#: Token shape eligible for the entropy pass (base64/hex/url-safe alphabets).
# ``=`` is intentionally excluded; it is valid base64 padding but including it
# lets the regex swallow assignment prefixes like ``value=SECRET``.
_ENTROPY_TOKEN = re.compile(r"[A-Za-z0-9+/\-_]{%d,}" % _ENTROPY_MIN_LEN)

#: Base64 alphabet (used by the sliding-window pass).
_BASE64_ALPHABET: set[str] = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
)

# Keyed fingerprint secret for redaction correlation tokens.
# In production, set AIOS_SECRET_FINGERPRINT_KEY to a strong random value.
_FINGERPRINT_KEY: bytes = os.environ.get(
    "AIOS_SECRET_FINGERPRINT_KEY", "aios-dev-secret-fingerprint-key"
).encode("utf-8")


@dataclass(frozen=True)
class ScanResult:
    """Outcome of a secret scan."""

    scrubbed: str
    detected: bool
    findings: tuple[str, ...]


def _fingerprint(value: str) -> str:
    """Return a short, keyed, non-reversible fingerprint of *value*."""
    return hashlib.pbkdf2_hmac(
        "sha256", value.encode("utf-8"), _FINGERPRINT_KEY, 10_000
    ).hex()[:8]


def shannon_entropy(token: str) -> float:
    """Return the Shannon entropy (bits per character) of *token*."""
    if not token:
        return 0.0
    counts = Counter(token)
    length = len(token)
    return -sum(
        (count / length) * math.log2(count / length) for count in counts.values()
    )


def _credential_like_min_len(token: str) -> int:
    """Return a minimum length floor tuned to the token's alphabet.

    Smaller alphabets (hex, base32-ish) need more characters to reach the same
    entropy density, so we require a longer run before treating them as
    credential-like. Mixed base64/url-safe alphabets get the default floor.
    """
    if set(token).issubset(set("0123456789abcdefABCDEF")):
        return 32
    if set(token).issubset(set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")):
        return 26
    return _ENTROPY_MIN_LEN


def _has_secret_context(payload: str, position: int, radius: int = 50) -> bool:
    """Return *True* if secret-related keywords appear near *position*.

    Checks the substring within *radius* chars before and after *position*
    (clamped to string bounds) for contextual keywords that indicate a real
    secret rather than a false positive.
    """
    start = max(0, position - radius)
    end = min(len(payload), position + radius)

    # Expand to word boundaries to avoid chopping safe compound words (like 'fastapi')
    while start > 0 and payload[start - 1].isalnum():
        start -= 1
    while end < len(payload) and payload[end].isalnum():
        end += 1

    context = payload[start:end].lower()
    # Mask out known safe compounds that contain 'api' to prevent false positive context flags
    context = context.replace("fastapi", "").replace("openapi", "")
    return any(kw in context for kw in _CONTEXT_SECRET_KEYWORDS)


def _has_aws_context(payload: str, position: int, radius: int = 100) -> bool:
    """Return *True* if AWS-related keywords appear near *position*.

    Used to gate the broad 40-char AWS_SECRET_KEY pattern so it only fires
    when there is genuine AWS context nearby.
    """
    start = max(0, position - radius)
    end = min(len(payload), position + radius)
    context = payload[start:end].lower()
    aws_keywords = (
        "ak",
        "aws",
        "amazon",
        "access",
        "secret",
        "bedrock",
        "s3",
        "ec2",
        "lambda",
        "region",
        "arn",
    )
    return any(kw in context for kw in aws_keywords)


#: Characters that may appear in a filesystem path segment. Deliberately
#: EXCLUDES the base64-only characters ``+`` and ``=``, so a padded blob is
#: never mistaken for a path.
_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9_.@-]+$")

#: A camelCase or PascalCase name: letters only, each word after the first one
#: capital then lowercase. Exempt in Pass 2 only (proposal of 2026-11-14,
#: docs/security/PROPOSAL_ENTROPY_CAMELCASE_NAMES.md): Pass 1's named formats
#: and Pass 3's context-gated window still apply, so a name with a secret
#: keyword inside it (``...Authority``, ``...Token``) is still caught there.
_CAMEL_CASE_NAME = re.compile(r"[a-z]+(?:[A-Z][a-z]+)+|[A-Z][a-z]+(?:[A-Z][a-z]+)+")


def _is_camel_case_name(token: str) -> bool:
    return _CAMEL_CASE_NAME.fullmatch(token) is not None


def _is_code_names(candidate: str) -> bool:
    """Pass 3 only: base64-alphabet characters with no digit, '+' or '/', and at
    most a quarter of the letters capitals -- the shape of code names run
    together (``fetchGagosBrief.mockResolvedValue``), not of a key (proposal of
    2026-11-30, docs/security/PROPOSAL_PASS3_CODE_NAMES.md). Random letters are
    about half capitals, so a key made of letters alone still fails it."""
    if re.search(r"[0-9+/]", candidate):
        return False
    letters = [c for c in candidate if c.isalpha()]
    return bool(letters) and sum(c.isupper() for c in letters) * 4 <= len(letters)


def _is_filesystem_path(token: str) -> bool:
    """True when *token* is a filesystem path rather than a credential.

    Why this is needed
    ------------------
    ``/`` is in the base64 alphabet, so a long path is indistinguishable from an
    encoded blob by entropy alone. Pass 2 has no context gate and no
    false-positive guard, so it redacted this:

        token   '/workspace/jobs/training_ground/test_calculator'
        len 47  entropy 4.145  threshold 4.0  -> REDACTED

    The cost was not cosmetic. That path appears inside pytest's own
    ``ImportError while importing test module '...'`` message, so an agent
    reading its test output was told an import failed and never told WHICH
    module. Organ 44's golden cohort lost a mission to it: the agent could not
    fix what it could not see.

    Why this does not weaken the scanner
    ------------------------------------
    Every segment is checked INDEPENDENTLY against the same credential test the
    caller applies to whole tokens. A secret embedded in a path -- an AWS access
    key id under ``/tmp/``, a 40-character secret key under ``/home/u/.aws/`` --
    has a high-entropy segment and is still redacted. Only the AGGREGATE path is
    exempt, and only when every one of its parts is individually innocuous.

    Those two shapes are described here rather than spelled out: ``scripts/
    security_scan.py`` rejects credential-shaped literals anywhere in tracked
    production source, comments included, and it is right to. The executable
    versions live in ``tests/test_secret_scanner_paths.py``, under the ``tests/``
    tree that scan deliberately excludes -- which is the only place a real
    credential shape belongs, and where it is checked rather than merely claimed.

    Base64-only characters (``+``, ``=``) are excluded from a valid segment, so
    padded blobs containing ``/`` cannot pose as paths.
    """
    if "/" not in token and "\\" not in token:
        return False
    segments = [seg for seg in token.replace("\\", "/").split("/") if seg]
    if len(segments) < 2:
        return False
    for segment in segments:
        if not _PATH_SEGMENT.match(segment):
            return False
        # A single segment long and random enough to be a credential keeps its
        # redaction even when it sits inside an otherwise ordinary path.
        if (
            len(segment) >= _credential_like_min_len(segment)
            and shannon_entropy(segment) >= _ENTROPY_THRESHOLD
        ):
            return False
    return True


def _is_false_positive_base64(token: str) -> bool:
    """Heuristic to exclude common non-secret base64-looking strings."""
    # CSS data URIs, SVG path data, etc.
    if token.startswith("data:") or token.startswith("image/"):
        return True
    # Common MIME-type prefixes inside base64
    if "text/" in token or "application/" in token or "image/" in token:
        return True
    return False


def _sliding_window_entropy_scan(payload: str) -> list[tuple[int, int, str]]:
    """Return a list of (start, end, label) for secrets found via sliding window.

    Scans 20–80 character windows across *payload* looking for high-entropy
    clusters that are mostly base64-alphabet characters.  This catches
    Base64-encoded secrets that span whitespace or token boundaries.
    """
    found: list[tuple[int, int, str]] = []
    if len(payload) < _SLIDE_WINDOW_MIN:
        return found

    n = len(payload)
    # Step size: every 5 chars is a good balance between coverage and speed.
    step = 5

    for i in range(0, n - _SLIDE_WINDOW_MIN + 1, step):
        for window_size in range(_SLIDE_WINDOW_MIN, _SLIDE_WINDOW_MAX + 1, step):
            j = i + window_size
            if j > n:
                break
            window = payload[i:j]
            # Extract only base64-alphabet characters.
            b64_chars = [c for c in window if c in _BASE64_ALPHABET]
            ratio = len(b64_chars) / window_size
            if ratio < _SLIDE_BASE64_RATIO:
                continue
            candidate = "".join(b64_chars)
            if len(candidate) < _ENTROPY_MIN_LEN:
                continue
            if _is_false_positive_base64(candidate):
                continue
            if _is_code_names(candidate):
                continue
            if shannon_entropy(candidate) >= _ENTROPY_THRESHOLD:
                # Require contextual confirmation to reduce false positives.
                if _has_secret_context(payload, i):
                    found.append((i, j, "HIGH_ENTROPY"))
                    # Skip past this window to avoid overlapping matches.
                    break
    return found


def _redacted_spans(text: str) -> list[tuple[int, int]]:
    """Return the (start, end) spans of all ``<REDACTED:...>`` markers in *text*."""
    spans: list[tuple[int, int]] = []
    for m in re.finditer(r"<REDACTED:[A-Za-z0-9_]+:[a-f0-9]{8}>", text):
        spans.append((m.start(), m.end()))
    return spans


def _is_inside_redacted(pos: int, spans: list[tuple[int, int]]) -> bool:
    """Return *True* if *pos* falls inside any of the *spans*."""
    for start, end in spans:
        if start <= pos < end:
            return True
    return False


def _hide(
    pattern: "re.Pattern[str]",
    replace: "Callable[[re.Match[str]], str]",
    text: str,
    places: "array[int]",
) -> "tuple[str, array[int]]":
    """``pattern.sub`` that keeps each character's place in the payload.

    A marker is longer or shorter than what it hides. After the first one an
    offset in the text is no longer an offset in the payload, so *places* says
    for each character where it stood there; a marker's own characters: -1.
    """
    parts: list[str] = []
    kept = array("q")
    last = 0
    for match in pattern.finditer(text):
        said = replace(match)
        if said == match.group(0):
            continue
        parts += (text[last : match.start()], said)
        kept += places[last : match.start()]
        kept.extend([-1] * len(said))
        last = match.end()
    if not parts:
        return text, places
    return "".join(parts) + text[last:], kept + places[last:]


def _hide_found(
    found: list[tuple[int, int, str]], payload: str, text: str, places: "array[int]"
) -> str:
    """Hide in *text* whatever stood at the *found* places of the payload.

    Finds that overlap are one. Where a part is hidden already, the rest is hidden
    too: a visible tail is half a secret.
    """
    regions: list[tuple[int, int, str]] = []
    for begins, ends, label in found:
        if regions and begins < regions[-1][1]:
            first, last, name = regions[-1]
            regions[-1] = (first, max(last, ends), name)
        else:
            regions.append((begins, ends, label))
    parts: list[str] = []
    current = 0
    hiding = False
    for sign, place in zip(text, places):
        if place < 0:  # a marker's own character
            parts.append(sign)
            hiding = False
            continue
        while current < len(regions) and regions[current][1] <= place:
            current += 1
            hiding = False
        if current == len(regions) or place < regions[current][0]:
            parts.append(sign)
        elif not hiding:
            begins, ends, label = regions[current]
            parts.append(f"<REDACTED:{label}:{_fingerprint(payload[begins:ends])}>")
            hiding = True
    return "".join(parts)


class SecretScannerAuthority:
    """Own the secret detection and redaction boundary (Decision A / organ 3).

    Module-level :func:`scan_and_redact` remains the production entrypoint; it
    delegates to the process singleton :data:`_SECRET_SCANNER`.
    """

    def scan_and_redact(self, payload: str) -> ScanResult:
        """Detect and redact secrets in *payload*.

        Runs the named-regex pass first, then an entropy pass over any remaining
        long tokens, then a sliding-window pass for Base64 secrets that span
        token boundaries.  Contextual filtering reduces false positives while
        maintaining detection of real secrets.

        Returns the scrubbed text, whether anything was detected, and the
        distinct finding labels (e.g. ``("AWS_ACCESS_KEY", "HIGH_ENTROPY")``).
        """
        if not payload or not isinstance(payload, str):
            return ScanResult(scrubbed=payload, detected=False, findings=())

        findings: list[str] = []
        scrubbed = payload
        places = array("q", range(len(payload)))

        # Pass 1 — named credential formats.
        for name, pattern in _NAMED_PATTERNS:

            def _replace(
                match: "re.Match[str]",
                _name: str = name,
                _places: "array[int]" = places,
            ) -> str:
                # For the broad AWS_SECRET_KEY pattern, require AWS context around
                # its place in the payload. Without a place there: hide it.
                if _name == "AWS_SECRET_KEY":
                    place = _places[match.start()]
                    if place >= 0 and not _has_aws_context(payload, place):
                        return match.group(0)
                findings.append(_name)
                return f"<REDACTED:{_name}:{_fingerprint(match.group(0))}>"

            scrubbed, places = _hide(pattern, _replace, scrubbed, places)

        # After Pass 1, record where the redacted markers are so Pass 2 never
        # re-processes the hash fingerprints inside them.
        redacted_spans = _redacted_spans(scrubbed)

        # Pass 2 — high-entropy tokens the named patterns did not already redact.
        def _entropy_replace(match: "re.Match[str]") -> str:
            # Skip if this match is inside an already-redacted marker.
            if _is_inside_redacted(match.start(), redacted_spans):
                return match.group(0)
            token = match.group(0)
            # A filesystem path is not a credential. Checked here because Pass 2
            # has no context gate -- unlike Pass 3, which requires
            # _has_secret_context before redacting.
            if _is_filesystem_path(token):
                return token
            if _is_camel_case_name(token):
                return token
            if (
                len(token) >= _credential_like_min_len(token)
                and shannon_entropy(token) >= _ENTROPY_THRESHOLD
            ):
                findings.append("HIGH_ENTROPY")
                return f"<REDACTED:HIGH_ENTROPY:{_fingerprint(token)}>"
            return token

        scrubbed, places = _hide(_ENTROPY_TOKEN, _entropy_replace, scrubbed, places)

        # Pass 3 — sliding-window entropy for Base64 spanning token boundaries.
        # The scan speaks of places in the payload, so what it found is looked for
        # at those places in the text as it stands now.
        found = _sliding_window_entropy_scan(payload)
        if found:
            shown = _hide_found(found, payload, scrubbed, places)
            if shown != scrubbed:
                findings.extend(label for _, _, label in found)
                scrubbed = shown

        # De-duplicate findings while preserving first-seen order.
        unique_findings = tuple(dict.fromkeys(findings))
        return ScanResult(
            scrubbed=scrubbed,
            detected=bool(unique_findings),
            findings=unique_findings,
        )


_SECRET_SCANNER = SecretScannerAuthority()


def scan_and_redact(payload: str) -> ScanResult:
    """Detect and redact secrets in *payload*.

    Runs the named-regex pass first, then an entropy pass over any remaining
    long tokens, then a sliding-window pass for Base64 secrets that span
    token boundaries.  Contextual filtering reduces false positives while
    maintaining detection of real secrets.

    Returns the scrubbed text, whether anything was detected, and the
    distinct finding labels (e.g. ``("AWS_ACCESS_KEY", "HIGH_ENTROPY")``).
    """
    return _SECRET_SCANNER.scan_and_redact(payload)
