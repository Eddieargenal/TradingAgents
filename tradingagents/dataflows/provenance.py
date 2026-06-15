"""Fetch-time provenance ledger (ADR-0001).

The run's ground-truth record of *what the tools actually fetched*, captured at
fetch time rather than reconstructed from the final message state — the latter
would miss the pre-fetch (sentiment) path and break under message trimming.

Two kinds of fact, recorded two ways (see CONTEXT.md):

- A **Sourced claim** (news / Reddit / StockTwits / Polymarket) is backed by a
  **full source URL** — recorded with :func:`record_source`.
- A **Derived metric** (yfinance / FRED / Alpha Vantage computed values) has no
  per-number webpage, so it carries **structured provenance** (vendor +
  instrument + detail) — recorded with :func:`record_metric`.

The active ledger is held in a :class:`contextvars.ContextVar`, set for the
duration of a run via :func:`ledger_scope`. Data formatters call the
module-level :func:`record_source` / :func:`record_metric`, which resolve the
active ledger and no-op when none is set (so the fetchers stay usable outside a
graph run and in unit tests). Because the formatters run inside ``graph.invoke``
— for both tool-calling analysts and the sentiment pre-fetch — a single
mechanism covers every acquisition path.

The downstream **citation validator** (ADR-0001 step 3) treats
:meth:`ProvenanceLedger.has_url` as the membership test: a URL a report cites is
legitimate only if it was actually fetched.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

# ---------------------------------------------------------------------------
# URL normalization
# ---------------------------------------------------------------------------

# Query keys dropped before comparison — tracking params that don't change the
# document a URL points at. Matching is otherwise normalized-exact (ADR-0001).
_TRACKING_PREFIXES = ("utm_",)
_TRACKING_KEYS = {"ref", "ref_src", "ref_url", "fbclid", "gclid", "cmpid"}


def normalize_url(url: str) -> str:
    """Canonicalize a URL for normalized-exact matching.

    Lowercases scheme and host, drops a default port, strips the fragment and
    common tracking query params, and removes a trailing slash on the path.
    Returns ``""`` for falsy/space-only input. Anything that doesn't parse as an
    ``http(s)`` URL is returned stripped-but-otherwise-unchanged, so a non-URL
    token can never silently compare equal to a real source.
    """
    if not url or not url.strip():
        return ""
    raw = url.strip()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return raw

    scheme = parts.scheme.lower()
    host = parts.hostname or ""
    host = host.lower()
    if parts.port and not (
        (scheme == "http" and parts.port == 80)
        or (scheme == "https" and parts.port == 443)
    ):
        host = f"{host}:{parts.port}"

    path = parts.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    kept = []
    for pair in parts.query.split("&"):
        if not pair:
            continue
        key = pair.split("=", 1)[0]
        low = key.lower()
        if low in _TRACKING_KEYS or any(low.startswith(p) for p in _TRACKING_PREFIXES):
            continue
        kept.append(pair)
    query = "&".join(kept)

    return urlunsplit((scheme, host, path, query, ""))


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceCitation:
    """A discrete external document a report may cite by URL."""

    url: str  # normalized full source URL
    source_type: str  # "news" | "reddit" | "stocktwits" | "polymarket"
    title: str = ""  # short human label, best-effort


@dataclass(frozen=True)
class MetricProvenance:
    """The origin of a derived metric — no per-number URL exists."""

    vendor: str  # "yfinance" | "fred" | "alpha_vantage"
    instrument: str  # symbol or series id, e.g. "NVDA", "UNRATE"
    detail: str = ""  # date/range/series/endpoint, e.g. "2026-06-01..2026-06-12/daily"

    def as_token(self) -> str:
        """Compact ``vendor:instrument@detail`` identifier."""
        base = f"{self.vendor}:{self.instrument}"
        return f"{base}@{self.detail}" if self.detail else base


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------


@dataclass
class ProvenanceLedger:
    """The Provenance set for one run.

    Sources are de-duplicated by normalized URL (first title/type wins); metrics
    are de-duplicated by their ``vendor:instrument@detail`` token. The ledger
    also collects the per-report citation audits the validator produces, so it is
    the single per-run record the manifest writer serializes (ADR-0001 step 5).
    """

    _sources: dict[str, SourceCitation] = field(default_factory=dict)
    _metrics: dict[str, MetricProvenance] = field(default_factory=dict)
    _audits: list[dict] = field(default_factory=list)

    def record_source(self, url: str, source_type: str, title: str = "") -> None:
        norm = normalize_url(url)
        if not norm or norm in self._sources:
            return
        self._sources[norm] = SourceCitation(norm, source_type, (title or "").strip())

    def record_metric(self, vendor: str, instrument: str, detail: str = "") -> None:
        if not vendor or not instrument:
            return
        entry = MetricProvenance(vendor, instrument, detail)
        self._metrics.setdefault(entry.as_token(), entry)

    def has_url(self, url: str) -> bool:
        """Whether ``url`` was actually fetched (normalized-exact)."""
        return normalize_url(url) in self._sources

    @property
    def source_urls(self) -> set[str]:
        return set(self._sources)

    def sources(self) -> list[SourceCitation]:
        return list(self._sources.values())

    def metrics(self) -> list[MetricProvenance]:
        return list(self._metrics.values())

    def add_audit(self, audit: dict) -> None:
        """Record a per-report citation audit (from the citation validator)."""
        self._audits.append(audit)

    def audits(self) -> list[dict]:
        return list(self._audits)

    def to_manifest(self) -> dict:
        """Serializable provenance snapshot for the run manifest (ADR-0001 step 5)."""
        return {
            "sources": [
                {"url": s.url, "source_type": s.source_type, "title": s.title}
                for s in self._sources.values()
            ],
            "metrics": [
                {
                    "vendor": m.vendor,
                    "instrument": m.instrument,
                    "detail": m.detail,
                    "token": m.as_token(),
                }
                for m in self._metrics.values()
            ],
            "citation_audits": list(self._audits),
        }


# ---------------------------------------------------------------------------
# Active-ledger plumbing
# ---------------------------------------------------------------------------

_active: contextvars.ContextVar[ProvenanceLedger | None] = contextvars.ContextVar(
    "tradingagents_provenance_ledger", default=None
)


def active_ledger() -> ProvenanceLedger | None:
    """The ledger for the current run, or ``None`` outside a :func:`ledger_scope`."""
    return _active.get()


@contextmanager
def ledger_scope(ledger: ProvenanceLedger):
    """Bind ``ledger`` as the active ledger for the duration of the block."""
    token = _active.set(ledger)
    try:
        yield ledger
    finally:
        _active.reset(token)


def record_source(url: str, source_type: str, title: str = "") -> None:
    """Record a fetched source URL on the active ledger (no-op if none)."""
    ledger = _active.get()
    if ledger is not None and url:
        ledger.record_source(url, source_type, title)


def record_metric(vendor: str, instrument: str, detail: str = "") -> None:
    """Record a fetched derived-metric query on the active ledger (no-op if none)."""
    ledger = _active.get()
    if ledger is not None:
        ledger.record_metric(vendor, instrument, detail)
