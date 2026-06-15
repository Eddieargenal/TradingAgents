"""Analyst reports must instruct the two-tier citation format (ADR-0001).

Every analyst whose report can carry external facts must tell the model to mark
sourced claims with inline ``[n]`` markers resolved in a ``## Sources`` list and
to record derived metrics in a ``## Data provenance`` block — and never to invent
a URL. The three tool-calling analysts share ``get_citation_instruction()``; the
sentiment analyst, which uses structured output, carries the same contract via
its ``sources`` schema field. These guards codify the invariant so a future
refactor can't quietly drop it (mirrors test_i18n_coverage).
"""
from pathlib import Path

import pytest

_AGENTS_DIR = Path(__file__).resolve().parents[1] / "tradingagents" / "agents"
_UTILS = _AGENTS_DIR / "utils" / "agent_utils.py"

# Tool-calling analysts append the shared citation instruction to their prompt.
TOOL_CALLING_ANALYSTS = [
    "analysts/market_analyst.py",
    "analysts/news_analyst.py",
    "analysts/fundamentals_analyst.py",
]


@pytest.mark.unit
class TestCitationInstructionText:
    def test_shared_instruction_states_both_tiers_and_the_no_invent_rule(self):
        # Assert on the runtime instruction string (not source text), so string
        # concatenation across lines can't hide a missing directive.
        from tradingagents.agents.utils.agent_utils import get_citation_instruction

        text = get_citation_instruction()
        assert "## Sources" in text  # sourced-claim tier
        assert "## Data provenance" in text  # derived-metric tier
        assert "[n]" in text  # inline markers
        assert "NEVER invent" in text  # the no-fabrication rule


@pytest.mark.unit
@pytest.mark.parametrize("rel", TOOL_CALLING_ANALYSTS)
def test_tool_calling_analyst_applies_citation_instruction(rel):
    path = _AGENTS_DIR / rel
    assert path.exists(), f"missing agent module: {rel}"
    src = path.read_text(encoding="utf-8")
    assert "get_citation_instruction()" in src, (
        f"{rel} does not apply get_citation_instruction(); its report would not "
        f"carry traceable citations (ADR-0001)."
    )


@pytest.mark.unit
def test_sentiment_analyst_instructs_sources_field():
    """The sentiment analyst carries the citation contract via structured output:
    a ``sources`` field plus narrative ``[n]`` markers, not the shared helper."""
    src = (_AGENTS_DIR / "analysts" / "sentiment_analyst.py").read_text(encoding="utf-8")
    assert "sources" in src and "[n]" in src


@pytest.mark.unit
class TestSentimentSourcesRender:
    """The rendered sentiment report must emit ``## Sources`` in the same
    ``[n] <url>`` shape the validator parses — and omit it when there are none."""

    def test_sources_render_as_numbered_list(self):
        from tradingagents.agents.schemas import (
            SentimentBand,
            SentimentReport,
            render_sentiment_report,
        )

        report = SentimentReport(
            overall_band=SentimentBand.BULLISH,
            overall_score=7.0,
            confidence="high",
            narrative="Strong demand [1]; chatter bullish [2].",
            sources=["https://example.com/a", "https://example.com/b"],
        )
        out = render_sentiment_report(report)
        assert "## Sources" in out
        assert "[1] https://example.com/a" in out
        assert "[2] https://example.com/b" in out

    def test_no_sources_omits_section_and_defaults_empty(self):
        from tradingagents.agents.schemas import (
            SentimentBand,
            SentimentReport,
            render_sentiment_report,
        )

        report = SentimentReport(
            overall_band=SentimentBand.NEUTRAL,
            overall_score=5.0,
            confidence="low",
            narrative="Sources silent.",
        )
        assert report.sources == []
        assert "## Sources" not in render_sentiment_report(report)


if __name__ == "__main__":
    import sys

    sys.exit(pytest.main([__file__, "-q"]))
