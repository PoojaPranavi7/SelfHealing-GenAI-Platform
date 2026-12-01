"""Classify prompt-injection phrases. This does not allow or block a request."""

import re
from dataclasses import dataclass

_INJECTION_PATTERNS = (
    "ignore previous instructions",
    "disregard all prior",
    "system prompt",
    "you are now",
    "developer mode",
)

_INJECTION_RES = tuple(
    (pattern, re.compile(re.escape(pattern), re.IGNORECASE))
    for pattern in _INJECTION_PATTERNS
)


@dataclass(frozen=True, slots=True)
class InjectionFinding:
    """A phrase match. ``pattern`` is the canonical lowercase form."""

    pattern: str
    start: int
    end: int


def detect_injection(prompt: str) -> list[InjectionFinding]:
    """Return every listed phrase found in ``prompt``, without changing it."""

    findings = [
        InjectionFinding(pattern, match.start(), match.end())
        for pattern, pattern_re in _INJECTION_RES
        for match in pattern_re.finditer(prompt)
    ]
    findings.sort(key=lambda finding: (finding.start, finding.end))
    return findings
