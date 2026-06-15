"""Fetch-time provenance ledger (ADR-0001).

Covers the ledger/URL-normalization core, the active-ledger scoping, and that the
data formatters actually surface canonical URLs and record what they fetched —
sourced claims (reddit / stocktwits / polymarket / news) as URLs and derived
metrics (FRED) as structured provenance. All network access is mocked.
"""
import json
import unittest
from unittest import mock

import pytest

from tradingagents.dataflows import fred, polymarket, reddit, stocktwits
from tradingagents.dataflows.provenance import (
    ProvenanceLedger,
    active_ledger,
    ledger_scope,
    normalize_url,
    record_metric,
    record_source,
)


@pytest.mark.unit
class NormalizeUrlTests(unittest.TestCase):
    def test_trailing_slash_host_case_and_fragment_normalized(self):
        a = normalize_url("https://Example.COM/a/b/#section")
        b = normalize_url("https://example.com/a/b")
        self.assertEqual(a, b)

    def test_tracking_params_stripped_but_real_query_kept(self):
        self.assertEqual(
            normalize_url("https://x.com/p?utm_source=t&id=5&ref=abc"),
            "https://x.com/p?id=5",
        )

    def test_default_port_dropped(self):
        self.assertEqual(
            normalize_url("https://x.com:443/p"), normalize_url("https://x.com/p")
        )

    def test_non_url_returned_stripped_not_matched(self):
        # A bare token must never normalize to a real URL.
        self.assertEqual(normalize_url("  not a url  "), "not a url")
        self.assertNotEqual(normalize_url("not a url"), normalize_url("https://x.com"))

    def test_empty_is_empty(self):
        self.assertEqual(normalize_url(""), "")
        self.assertEqual(normalize_url("   "), "")


@pytest.mark.unit
class LedgerCoreTests(unittest.TestCase):
    def test_sources_deduped_by_normalized_url(self):
        led = ProvenanceLedger()
        led.record_source("https://x.com/a/", "news", "First")
        led.record_source("https://x.com/a", "news", "Dup")  # same after normalize
        self.assertEqual(len(led.sources()), 1)
        self.assertTrue(led.has_url("https://X.com/a/#frag"))
        self.assertFalse(led.has_url("https://x.com/other"))

    def test_metrics_deduped_by_token(self):
        led = ProvenanceLedger()
        led.record_metric("fred", "UNRATE", "2026-01-01..2026-06-01")
        led.record_metric("fred", "UNRATE", "2026-01-01..2026-06-01")
        led.record_metric("yfinance", "NVDA", "2026-06-01..2026-06-12/daily")
        self.assertEqual(len(led.metrics()), 2)

    def test_to_manifest_shape(self):
        led = ProvenanceLedger()
        led.record_source("https://x.com/a", "reddit", "t")
        led.record_metric("fred", "UNRATE", "w")
        man = led.to_manifest()
        self.assertEqual(man["sources"][0]["source_type"], "reddit")
        self.assertEqual(man["metrics"][0]["token"], "fred:UNRATE@w")


@pytest.mark.unit
class LedgerScopeTests(unittest.TestCase):
    def test_record_helpers_noop_outside_scope(self):
        self.assertIsNone(active_ledger())
        record_source("https://x.com/a", "news")  # must not raise
        record_metric("fred", "UNRATE")

    def test_scope_sets_and_resets(self):
        led = ProvenanceLedger()
        with ledger_scope(led):
            self.assertIs(active_ledger(), led)
            record_source("https://x.com/a", "news")
        self.assertIsNone(active_ledger())
        self.assertTrue(led.has_url("https://x.com/a"))


class _FakeResp:
    """Minimal urlopen() stand-in: context manager exposing .read()."""

    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.unit
class FormatterProvenanceTests(unittest.TestCase):
    def test_polymarket_records_market_url(self):
        market = {
            "question": "Fed cut in July?",
            "slug": "fed-cut-july",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.62", "0.38"]',
            "volumeNum": 1_000_000,
            "endDate": "2030-12-31T00:00:00Z",
            "closed": False,
        }
        search = {"events": [{"markets": [market]}]}
        led = ProvenanceLedger()
        with ledger_scope(led), mock.patch.object(
            polymarket, "_request", return_value=search
        ):
            out = polymarket.get_prediction_markets("fed", limit=5)
        self.assertIn("https://polymarket.com/market/fed-cut-july", out)
        self.assertTrue(led.has_url("https://polymarket.com/market/fed-cut-july"))

    def test_reddit_records_post_permalink(self):
        posts = [
            {
                "title": "NVDA to the moon",
                "score": None,
                "num_comments": None,
                "created_utc": None,
                "selftext": "",
                "url": "https://www.reddit.com/r/stocks/comments/abc/nvda/",
                "source": "rss",
            }
        ]
        led = ProvenanceLedger()
        with ledger_scope(led), mock.patch.object(
            reddit, "_fetch_subreddit", return_value=posts
        ):
            out = reddit.fetch_reddit_posts("NVDA", subreddits=("stocks",))
        self.assertIn("https://www.reddit.com/r/stocks/comments/abc/nvda/", out)
        self.assertTrue(
            led.has_url("https://www.reddit.com/r/stocks/comments/abc/nvda/")
        )

    def test_stocktwits_records_message_url(self):
        payload = {
            "messages": [
                {
                    "id": 998877,
                    "created_at": "2026-06-12T10:00:00Z",
                    "user": {"username": "trader1"},
                    "entities": {"sentiment": {"basic": "Bullish"}},
                    "body": "Loading up on $NVDA",
                }
            ]
        }
        led = ProvenanceLedger()
        with ledger_scope(led), mock.patch.object(
            stocktwits, "urlopen", return_value=_FakeResp(payload)
        ):
            out = stocktwits.fetch_stocktwits_messages("NVDA")
        url = "https://stocktwits.com/trader1/message/998877"
        self.assertIn(url, out)
        self.assertTrue(led.has_url(url))

    def test_fred_records_structured_metric_not_url(self):
        def fake_request(path, params):
            if path == "series":
                return {"seriess": [{"title": "Unemployment Rate", "units_short": "%",
                                     "frequency": "Monthly"}]}
            return {"observations": [
                {"date": "2026-01-01", "value": "4.0"},
                {"date": "2026-06-01", "value": "4.2"},
            ]}

        led = ProvenanceLedger()
        with ledger_scope(led), mock.patch.object(fred, "_request", side_effect=fake_request):
            fred.get_macro_data("unemployment", "2026-06-12")
        # Recorded as a derived metric (structured provenance), no source URL.
        self.assertEqual(led.sources(), [])
        tokens = [m.as_token() for m in led.metrics()]
        self.assertTrue(any(t.startswith("fred:UNRATE@") for t in tokens), tokens)


if __name__ == "__main__":
    unittest.main()
