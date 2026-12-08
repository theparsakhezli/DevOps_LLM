# ADR-008: Advisory-only MVP; no command execution

- Status: Accepted (Phase 0)
- Date: 2026-11-30

## Context

The assistant recommends shell, SQL, kubectl and Terraform commands. Small local models hallucinate, and retrieved documents can carry injected instructions ([threat model](../security/threat-model.md) T1, T2, T5). An execution capability would turn every one of these quality defects into a potential production incident.

## Decision

- The MVP **never executes** commands proposed by the model, through any interface (CLI, API, Open WebUI tools).
- The only subprocesses the MVP may spawn are `doctor`'s hard-coded read-only version probes, plus the model runtime and ingestion tooling (git) it manages.
- We still *design* for future execution (proposal → risk classifier → policy → sandbox → approval → execution → audit; see [security-model §7](../security/security-model.md)). In practice: commands are emitted as structured objects with risk metadata from day one, so a future executor needs no changes to the answer schema.
- We will not expose an Open WebUI "tool" or MCP server that executes commands in the MVP.

## Consequences

- The interactive troubleshooting loop ("run this, paste the output") is manual: the user pastes the output back in. This is acceptable and safer.
- A future execution feature needs its own ADR, an updated threat model, and a security review before merge.
