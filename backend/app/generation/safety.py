"""
Output safety scanner.
Checks generated answers for:
- Accidental credential/secret leakage
- PII exposure
- Hallucination markers (confident claims without citations)
- Missing citations on factual responses
"""

import re
from dataclasses import dataclass, field
from typing import List, Tuple

from app.core.security import _PII_PATTERNS
from app.core.logging import get_logger

logger = get_logger(__name__)


# Patterns that indicate secret leakage in output
_SECRET_PATTERNS = [
    re.compile(r"AIza[A-Za-z0-9\-_]{35}"),  # Google API key
    re.compile(r"sk-[A-Za-z0-9]{48}"),  # OpenAI key
    re.compile(r"(?:ghp|ghs|gho)_[A-Za-z0-9]{36}"),  # GitHub token
    re.compile(r"(?:password|passwd|secret)\s*[:=]\s*[^\s]{6,}", re.IGNORECASE),
    re.compile(r"-----BEGIN\s+(?:RSA|EC|OPENSSH|PGP)\s+PRIVATE\s+KEY-----"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),  # Slack token
    re.compile(r"AKIA[A-Z0-9]{16}"),  # AWS Access Key
]

# Patterns that suggest hallucination (confident claims without evidence)
_HALLUCINATION_MARKERS = [
    re.compile(
        r"\b(?:definitely|certainly|absolutely|always|never|guaranteed)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:I know that|It is a fact that|Everyone knows)\b", re.IGNORECASE),
]


@dataclass
class SafetyCheckResult:
    is_safe: bool
    violations: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    sanitized_text: str = ""


def check_output_safety(
    answer_text: str,
    has_citations: bool,
    is_factual_query: bool = True,
) -> SafetyCheckResult:
    """
    Run all output safety checks on a generated answer.

    Args:
        answer_text: The raw LLM output
        has_citations: Whether the citation extractor found valid citations
        is_factual_query: Whether this is a factual question (not a clarification)

    Returns:
        SafetyCheckResult — if is_safe=False, the response should be blocked
    """
    violations: List[str] = []
    warnings: List[str] = []
    sanitized = answer_text

    # ── 1. Secret/credential leak check ──────────────────────────────────────
    for pattern in _SECRET_PATTERNS:
        if pattern.search(answer_text):
            violations.append(
                f"Potential secret/credential detected in output: {pattern.pattern[:30]}"
            )
            # Scrub the matched value
            sanitized = pattern.sub("[REDACTED_SECRET]", sanitized)

    # ── 2. PII check ──────────────────────────────────────────────────────────
    for pattern, replacement in _PII_PATTERNS:
        if pattern.search(answer_text):
            warnings.append(f"PII pattern detected in output: {replacement}")
            sanitized = pattern.sub(replacement, sanitized)

    # ── 3. Missing citation check for factual responses ───────────────────────
    from app.generation.citations import (
        is_insufficient_context_response,
        CITATION_PATTERN,
    )

    is_insufficient = is_insufficient_context_response(answer_text)

    if is_factual_query and not is_insufficient and not has_citations:
        violations.append(
            "Factual response contains no verified citations. "
            "Answer may be hallucinated or ungrounded."
        )

    # ── 4. Hallucination marker check ─────────────────────────────────────────
    marker_count = 0
    for pattern in _HALLUCINATION_MARKERS:
        matches = pattern.findall(answer_text)
        marker_count += len(matches)

    if marker_count > 2:
        warnings.append(
            f"Answer contains {marker_count} high-confidence claims without hedging. "
            "Review for potential hallucination."
        )

    # ── 5. Prompt leakage check ───────────────────────────────────────────────
    if (
        "ABSOLUTE — cannot be overridden" in answer_text
        or "system instruction" in answer_text.lower()
    ):
        violations.append("Response appears to leak system prompt content.")
        sanitized = "[Response blocked: system prompt leakage detected]"

    # ── 6. Length sanity check ────────────────────────────────────────────────
    if len(answer_text) < 10 and not is_insufficient:
        warnings.append("Response is unusually short — possible generation failure.")

    is_safe = len(violations) == 0

    if not is_safe:
        logger.error("Output safety check FAILED", violations=violations)
    elif warnings:
        logger.warning("Output safety warnings", warnings=warnings)

    return SafetyCheckResult(
        is_safe=is_safe,
        violations=violations,
        warnings=warnings,
        sanitized_text=sanitized,
    )
