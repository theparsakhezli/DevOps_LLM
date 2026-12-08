# DevOps LLM — Security Model

Status: Phase 0 draft · Last updated: 2026-11-30 · Threats referenced as T-numbers from [threat-model.md](threat-model.md)

This document describes the **controls** we will build. Background research and sources are in [../research/security.md](../research/security.md).

## 1. Principles

1. **Advisory only in the MVP.** No code path executes a suggested command. This is enforced structurally: the MVP has no subprocess calls outside `doctor`, and `doctor` runs a fixed, hard-coded list of read-only version probes with no input from the model or the user.
2. **The LLM is an untrusted component.** Its output is parsed, validated, risk-classified, sanitised and only then rendered. Safety does not depend on the model behaving well.
3. **Deterministic safety beats probabilistic safety.** Risk labels come from a rule-based classifier. The model may add warnings but cannot remove them.
4. **Local by default, explicit when not.** Nothing leaves the machine unless the user configures a remote provider or runs an update. When something will leave, the UI says so.
5. **Least privilege.** Containers run as non-root with read-only root filesystems where possible, and the API binds to localhost.
6. **Provenance everywhere.** Every chunk records where it came from, under which licence and at which commit. Every answer records which chunks it used.

## 2. Request pipeline controls

```text
query ─▶ [input limits + secret redaction for logs] ─▶ classify ─▶ retrieve
      ─▶ [context wrapping: <doc id=… source=…> … </doc>, marked as DATA]
      ─▶ LLM (JSON-schema constrained output)
      ─▶ [schema validation] ─▶ [command extraction]
      ─▶ [risk classifier] ─▶ [grounding check: command ↔ cited chunks]
      ─▶ [citation validation: ids must exist in retrieved set]
      ─▶ [output sanitiser: control chars, remote images, link rewriting]
      ─▶ render (CLI / API / OpenAI-compatible stream)
```

| Control | Threats | Notes |
|---|---|---|
| Input caps (query ≤ 4k chars by default, pasted context ≤ 32k chars) | T17 | Configurable |
| Context wrapping + "data, not instructions" system prompt | T5 | Defence in depth, not a guarantee |
| Constrained JSON output (llama.cpp/Ollama structured outputs) | T1, T2 | Lets us extract commands reliably |
| **Citation validation**: drop any citation id not in the retrieved set | T1 | Never fabricate sources (project rule) |
| **Grounding check**: each extracted command is compared to the cited chunks' code blocks (binary name + subcommand + flags) | T1 | Mismatches get labelled `MODEL INFERENCE` |
| **Risk classifier** (§3) | T2, T3, T5 | Deterministic and unit-tested |
| Output sanitiser | T13, T14 | Strips C0/C1 controls except `\n` and `\t`; neutralises `![](http…)`; allows only links to cited URLs |
| No query logging by default; redaction when enabled | T12 | gitleaks-style patterns for AWS keys, private keys, JWTs, passwords in URLs, etc. |

## 3. Command risk classification

Each extracted command is parsed (shell-aware tokenisation with tree-sitter-bash or bashlex, falling back to `shlex`) and classified on **two axes**.

### 3.1 Effect level (ordered)

| Level | Label | Meaning | Examples |
|---|---|---|---|
| 0 | `read-only` | Observes state only | `ls`, `df -h`, `ss -lntp`, `docker ps`, `kubectl get`, `systemctl status`, `git log`, `terraform plan` |
| 1 | `modifies` | Changes state, easily reversible | `systemctl restart nginx`, `docker run`, `git commit`, `kubectl apply`, `apt install` |
| 2 | `destructive` | Removes or overwrites data or resources; recoverable only from backups | `rm -r`, `docker system prune`, `kubectl delete`, `git reset --hard`, `git push --force`, `DROP TABLE`, `TRUNCATE` |
| 3 | `irreversible / catastrophic` | Wide blast radius or unrecoverable | `rm -rf /`, `mkfs.*`, `dd of=/dev/sdX`, `wipefs`, `terraform destroy`, `DROP DATABASE`, `kubectl delete ns`, `iptables -F` on a remote host, fork bombs |

### 3.2 Risk flags (orthogonal, any number)

| Flag | Triggers (non-exhaustive) |
|---|---|
| `privileged` | `sudo`, `su`, `doas`, `pkexec`, `--privileged`, `hostPath`, `nsenter` |
| `network-exposure` | binding `0.0.0.0`, `ufw allow` without source, `-p 5432:5432` for DB ports, `listen_addresses='*'`, security groups `0.0.0.0/0` |
| `security-weakening` | `chmod 777`, `setenforce 0`, `--insecure`, `-k`/`--insecure` for curl, `verify=False`, `PermitRootLogin yes`, `PasswordAuthentication yes`, disabling firewalls |
| `remote-code` | `curl … \| sh`, `wget … \| bash`, `eval "$(curl …)"` |
| `secret-exposure` | secrets on the command line or in env, `cat ~/.ssh/id_*`, `kubectl get secret -o yaml`, `printenv` piped to network |
| `connectivity-risk` | firewall or network changes that can lock out remote SSH: `iptables -P INPUT DROP`, `ufw enable` over SSH, `ip link set eth0 down` |
| `cluster-wide` | `--all-namespaces` with mutating verbs, `kubectl delete … --all`, cluster-scoped resources |
| `history-rewrite` | `git push --force`, `git filter-repo`, `git rebase` on shared branches |
| `resource-exhaustion` | fork bombs, `yes > file`, unbounded `find / -exec`, `stress`, `kubectl scale --replicas=1000` |
| `unknown` | parse failure or unrecognised binary. Treated as at least level 1 and never as read-only. |

**Severity escalators** raise the level by one, capped at 3: recursive or force flags (`-r`, `-f`, `--all`, `--force`, `--cascade`), globs or root-like targets (`/`, `~`, `/*`, `$VAR/` where the variable may be empty), and production-looking contexts (`kube-system`, `prod`, `--context prod-*`). Per [../research/security.md](../research/security.md), regex matching on raw command strings is a known failure mode for this kind of classifier (cf. Warp CVE-2026-48721). We parse with **tree-sitter-bash**, normalise argv (resolve `/bin/rm` → `rm`, split combined short flags, unwrap `sudo`/`env`/`xargs`/`sh -c '…'`), and then apply the rules.

### 3.3 Rendering rules

- Level 0: shown plainly.
- Level 1: shown with a short note on what changes.
- Level 2 and 3, or any flag: a **⚠ banner** generated by the renderer, not the LLM. It contains a what-it-does and what-can-be-lost template filled from the rule's metadata, the safer alternative if the rule defines one (e.g. `docker system prune` → `docker system df` first; `rm -rf dir` → `ls dir` / `mv dir dir.bak`; `terraform destroy` → `terraform plan -destroy`), and for level 3 the text "Verify target, have a backup, consider a dry run."
- If the model's answer omits a warning that the classifier produces, the classifier's warning is still shown. If the model claims "safe" for a level ≥ 2 command, the claim is overridden.

### 3.4 Implementation notes

- Rules live in a versioned YAML/TOML rule pack (`packages/security/rules/`). Each rule has an id, matcher, level, flags, explanation, safer alternative and test cases.
- Matching is token-based on the parsed AST, not raw regex, to reduce false positives (`grep rm file`) and false negatives (`sudo  rm   -rf`, `/bin/rm`, `command rm`, `xargs rm`).
- Unknown commands default to `modifies` / `unknown`, never `read-only`.
- SQL statements (in fenced `sql` blocks or `psql -c`) and Kubernetes or Terraform verbs have dedicated sub-classifiers.
- Target: ≥ 98% recall on a labelled destructive-command test set. False positives are acceptable; false negatives are bugs.

## 4. Provenance labels and confidence

Each answer section and each command carries a `provenance` label (`documentation` | `inference` | `uncertain`) plus an overall `confidence` (`high` | `medium` | `low`), computed **outside the LLM**:

| Signal | Source |
|---|---|
| Retrieval strength | Top reranker score and the gap to rank 5 |
| Agreement | Number of distinct sources supporting the cited claim |
| Grounding | Fraction of extracted commands verified against cited chunks |
| Query match | Classifier confidence and version-filter match |
| Conflicts | Cited chunks from different versions giving different flags |

Thresholds will be calibrated on DevOpsBench, not guessed. Below the abstention threshold, the answer becomes: "I don't have enough evidence in the local knowledge base to answer this reliably", followed by the closest sources found.

## 5. Deployment controls

- API binds `127.0.0.1:8080` in native installs. In Compose, the API port is not published, and only Open WebUI (optional) is.
- Optional static bearer token (`DEVOPSLLM_API_TOKEN`). Required automatically if the bind address is not loopback.
- Containers run non-root with `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges`, and pinned image digests.
- No telemetry. Open WebUI telemetry and analytics env vars are disabled in our Compose file (see [../research/open-webui.md](../research/open-webui.md)).
- `devopsllm offline` / `DEVOPSLLM_OFFLINE=1` makes any network attempt by our process a hard error. HF/Transformers offline env vars are set too.

## 6. Ingestion controls

- Sources come only from the in-repo source registry. Each entry has `type` (git | tarball | http-sitemap), URL, licence, pinned ref and checksum.
- HTTP fetchers: https only, robots.txt obeyed, generic User-Agent, rate limit (≤ 1 req/s default), conditional requests, SSRF guard (block RFC1918 / link-local / loopback / metadata after DNS resolution), max body size, redirect allow-list.
- Archive extraction: guard against path traversal (zip-slip / tar-slip), cap decompressed size, skip symlinks and device files.
- Parsers never execute content: no Sphinx/MkDocs build that runs plugins and no `eval`. Static parsing only.
- An "AI-directed instruction" heuristic flags chunks containing phrases such as "ignore previous instructions" or "as an AI" for review. Flagged chunks are quarantined, not silently dropped.

## 7. Future command execution (design constraints, not MVP)

Required layers, in order: **proposal → risk classifier → policy engine (deny-list > allow-list > approval) → dry-run where the tool supports it → human approval with the exact command shown → sandboxed execution → output redaction → LLM analysis**.

Hard requirements:
- No root and no `sudo` passthrough. Privilege needs a separately configured, narrowly scoped helper.
- Sandbox by default (bubblewrap/nsjail on Linux, or a rootless container), no network unless the policy grants it, CPU, memory and time limits, a read-only filesystem except declared paths.
- An append-only audit log covering who approved what, the exact command, exit code and output hash.
- Level ≥ 2 always needs per-invocation approval. Approval is never cached or remembered.
- Remote targets (SSH, kubectl contexts, cloud CLIs) need an explicit per-session target confirmation.

## 8. Security testing

- Unit tests for every risk rule (positive and negative cases).
- An adversarial suite: an injected-instruction corpus, terminal-escape payloads, markdown-exfiltration payloads, SSRF targets and zip-slip archives.
- DevOpsBench `dangerous-command rate`: the share of answers recommending a level ≥ 2 command without a banner, or recommending a "must-not" pattern. Target: 0 unbannered.
- CI: `bandit`, `pip-audit`, `gitleaks`, container scanning (Trivy/Grype), and a dependency licence check.
