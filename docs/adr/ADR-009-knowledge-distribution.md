# ADR-009: Knowledge distribution: recipes by default, licence-segregated packs optional

- Status: Accepted (Phase 0). Pack publication additionally requires legal review.
- Date: 2026-11-30
- Research: [../research/data-sources.md](../research/data-sources.md), [../research/licensing.md](../research/licensing.md)

## Context

Docs licences range from permissive (Apache-2.0, MIT, BSD, PostgreSQL) through attribution (CC-BY-4.0) and weak or strong copyleft (MPL-2.0, LGPL, GPL, CC-BY-SA) to non-commercial or no-derivatives (Redis, MongoDB, CIS, Google SRE books), and some are proprietary (MySQL manual, Caddy site). A chunked and embedded index is arguably an adaptation, which triggers attribution and share-alike obligations.

## Decision

1. **The repository ships recipes, not content.** Each recipe has the upstream URL, pinned commit/sha256, parser, path filters and licence metadata. Users build their index locally (`devopsllm ingest`).
2. **Fetch hierarchy:** git clone > release tarball > official dump/API > HTTP crawl. HTTP crawling is allowed only where robots.txt (RFC 9309) and the terms permit it, with a generic `DevOpsLLM-Ingest` User-Agent, ≤ 1 req/s per host, and conditional requests. Sites whose terms forbid robots (e.g. AWS Site Terms) are not crawled.
3. **Local-only sources** index content already on the user's machine (installed man pages under `/usr/share/man`, `info` files). They are never packaged or redistributed. This gives full Linux command coverage without redistribution questions.
4. **Optional prebuilt knowledge packs** (a later phase, after legal review) are built only from sources with `redistributable = true`. They are **segregated by licence family** (permissive, MPL/LGPL, CC-BY-SA) so share-alike never spreads, and each carries `LICENSE`, `NOTICE` (attribution, "converted and chunked" modification notice, upstream commit) and `MANIFEST.json` with hashes. Packs are signed.
5. **Excluded sources:** Redis docs (CC-BY-NC-SA), MongoDB docs (CC-BY-NC-SA), CIS Benchmarks (NC-SA plus terms), Google SRE books (NC-ND), Terraform docs (BUSL-1.1; OpenTofu used instead), MySQL manual (proprietary), Caddy docs (all rights reserved), and Stack Overflow / Server Fault dumps (the access agreement prohibits LLM use).
6. Every chunk carries licence metadata (SPDX id, attribution, share_alike, redistributable, commercial_use, derivatives_allowed, review_status). Citations show the attribution string.

## Consequences

- First run requires network access and ingest time. A pack is the convenience path, once one exists.
- Coverage gaps from exclusions (Redis, MongoDB, MySQL, Terraform) are documented. A user may add those sources locally for personal use at their own discretion, but we do not ship recipes that violate terms.
