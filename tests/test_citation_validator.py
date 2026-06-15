"""Citation validator (ADR-0001): verified URLs survive, fabricated URLs are
stripped and flagged, the unverified rate downgrades stated confidence, and the
pass is idempotent. Pure function over (report, ledger) — no graph needed.
"""
import unittest

import pytest

from tradingagents.citations import (
    HIGH_UNVERIFIED_THRESHOLD,
    validate_report_citations,
)
from tradingagents.dataflows.provenance import ProvenanceLedger


def _ledger(*urls: str) -> ProvenanceLedger:
    led = ProvenanceLedger()
    for u in urls:
        led.record_source(u, "news")
    return led


@pytest.mark.unit
class VerifiedCitationTests(unittest.TestCase):
    def test_verified_url_is_kept_and_not_flagged(self):
        led = _ledger("https://example.com/a")
        report = (
            "Demand is strong [1].\n\n## Sources\n[1] https://example.com/a\n"
        )
        out, audit = validate_report_citations(report, led, "news_report")
        self.assertIn("[1] https://example.com/a", out)
        self.assertNotIn("source unverified", out)
        self.assertEqual(audit.total, 1)
        self.assertEqual(audit.unverified, 0)
        self.assertEqual(audit.unverified_rate, 0.0)

    def test_verification_is_normalized_exact(self):
        # Ledger has the canonical URL; the report cites a trailing-slash/cased
        # variant — normalization makes them match.
        led = _ledger("https://example.com/a")
        report = "X [1].\n\n## Sources\n[1] https://Example.com/a/\n"
        _out, audit = validate_report_citations(report, led, "news_report")
        self.assertTrue(audit.citations[0]["verified"])


@pytest.mark.unit
class FabricatedCitationTests(unittest.TestCase):
    def test_unverified_url_stripped_and_marker_flagged(self):
        led = _ledger("https://example.com/real")
        report = (
            "Real claim [1]. Fabricated claim [2].\n\n"
            "## Sources\n"
            "[1] https://example.com/real\n"
            "[2] https://fabricated.example/xyz\n"
        )
        out, audit = validate_report_citations(report, led, "news_report")
        # Verified [1] survives untouched.
        self.assertIn("[1] https://example.com/real", out)
        self.assertNotIn("https://fabricated.example/xyz", out)  # stripped
        # Inline [2] flagged in the prose; inline [1] not.
        self.assertIn("[2] [source unverified]", out)
        self.assertIn("Real claim [1].", out)
        self.assertNotIn("Real claim [1]. [source unverified]", out)
        # Audit records both, rate 0.5.
        self.assertEqual(audit.total, 2)
        self.assertEqual(audit.unverified, 1)
        self.assertAlmostEqual(audit.unverified_rate, 0.5)

    def test_no_sources_section_is_unchanged(self):
        led = _ledger("https://example.com/a")
        report = "A plain report with no citations and a [1] that is not a source.\n"
        out, audit = validate_report_citations(report, led, "market_report")
        self.assertEqual(out, report)
        self.assertEqual(audit.total, 0)
        self.assertEqual(audit.unverified_rate, 0.0)

    def test_empty_report(self):
        out, audit = validate_report_citations("", _ledger(), "x")
        self.assertEqual(out, "")
        self.assertEqual(audit.total, 0)


@pytest.mark.unit
class ConfidenceDowngradeTests(unittest.TestCase):
    def test_high_unverified_rate_downgrades_confidence(self):
        led = _ledger()  # nothing fetched -> every URL is unverified
        report = (
            "**Overall Sentiment:** **Bullish** (Score: 7.0/10)\n"
            "**Confidence:** High\n\n"
            "Hype [1].\n\n## Sources\n[1] https://made.up/post\n"
        )
        out, audit = validate_report_citations(report, led, "sentiment_report")
        self.assertGreaterEqual(audit.unverified_rate, HIGH_UNVERIFIED_THRESHOLD)
        self.assertTrue(audit.confidence_downgraded)
        self.assertIn("**Confidence:** Medium", out)
        self.assertIn("downgraded", out)

    def test_low_unverified_rate_keeps_confidence(self):
        led = _ledger("https://example.com/a", "https://example.com/b", "https://example.com/c")
        report = (
            "**Confidence:** High\n\n"
            "A [1] B [2] C [3] D [4].\n\n## Sources\n"
            "[1] https://example.com/a\n[2] https://example.com/b\n"
            "[3] https://example.com/c\n[4] https://made.up/d\n"
        )
        out, audit = validate_report_citations(report, led, "sentiment_report")
        self.assertAlmostEqual(audit.unverified_rate, 0.25)
        self.assertFalse(audit.confidence_downgraded)
        self.assertIn("**Confidence:** High", out)


@pytest.mark.unit
class IdempotenceTests(unittest.TestCase):
    def test_running_twice_does_not_double_flag(self):
        led = _ledger()
        report = "Claim [1].\n\n## Sources\n[1] https://made.up/x\n"
        once, _ = validate_report_citations(report, led, "news_report")
        twice, _ = validate_report_citations(once, led, "news_report")
        self.assertEqual(once.count("[source unverified]"), twice.count("[source unverified]"))


if __name__ == "__main__":
    unittest.main()
