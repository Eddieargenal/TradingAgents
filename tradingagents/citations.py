"""Citation validator (ADR-0001).

A deterministic post-generation step that cross-checks every URL a report cites
in its ``## Sources`` list against the run's :class:`ProvenanceLedger` — the
ground-truth set of what the tools actually fetched. A cited URL that was never
fetched is *stripped* and its inline ``[n]`` markers are *flagged*
``[source unverified]``; a high unverified rate downgrades the report's stated
confidence. The guarantee is **citation** integrity, not **fact** integrity: a
model can fabricate both a claim and its URL, and the flag is the honest
"distrust this" signal that a fabricated citation is worse than none.

The validator is a pure function of ``(report_text, ledger)`` so it is fully
testable without the graph; the graph wires it in after each analyst report and
records the returned audit on the ledger.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tradingagents.dataflows.provenance import ProvenanceLedger

# A report whose cited URLs are at least this fraction unverified has its stated
# confidence downgraded one notch — enough fabrication to distrust the whole.
HIGH_UNVERIFIED_THRESHOLD = 0.5

_UNVERIFIED_FLAG = "[source unverified]"

# A `## Sources` (or `## Source`) header, case-insensitive, on its own line.
_SOURCES_HEADER = re.compile(r"(?im)^[ \t]*#{1,6}[ \t]*sources?[ \t]*$")
# A sources line: `[n] <url>` (the url runs to end-of-line / whitespace).
_SOURCE_LINE = re.compile(r"^[ \t]*\[(\d+)\][ \t]*(\S.*?)[ \t]*$")
# `**Confidence:** High` style line produced by render_sentiment_report.
_CONFIDENCE_LINE = re.compile(r"(?im)^(\*\*Confidence:\*\*[ \t]*)(\w+)(.*)$")

_CONFIDENCE_ORDER = ["low", "medium", "high"]


@dataclass
class CitationAudit:
    """Per-report outcome of validation (serialized into the run manifest)."""

    report_key: str
    citations: list[dict] = field(default_factory=list)  # {marker, url, verified}
    unverified_rate: float = 0.0
    confidence_downgraded: bool = False

    @property
    def total(self) -> int:
        return len(self.citations)

    @property
    def unverified(self) -> int:
        return sum(1 for c in self.citations if not c["verified"])

    def to_dict(self) -> dict:
        return {
            "report_key": self.report_key,
            "citations": list(self.citations),
            "total": self.total,
            "unverified": self.unverified,
            "unverified_rate": round(self.unverified_rate, 4),
            "confidence_downgraded": self.confidence_downgraded,
        }


def _split_sources_section(report: str) -> tuple[str, str, str]:
    """Split a report into ``(body, sources_header_line, sources_lines_blob)``.

    Splits at the *last* ``## Sources`` header so a body mention of the word
    can't be mistaken for the section. Returns ``(report, "", "")`` when there is
    no sources section.
    """
    matches = list(_SOURCES_HEADER.finditer(report))
    if not matches:
        return report, "", ""
    last = matches[-1]
    body = report[: last.start()]
    header = report[last.start() : last.end()]
    rest = report[last.end() :]
    return body, header, rest


def _flag_inline_marker(body: str, n: int) -> str:
    """Append the unverified flag after each inline ``[n]`` in ``body`` (once)."""
    # Match `[n]` not already followed by the flag, so re-running is idempotent.
    pattern = re.compile(r"\[" + str(n) + r"\](?!\s*" + re.escape(_UNVERIFIED_FLAG) + ")")
    return pattern.sub(f"[{n}] {_UNVERIFIED_FLAG}", body)


def _downgrade_confidence(body: str) -> tuple[str, bool]:
    """Lower a ``**Confidence:** X`` line by one notch. Returns (text, changed)."""
    changed = False

    def repl(m: re.Match) -> str:
        nonlocal changed
        level = m.group(2).strip().lower()
        if level in _CONFIDENCE_ORDER:
            idx = _CONFIDENCE_ORDER.index(level)
            if idx > 0:
                changed = True
                lowered = _CONFIDENCE_ORDER[idx - 1].capitalize()
                return f"{m.group(1)}{lowered}{m.group(3)} _(downgraded: unverified citations)_"
        return m.group(0)

    return _CONFIDENCE_LINE.sub(repl, body, count=1), changed


def validate_report_citations(
    report: str,
    ledger: ProvenanceLedger,
    report_key: str = "",
) -> tuple[str, CitationAudit]:
    """Validate and (where needed) repair a report's citations.

    Cross-checks each ``[n] <url>`` in the report's ``## Sources`` list against
    ``ledger``. Unverified URLs are stripped (replaced by the flag) in the list
    and their inline markers flagged in the prose; when the unverified rate
    crosses :data:`HIGH_UNVERIFIED_THRESHOLD`, a stated confidence line is
    downgraded one notch. Returns the possibly-mutated report and the audit.

    A report with no ``## Sources`` section is returned unchanged with an empty
    audit — there is nothing to verify.
    """
    if not report:
        return report, CitationAudit(report_key=report_key)

    body, header, sources_blob = _split_sources_section(report)
    if not header:
        return report, CitationAudit(report_key=report_key)

    citations: list[dict] = []
    new_source_lines: list[str] = []
    unverified_markers: list[int] = []

    for line in sources_blob.splitlines():
        m = _SOURCE_LINE.match(line)
        if not m:
            new_source_lines.append(line)
            continue
        marker = int(m.group(1))
        url = m.group(2).strip()
        verified = ledger.has_url(url)
        citations.append({"marker": marker, "url": url, "verified": verified})
        if verified:
            new_source_lines.append(line)
        else:
            # Strip the fabricated URL from the list; the claim still shows a
            # flagged marker in the prose so the reader sees it was unverifiable.
            unverified_markers.append(marker)
            new_source_lines.append(f"[{marker}] {_UNVERIFIED_FLAG}")

    total = len(citations)
    n_unverified = len(unverified_markers)
    rate = (n_unverified / total) if total else 0.0

    # Flag the inline markers of the unverified claims in the prose body.
    for marker in unverified_markers:
        body = _flag_inline_marker(body, marker)

    downgraded = False
    if rate >= HIGH_UNVERIFIED_THRESHOLD and n_unverified:
        body, downgraded = _downgrade_confidence(body)

    new_report = body + header + "\n".join(new_source_lines)

    audit = CitationAudit(
        report_key=report_key,
        citations=citations,
        unverified_rate=rate,
        confidence_downgraded=downgraded,
    )
    return new_report, audit
