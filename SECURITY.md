# Security Policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub Security Advisories ("Report a vulnerability") on this repository. Do not open a public issue. We aim to acknowledge reports within 7 days.

In scope:

- Anything that makes DevOps LLM **execute** commands or code.
- Prompt or document injection that suppresses safety warnings.
- Fabricated citations.
- SSRF or path traversal in fetchers.
- Archive or zip-slip extraction issues.
- Unsafe model-file handling.
- Secret leakage into logs.
- Terminal escape-sequence injection.

## Design references

- [Threat model](docs/security/threat-model.md)
- [Security model and controls](docs/security/security-model.md)

## Current status (Phase 1)

Only the ingestion pipeline exists today. Controls already implemented:

- Fetches use https git only, pinned by commit, with no HTTP crawler.
- Includes cannot read files outside the source checkout.
- Symlinks inside fetched repositories are not followed.
- Per-file size limits apply.
- Model files are pinned by revision and SHA-256, and a mismatch is rejected.
- No telemetry: `HF_HUB_DISABLE_TELEMETRY` is set.
- `DEVOPSLLM_OFFLINE=1` forbids network fetches.

The answer-side controls (risk classifier, citation validation, output sanitiser) arrive in Phase 3.
