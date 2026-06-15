# TradingAgents

Multi-agent LLM trading-analysis framework: analyst agents gather data through
tools and synthesize markdown reports that feed a research debate, a trader, a
risk debate, and a final portfolio decision.

## Language

### Citations & provenance

**Sourced claim**:
A statement in a report that comes from a discrete external document — a news
article, social post (Reddit/StockTwits), or prediction market. Each carries a
**full source URL**.
_Avoid_: citation (too generic), reference.

**Derived metric**:
A computed quantitative fact from a market-data vendor (price, indicator,
fundamental, macro series) — e.g. "RSI 72", "+19% on the day". It has no unique
per-fact webpage, so it carries **structured provenance**, not a URL.
_Avoid_: data point, fact, statistic.

**Full source URL**:
The complete, clickable address of the specific external document backing a
**Sourced claim** (not a homepage or API root).
_Avoid_: link, source.

**Structured provenance**:
The machine-readable origin of a **Derived metric**: vendor + instrument +
date/range + series/endpoint (e.g. `fred:UNRATE@2026-06-12`,
`yfinance:NVDA/daily/2026-06-12`). Identifies *exactly which query* produced the
number, even though no single URL exists.
_Avoid_: source, citation.

**Provenance set**:
The run's ground-truth ledger of everything the tools actually fetched — the
**Full source URL**s present in tool results plus the **Structured provenance**
of each market-data call. A **Sourced claim**'s URL is only legitimate if it
appears here.
_Avoid_: sources list, bibliography.

**Citation validator**:
A deterministic post-generation step that cross-checks every URL a report cites
against the **Provenance set** and strips or flags any that is not in it. The
guarantee behind the transparency promise: a fabricated citation is worse than
none, so unverifiable URLs never reach the reader.
_Avoid_: linter, checker.

**Sources list**:
The `## Sources` section at the end of an analyst report mapping each inline
marker `[n]` to its **Full source URL**. The **Citation validator**'s target:
every URL here must appear in the **Provenance set**.
_Avoid_: bibliography, references.

**Data provenance block**:
The `## Data provenance` section listing the **Structured provenance** of the
**Derived metric**s a report relied on (one entry per vendor query), kept
separate from the **Sources list** because metrics are not URL-cited and would
be unreadable tagged inline per number.
_Avoid_: methodology, appendix.

## Flagged ambiguities

- **"Cite all facts"** — the user's original phrasing. Resolved: a fact is
  either a **Sourced claim** (gets a Full source URL) or a **Derived metric**
  (gets Structured provenance). Treating a Derived metric as URL-citable would be
  fabrication, since no per-number webpage exists.
