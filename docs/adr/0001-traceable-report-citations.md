---
status: accepted
---

# Traceable report citations via a fetch-time provenance ledger and a deterministic citation validator

## Context

Reports are LLM-written syntheses of tool output. We want every fact in a report
to be traceable to its origin for transparency. The naive approach — prompting the
model to "cite a source URL for every claim" — fails: LLMs emit confident,
well-formatted, fabricated URLs, producing reports that *look* more trustworthy
while being *less* traceable. A fabricated citation is worse than none.

## Decision

Two kinds of fact, cited two ways (see CONTEXT.md):

- A **Sourced claim** (news / Reddit / StockTwits / prediction market) gets a
  **Full source URL**.
- A **Derived metric** (yfinance / FRED / alpha_vantage computed values) gets
  **Structured provenance** (vendor + instrument + date/range + series), because
  no per-number webpage exists. FRED is a derived metric, not a sourced claim.

Trust comes from a deterministic check, not the model:

1. **Fetch-time Provenance set.** Every data acquisition writes to a per-run
   ledger as it happens — the tool-calling analysts via a wrapper, the
   pre-fetch (sentiment) analyst explicitly for its three blocks. Captured at
   fetch time, not reconstructed from final state (which would miss the
   pre-fetch path and break under message trimming).
2. **Citation format.** Claim-level inline `[n]` markers → a `## Sources` list
   (number → Full source URL); a separate `## Data provenance` block for
   metrics. URL matching is normalized-exact.
3. **Citation validator.** A post-generation step cross-checks every URL in the
   `## Sources` list against the Provenance set. A URL not in the set is
   stripped and its claim is visibly flagged `[source unverified]` and recorded
   in a per-run citation audit; a high unverified rate lowers the report's
   stated confidence. The validator guarantees *citation* integrity, not *fact*
   integrity (a model can fabricate both a claim and its URL; the flag is the
   honest "distrust this" signal).
4. **Two-level traceability.** Only the four analyst nodes touch external data,
   so citations are enforced there. Downstream stages (debate / trader / risk /
   portfolio manager) attribute claims to the analyst report they came from
   rather than re-citing raw URLs, giving the chain: final decision → analyst
   report → original source.
5. **Storage.** Citations live inline in the report prose (human view) *and* as
   a structured record in the run manifest (machine/audit view): per report,
   `{marker, url, verified}` for sourced claims, the structured-provenance
   entries for metrics, and the unverified rate.

## Considered options

- **Prompt-only ("just cite sources").** Rejected: no defense against
  hallucinated URLs — cannot be honestly called traceable.
- **Fully deterministic (tools return structured citation objects; an assembler
  attaches citations; the LLM never handles URLs).** Most bulletproof, but the
  LLM can't weave citations into its narrative and it requires rewriting every
  tool to return structured data instead of markdown. Deferred; the validated
  middle path preserves natural prose while still guaranteeing URL integrity.
- **Reconstruct provenance from final state.** Rejected: misses the pre-fetch
  (sentiment) path and breaks under message trimming.
- **Full citation propagation to every stage.** Rejected in favor of two-level:
  re-citing raw URLs far from where data was fetched is redundant and re-tempts
  fabrication.

## Status note

Implemented on `develop` across four slices: the fetch-time provenance ledger
and source/metric capture (`tradingagents/dataflows/provenance.py`); the two-tier
citation format in the analyst prompts and the sentiment schema; the
deterministic citation validator (`tradingagents/citations.py`) wired after each
analyst; and the manifest provenance section plus two-level downstream
attribution.

## Consequences

- The data layer gains a new obligation: discrete-item formatters
  (reddit, stocktwits, polymarket) must surface the canonical URLs already
  present in their payloads (news already does), and acquisitions must write to
  the Provenance set.
- A new validator stage runs after each analyst report and can mutate it (strip
  URLs, add flags, adjust confidence).
- The run manifest grows a citation/provenance section, building on the existing
  manifest from the observability work.
