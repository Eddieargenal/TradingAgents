"""Citation traceability end-to-end touch points (ADR-0001):

- the run manifest grows a ``provenance`` section (fetched sources + derived-metric
  queries + per-report citation audits), and omits it when there is no ledger;
- every downstream (non-analyst) agent attributes facts to analyst reports rather
  than re-citing URLs (two-level traceability), guarded by source-text coverage.
"""
from pathlib import Path

import pytest

from tradingagents.dataflows.provenance import ProvenanceLedger
from tradingagents.manifest import build_manifest

_AGENTS_DIR = Path(__file__).resolve().parents[1] / "tradingagents" / "agents"

# Every node downstream of the analysts whose text reaches the saved report.
DOWNSTREAM_AGENTS = [
    "researchers/bull_researcher.py",
    "researchers/bear_researcher.py",
    "managers/research_manager.py",
    "managers/portfolio_manager.py",
    "risk_mgmt/aggressive_debator.py",
    "risk_mgmt/conservative_debator.py",
    "risk_mgmt/neutral_debator.py",
    "trader/trader.py",
]


def _cfg(**overrides):
    cfg = {"llm_provider": "openrouter", "data_vendors": {}}
    cfg.update(overrides)
    return cfg


@pytest.mark.unit
class TestManifestProvenanceSection:
    def test_provenance_section_records_sources_metrics_and_audits(self):
        led = ProvenanceLedger()
        led.record_source("https://example.com/a", "news", "Headline")
        led.record_metric("fred", "UNRATE", "2026-01-01..2026-06-01")
        led.add_audit(
            {
                "report_key": "news_report",
                "total": 2,
                "unverified": 1,
                "unverified_rate": 0.5,
                "confidence_downgraded": False,
                "citations": [],
            }
        )
        m = build_manifest(_cfg(), "NVDA", "2026-06-12", ["news"], env={}, provenance=led)

        prov = m["provenance"]
        assert prov["sources"][0]["url"] == "https://example.com/a"
        assert prov["metrics"][0]["token"] == "fred:UNRATE@2026-01-01..2026-06-01"
        assert prov["citation_audits"][0]["report_key"] == "news_report"

    def test_no_ledger_omits_section(self):
        m = build_manifest(_cfg(), "NVDA", "2026-06-12", ["news"], env={})
        assert "provenance" not in m


@pytest.mark.unit
@pytest.mark.parametrize("rel", DOWNSTREAM_AGENTS)
def test_downstream_agent_applies_attribution_instruction(rel):
    path = _AGENTS_DIR / rel
    assert path.exists(), f"missing agent module: {rel}"
    src = path.read_text(encoding="utf-8")
    assert "get_attribution_instruction()" in src, (
        f"{rel} does not apply get_attribution_instruction(); downstream stages "
        f"must attribute facts to analyst reports, not re-cite URLs (ADR-0001)."
    )


if __name__ == "__main__":
    import sys

    sys.exit(pytest.main([__file__, "-q"]))
