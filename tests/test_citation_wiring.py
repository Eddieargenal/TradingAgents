"""The analyst-node wrapper runs the citation validator against the active
ledger and records the audit (ADR-0001 wiring).

Imports tradingagents.graph.setup, which pulls langgraph/langchain, so this runs
in the full CI env (the validator's own logic is covered dependency-free in
test_citation_validator).
"""
import pytest

from tradingagents.dataflows.provenance import ProvenanceLedger, ledger_scope
from tradingagents.graph.setup import _with_citation_validation


@pytest.mark.unit
def test_wrapper_flags_fabricated_url_and_records_audit():
    def fake_node(state):
        return {
            "messages": ["unused"],
            "news_report": "Claim [1].\n\n## Sources\n[1] https://made.up/x\n",
        }

    wrapped = _with_citation_validation(fake_node, "news_report")
    led = ProvenanceLedger()  # nothing fetched -> the cited URL is unverified
    with ledger_scope(led):
        result = wrapped({})

    assert "[source unverified]" in result["news_report"]
    assert "https://made.up/x" not in result["news_report"]
    audits = led.audits()
    assert len(audits) == 1
    assert audits[0]["report_key"] == "news_report"
    assert audits[0]["unverified"] == 1


@pytest.mark.unit
def test_wrapper_is_noop_on_tool_turn_and_without_ledger():
    # Tool-call turn: empty report -> untouched, no audit.
    def tool_turn(state):
        return {"messages": ["tc"], "news_report": ""}

    wrapped = _with_citation_validation(tool_turn, "news_report")
    led = ProvenanceLedger()
    with ledger_scope(led):
        result = wrapped({})
    assert result["news_report"] == ""
    assert led.audits() == []

    # No active ledger (e.g. a node invoked outside a run) -> passthrough.
    def final_turn(state):
        return {"news_report": "X [1].\n\n## Sources\n[1] https://made.up/x\n"}

    out = _with_citation_validation(final_turn, "news_report")({})
    assert "[source unverified]" not in out["news_report"]


if __name__ == "__main__":
    import sys

    sys.exit(pytest.main([__file__, "-q"]))
