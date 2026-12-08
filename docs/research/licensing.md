# Licensing, Crawling & Distribution Policy

Status: Phase 0 research · retrieved 2026-11-30 · **Not legal advice.** Items marked ⚠ need human/legal review. The per-source facts and URLs are in [data-sources.md](./data-sources.md).

## TL;DR

1. **Default distribution: ship recipes, not content.** The repo contains ingestion recipes (URL + pinned commit + parser + license metadata). Content is fetched and indexed on the user's machine.
2. **Optional prebuilt "knowledge packs"** only for sources whose licenses clearly allow redistribution of modified copies. Packs are split by license family (permissive / weak-copyleft / share-alike) so share-alike terms never spread to permissive content. Each pack carries a `NOTICE`, the full license texts, and a manifest of upstream commits.
3. **Exclude** NC, ND, BUSL, proprietary and unlicensed docs from recipes-by-default and from all packs.
4. **Project code license: Apache-2.0** (recommended over MIT).
5. **Every chunk carries license metadata.** Answers cite the source URL and the attribution string.

---

## (a) MVP source licenses: local storage vs. redistribution

### Working assumptions ⚠

- **Local storage** (clone/fetch → chunk → embed → store on the user's own disk for personal or internal use) is reproduction by the *user*. Every license below permits it. The NC/ND licenses permit it too for non-commercial use, which is one more reason to keep those out of default recipes: we cannot know the user's use is non-commercial.
- **A prebuilt index (chunks + embeddings + BM25 postings) is a copy, and probably an adaptation.** Chunks are verbatim excerpts. Cleaning markup, splitting text and adding headings is arguably "Adapted Material" under CC 4.0 §1(a). Embeddings are derived from the text but are not human-readable and cannot be fully inverted. Treat them conservatively, as derivative data that travels with the chunk's license. **We assume a pack = redistribution of an adapted work.** All obligations (attribution, license notice, indicate changes, share-alike) therefore apply to packs.
- **Generated answers** quote short excerpts with a citation. This is low risk, but the UI should still show the attribution string and link for each cited chunk.

### Per-license obligations

| License (SPDX) | MVP sources | Local storage | Redistribute as pack | Attribution / notice requirements | Share-alike / copyleft effect |
|---|---|---|---|---|---|
| `CC-BY-4.0` | Kubernetes, GitHub docs, tldr-pages | ✅ | ✅ | Credit creator ("The Kubernetes Authors", "GitHub, Inc.", "tldr-pages team and contributors"), copyright notice, license URI, link to source, **indicate modifications** ("chunked and converted to plain text by DevOps LLM"). Reasonable manner, e.g. a NOTICE + per-chunk attribution is acceptable (CC BY 4.0 §3(a)(2)) | None. Can coexist with any pack license, but the CC notice must be kept. Note that **code blocks** in github/docs are MIT (`LICENSE-CODE`) |
| `Apache-2.0` | Docker docs, Prometheus | ✅ | ✅ | Include the license text. Keep copyright/attribution notices. Propagate any upstream `NOTICE` file. Mark modified files (§4(b)) | None |
| `MIT` | Helm (helm-www), Traefik | ✅ | ✅ | Include the copyright + permission notice | None |
| `PostgreSQL` | PostgreSQL docs | ✅ | ✅ | Keep the copyright notice + the license paragraph | None |
| `BSD-2-Clause` / OpenSSH BSD-style | nginx.org ⚠, OpenSSH man pages | ✅ | ✅ (nginx after confirming LICENSE scope) | Keep the copyright notice + conditions. For a "binary form" (the index), reproduce the notice in the accompanying docs (NOTICE) | None |
| US Gov work (`LicenseRef-US-Gov-PD`) | NIST SP 800-123, 800-190 | ✅ | ✅ | None legally in the US. NIST *requests* attribution, so give it. Foreign copyright may apply | None |
| `MPL-2.0` | OpenTofu docs | ✅ | ✅ ⚠ | Include the MPL text. Keep notices. Distributed "Covered Software" must be available in source form, so the pack manifest links to the upstream commit | File-level weak copyleft. Modified MPL files stay MPL. **Does not** spread to other files. Keep MPL chunks in a separately licensed pack shard |
| `LGPL-2.1-or-later` | systemd man pages | ✅ | ✅ ⚠ | Include the LGPL text + copyright notices. Provide the corresponding source (link to the exact upstream commit/tarball, or mirror it) | Copyleft on the docs themselves. The pack shard containing them is LGPL. Our code is unaffected (data, not linked code) |
| `CC-BY-SA-4.0` | OWASP Cheat Sheets | ✅ | ✅ in an **SA pack only** | As for CC BY, plus: the adapted material **must be licensed CC BY-SA 4.0 (or a BY-SA-compatible license)** | **Share-alike.** If an OWASP chunk sits in the same pack file as permissive chunks, the *adaptation* (the pack) arguably becomes BY-SA as a whole. The ⚠ "collection vs adaptation" question is unsettled for vector indexes. Mitigation: separate pack, separate license |
| `GPL-2.0-only` | git `Documentation/` | ✅ | ⚠ not in MVP | GPL text + source offer | Strong copyleft. Local-only recipe in MVP |

### Licenses in later/excluded sources (for completeness)

| License | Sources | Ruling |
|---|---|---|
| `CC-BY-SA-3.0` / `GPL-2.0-or-later` (dual) | Debian Handbook | Later. Choose CC-BY-SA-3.0 for an SA pack. CC BY-SA 3.0 adaptations may be relicensed to 4.0 (CC compatibility, one-way) ⚠ |
| `GFDL-1.3-or-later` | Arch Wiki, GNU manuals | Later, local-only. GFDL requires the full license text with every copy and preservation of **Invariant Sections**, Cover Texts and "History". Removing or chunking invariant sections in a redistributed copy is not permitted. GFDL is also **incompatible with CC BY-SA** except under the narrow Wikipedia-era migration clause (§11), which has expired for new works. Never mix GFDL and CC-BY-SA in one pack |
| Mixed per-file (man-pages project) | Linux man-pages | Later. Extract SPDX per file and route each chunk to the matching pack |
| `AGPL-3.0-only` (repo default) | Grafana docs | ⚠ Local only until Grafana Labs confirms the docs' license |
| No license / "All rights reserved" | Caddy website | Excluded from packs and default recipes. Ask upstream for a license |
| Unverified (no LICENSE file) | Ubuntu Server docs repo | Hold until confirmed (Ubuntu Doc Team legal page says CC-BY-SA-4.0 by default) |
| `CC-BY-SA-4.0` + Site Terms anti-robots clause | AWS docs | The content license allows redistribution, but the *acquisition* channel (crawling) is prohibited by Site Terms. Archived `awsdocs` repos are a stale alternative ⚠ |
| `CC-BY-NC-SA-*` | Redis docs, MongoDB docs, CIS Benchmarks | Excluded. NC conflicts with an OSS tool that may be used commercially |
| `CC-BY-NC-ND-4.0` | Google SRE books | Excluded. ND forbids sharing adaptations (a chunked index) |
| `BUSL-1.1` | HashiCorp Terraform docs | Excluded. Use OpenTofu (MPL-2.0) |
| Proprietary | MySQL manual | Excluded. The notice forbids publishing/distributing except as Oracle does |
| `CC-BY-SA` + dump ToS | Stack Overflow / Server Fault | Excluded. The content license allows reuse, but the 2024+ dump agreement bars LLM-training use, attribution must name each post's author, and dumps are reported to carry watermarking since 2025-06-30 |

### Share-alike contamination: rules

1. **One license family per pack file.** Packs: `*-permissive` (CC-BY, Apache, MIT, BSD, PostgreSQL, PD), `*-mpl`, `*-lgpl`, `*-cc-by-sa-4.0`, and later `*-gfdl` and `*-gpl`.
2. **The local index may mix everything.** Local use is not distribution. Keep per-chunk license metadata anyway so the user can export or filter.
3. **Our code stays Apache-2.0.** Data/content files are not "linked" with the code. The index format spec and code are ours, the content is theirs.
4. **Generated answers:** short quoted snippets + citation. Do not present long verbatim SA/GFDL passages as the tool's own output without attribution.
5. **Embeddings:** carry the same license as their chunk and ship in the same shard. Never strip license metadata from vectors.

---

## (b) robots.txt / ToS and crawler policy

Observations (2026-11-30): robots.txt files for kubernetes.io, docs.docker.com, postgresql.org, wiki.archlinux.org, docs.aws.amazon.com, learn.microsoft.com, grafana.com, dev.mysql.com, mongodb.com and en.wikipedia.org contain generic `User-agent: *` sections. Arch Wiki disallows `/index.php?` and `Special:`/`File:`/`Template:` namespaces. AWS disallows many legacy paths. Separately, **AWS Site Terms forbid "data mining, robots, or similar data gathering and extraction tools"** regardless of robots.txt. ToS can be stricter than robots.txt.

### Policy (normative for the ingestion engine)

| # | Rule |
|---|---|
| 1 | **Prefer, in order:** git clone of the source repo at a pinned commit → official release tarball/package (with checksum) → official dump → official API → HTTP crawl. HTTP crawl requires a written justification in the recipe |
| 2 | **No crawling of sites whose ToS prohibit automated access** (e.g. docs.aws.amazon.com), even if robots.txt allows it, without legal sign-off |
| 3 | **Obey robots.txt** (RFC 9309), including `Disallow`, `Allow` precedence and `Crawl-delay` when present. Re-fetch robots.txt at least every 24 h. On 5xx for robots.txt, treat it as full disallow. On 4xx, treat it as allow (RFC 9309 §2.3.1.3/§2.3.1.4) |
| 4 | **Generic, honest User-Agent:** `DevOpsLLM-Ingest/<version> (+<project repo URL>)`. No personal email or name. Do not impersonate browsers. Match robots.txt rules against the token `DevOpsLLM-Ingest` |
| 5 | **Rate limit:** default ≤ 1 request/second per host, 1 concurrent connection per host, exponential backoff on 429/503 honoring `Retry-After`. Cap total pages per run per recipe |
| 6 | **Cache + conditional requests:** store `ETag`/`Last-Modified`. Send `If-None-Match`/`If-Modified-Since`. Never re-download unchanged content. Prefer sitemaps' `<lastmod>` to pick changed URLs |
| 7 | **Scope:** stay within the recipe's URL prefix allowlist. No following of off-site links. No login-gated content (rules out CIS, the SE dump) |
| 8 | **Record provenance:** fetch URL, timestamp, HTTP status, ETag, robots.txt hash, license detected on the page (footer parse) |
| 9 | **User-run only.** The project does not operate a central crawler. Each user's machine fetches for itself, within these limits |

---

## (c) Recommended distribution model

| Layer | What ships | Where | License handling |
|---|---|---|---|
| **1. Code** | Engine, parsers, CLI | Main repo | Apache-2.0 |
| **2. Recipes (default)** | YAML/TOML per source: upstream URL, pinned commit/tarball hash, include/exclude globs, parser, `license_spdx`, `attribution`, `redistributable`, `share_alike` | Main repo, `recipes/` | Recipes contain **no third-party content**, only facts + URLs, so the repo stays cleanly Apache-2.0 |
| **3. Knowledge packs (optional)** | Pre-chunked text + embeddings + BM25 index for **redistributable** sources, built by CI from pinned commits | GitHub Releases / OCI artifacts / HF dataset, one artifact per (source group × license family × embedding model) | Each pack has `LICENSE` (full texts of every license inside), `NOTICE` (per-source attribution + "modified: converted/chunked" statement + upstream commit), and `MANIFEST.json` (sources, commits, SPDX, sha256). SA packs are licensed CC-BY-SA-4.0 as a whole |
| **4. Excluded sources** | Nothing. Optionally a "bring-your-own" recipe that the user must opt into with an explicit license-acknowledgment flag (`--accept-license <SPDX>`) | Not in default registry | Never packaged |

MVP pack plan: `devops-core-permissive` (k8s, docker, prometheus, github-actions subset, helm, traefik, postgres, tldr, openssh, NIST), `devops-core-mpl-lgpl` (OpenTofu, systemd, ⚠ after review), `devops-security-cc-by-sa` (OWASP). nginx joins the permissive pack after the LICENSE scope is confirmed.

Pack hygiene:
- Ship a takedown/contact process (`SECURITY.md`-style `CONTENT-REMOVAL.md`). Honor upstream requests quickly.
- Packs are versioned and rebuilt from pinned commits. Older pack versions remain under the licenses at their build time.
- Do not use upstream trademarks/logos in pack names beyond nominative use ("Kubernetes docs pack").

---

## (d) Project code license: MIT vs Apache-2.0

| Criterion | MIT | Apache-2.0 |
|---|---|---|
| Permissiveness | Very permissive, short | Permissive, longer |
| **Express patent grant + patent-retaliation clause** | No | **Yes** (§3). Relevant for retrieval/ranking/ML techniques and for corporate adopters |
| **NOTICE mechanism** | None | **§4(d) NOTICE file propagation**. Fits naturally with our attribution-heavy content model and pack NOTICE files |
| Contribution terms | Implicit | **§5: contributions are under Apache-2.0 by default** (inbound = outbound) without a CLA. Pair with DCO sign-off |
| Trademark | Silent | §6 explicitly does not grant trademark rights (protects the project name) |
| State changes | Not required | Modified files must carry change notices (minor burden) |
| GPL compatibility | GPLv2 + GPLv3 | GPLv3 only (not GPLv2-only). Irrelevant here: GPL docs are data, not linked code, and we don't plan to link GPLv2-only code ⚠ |
| Ecosystem norms | llama.cpp, Ollama (MIT, unverified this pass) | Kubernetes, Prometheus, Docker docs, Helm core, vLLM, HF Transformers, Qwen weights (Apache-2.0). Common in CNCF/infra and ML tooling. CNCF requires Apache-2.0 for its projects (unverified this pass) |

**Recommendation: Apache-2.0.** The patent grant and clear contribution terms matter for an ML/infra tool that companies will self-host. NOTICE handling lines up with our pack attribution model. It also matches the CNCF/infra ecosystem we draw docs from. Use DCO (`Signed-off-by`) rather than a CLA. MIT is an acceptable fallback if minimal friction for tiny downstream embedders is preferred, but it buys little here.

---

## (e) Model licenses to watch (flag only, covered by the model-selection agent)

| Model family | License | Flag |
|---|---|---|
| Qwen (e.g. Qwen3-8B) | Apache-2.0 (verified on HF LICENSE for Qwen3-8B). Some Qwen releases historically used a custom "Qwen License" (unverified this pass) | Check per checkpoint |
| Llama 3.x / 4 | Llama Community License + Acceptable Use Policy. 700M MAU threshold, "Built with Llama" attribution, naming rules for derivatives (unverified this pass) | Not OSI-open. Avoid as the default bundled model |
| Gemma | Gemma Terms of Use + Prohibited Use Policy. Use restrictions flow down to derivatives (unverified this pass) | Not OSI-open |
| Mistral / Phi / others | Varies by release (some Apache-2.0/MIT, some research-only) | Verify each checkpoint's model card |

Rule: the project never redistributes model weights in-repo. The default model should be Apache-2.0/MIT-licensed, with license recorded in the model registry like content.

---

## (f) Per-chunk license metadata schema

```jsonc
{
  "chunk_id": "k8s:content/en/docs/concepts/security/pod-security-standards.md#3",
  "source_id": "kubernetes-website",            // recipe id
  "source_url": "https://kubernetes.io/docs/concepts/security/pod-security-standards/", // canonical public URL for citation
  "upstream_ref": {                             // provenance for reproducibility & GPL/MPL "source" obligations
    "type": "git",                              // git | tarball | http | api | dump
    "repo": "https://github.com/kubernetes/website",
    "commit": "<sha>",
    "path": "content/en/docs/concepts/security/pod-security-standards.md",
    "retrieved_at": "2026-11-30T00:00:00Z",
    "sha256": "<content hash>"
  },
  "product": "kubernetes",
  "product_version": "1.34",                    // null if unversioned
  "license": {
    "spdx": "CC-BY-4.0",                        // SPDX id or LicenseRef-* (e.g. LicenseRef-US-Gov-PD, LicenseRef-OpenSSH)
    "spdx_expression": "CC-BY-4.0 AND MIT",     // when code blocks differ from prose (github/docs, azure-docs)
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": "\"Pod Security Standards\" by The Kubernetes Authors, CC BY 4.0, https://kubernetes.io/... — converted and chunked by DevOps LLM",
    "copyright": "The Kubernetes Authors",
    "share_alike": false,                       // true for CC-BY-SA-*, GFDL, GPL/LGPL/MPL (copyleft family)
    "copyleft_scope": "none",                   // none | file (MPL) | weak (LGPL) | strong (GPL/AGPL) | sa (CC-BY-SA) | gfdl
    "redistributable": true,                    // may appear in a published pack
    "commercial_use": true,                     // false for NC (should never be ingested by default)
    "derivatives_allowed": true,                // false for ND
    "invariant_sections": false,                // GFDL invariant/cover texts present
    "notice_required": true,                    // must appear in pack NOTICE
    "review_status": "verified"                 // verified | needs-legal-review | unverified
  },
  "modified": true,                             // markup stripped / chunked, needed for CC "indicate changes"
  "pack": "devops-core-permissive@2026.11"      // null for locally built chunks
}
```

Enforcement:
- Pack builder **refuses** chunks with `redistributable=false`, `commercial_use=false`, `derivatives_allowed=false`, `invariant_sections=true`, or `review_status != verified`.
- Pack builder **refuses** to mix `copyleft_scope` values in one pack.
- `NOTICE` is generated by grouping `attribution` + `copyright` + `license_url` + `upstream_ref.commit` per `source_id`.
- Answer renderer shows `attribution` + `source_url` for each cited chunk.

---

## Open questions for legal review ⚠

1. Is a chunked + embedded vector index an "adaptation" (CC §1(a)) or a "collection"? This decides SA spread and ND applicability.
2. Does the nginx.org repo root LICENSE (BSD-2-Clause) cover the site prose?
3. Are MPL-2.0 (OpenTofu) and LGPL-2.1+ (systemd) obligations satisfied by a manifest link to the upstream commit, or must we mirror the source?
4. Grafana docs under AGPL-3.0-only: is a pack a "conveyance" requiring AGPL source terms? Ask Grafana Labs.
5. Ubuntu Server docs and Caddy docs have no LICENSE in repo. Ask upstreams.
6. AWS: is redistributing CC-BY-SA content from the *archived* `awsdocs` repos acceptable when Site Terms prohibit robots on the live site? (Content license vs. access terms.)

## Sources

All retrieved 2026-11-30. Per-source license evidence is listed in [data-sources.md § Sources](./data-sources.md#sources).

- CC BY 4.0 legal code: https://creativecommons.org/licenses/by/4.0/legalcode
- CC BY-SA 4.0 legal code: https://creativecommons.org/licenses/by-sa/4.0/legalcode
- CC BY-SA compatibility list: https://creativecommons.org/share-your-work/licensing-considerations/compatible-licenses/
- CC BY-NC-SA 4.0: https://creativecommons.org/licenses/by-nc-sa/4.0/ ; CC BY-NC-ND 4.0: https://creativecommons.org/licenses/by-nc-nd/4.0/
- GNU FDL 1.3 (Invariant Sections, §11 relicensing): https://www.gnu.org/licenses/fdl-1.3.html
- Apache License 2.0: https://www.apache.org/licenses/LICENSE-2.0
- MIT License: https://opensource.org/license/mit
- MPL 2.0: https://www.mozilla.org/en-US/MPL/2.0/ ; MPL FAQ: https://www.mozilla.org/en-US/MPL/2.0/FAQ/
- Apache-2.0 / GPL compatibility: https://www.apache.org/licenses/GPL-compatibility.html
- RFC 9309 Robots Exclusion Protocol: https://www.rfc-editor.org/rfc/rfc9309
- AWS Site Terms (docs CC-BY-SA-4.0, anti-robots clause): https://aws.amazon.com/terms/
- robots.txt checked: https://kubernetes.io/robots.txt , https://docs.docker.com/robots.txt , https://www.postgresql.org/robots.txt , https://wiki.archlinux.org/robots.txt , https://docs.aws.amazon.com/robots.txt , https://learn.microsoft.com/robots.txt , https://grafana.com/robots.txt , https://dev.mysql.com/robots.txt , https://www.mongodb.com/robots.txt , https://en.wikipedia.org/robots.txt
- NIST copyright: https://www.nist.gov/oism/copyrights
- Stack Exchange dump restrictions: https://stackoverflow.blog/2024/09/30/ongoing-community-data-protection/ , https://archive.org/details/stackexchange_20251231
- Developer Certificate of Origin: https://developercertificate.org/
- Qwen3-8B LICENSE (Apache-2.0): https://huggingface.co/Qwen/Qwen3-8B/blob/main/LICENSE
- Llama license (unverified this pass): https://www.llama.com/llama3_1/license/
- Gemma terms (unverified this pass): https://ai.google.dev/gemma/terms
