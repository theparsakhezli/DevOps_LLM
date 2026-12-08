# Data Sources — Candidate DevOps Documentation Corpus

Status: Phase 0 research · retrieved 2026-11-30 · **This is not legal advice.** Rows marked ⚠ need human/legal review before any prebuilt pack is published.

Licensing analysis, attribution rules and the distribution model are in [licensing.md](./licensing.md).

## Method

- Licenses were checked against the repo `LICENSE`/`COPYING` file (raw.githubusercontent.com or GitHub license API) or the site's own legal/footer notice, on 2026-11-30. URLs are in [Sources](#sources).
- "Unverified" means we could not find an authoritative statement in this pass.
- Sizes are **rough estimates** (order of magnitude, text only, no images). They have not been measured. Measure them in Phase 1 with a shallow clone (`git clone --depth 1 --filter=blob:none --sparse`).
- Ingestion preference order: **(1) git repo of source markup → (2) official release tarball/dump → (3) official API → (4) HTTP crawl via sitemap** (last resort, under the crawler policy in licensing.md §b).

## Legend

- **MVP**: ingest in v0.1. A recipe ships, and the source can go into a redistributable pack if the license column allows it.
- **later**: technically fine, but large, ambiguous, or copyleft-heavy. Revisit after the MVP.
- **excluded**: the license or ToS forbids or materially restricts our use (NC/ND/BUSL/proprietary/anti-AI ToS), or there is no license at all. Users may still point the tool at these locally at their own risk. We ship no recipe by default and no pack.

## Candidate source matrix

| # | Source | License (SPDX / statement) | Canonical format & ingestion | Update cadence | Versioned? | Est. size (text) | Tier | Notes |
|---|---|---|---|---|---|---|---|---|
| 1 | Kubernetes docs (`kubernetes/website`, incl. security/concepts/tasks) | **CC-BY-4.0** (repo LICENSE) | Hugo Markdown in `content/en/`. git clone | Continuous; release branches per minor | Yes (`release-1.x` branches, versioned site) | ~60–100 MB repo, ~15–25 MB en Markdown | **MVP** | Skip `content/<lang>` translations initially. Hugo shortcodes need stripping. Security docs (Pod Security Standards, RBAC good practices) live here. |
| 2 | Docker docs (`docker/docs`) | **Apache-2.0** (repo LICENSE) | Hugo Markdown in `content/`. git clone | Continuous | Partial (latest only; CLI reference generated from upstream) | ~10–20 MB Markdown | **MVP** | Some reference pages are pulled from other repos via Hugo modules. Ingest only what is in-tree, or vendor modules explicitly. |
| 3 | Prometheus docs (`prometheus/docs` + `docs/` in `prometheus/prometheus`, `alertmanager`) | **Apache-2.0** (repo LICENSE) | Markdown. git clone | Per release (~6-weekly) | Yes (tags) | ~2–5 MB | **MVP** | The website repo pulls per-version docs from the component repos. Clone component repos at release tags. |
| 4 | GitHub docs (`github/docs`) | **CC-BY-4.0** content. MIT code (`LICENSE-CODE`) | Markdown + Liquid in `content/`. git clone | Continuous | GHES versions via frontmatter | ~50–100 MB content | **MVP** (subset: Actions, Packages, security, CLI) | Liquid/`{% data %}` reusables must be resolved. Ingest only the Actions/CI/CD subset for MVP. |
| 5 | OpenTofu docs (`opentofu/opentofu` `website/docs`) | **MPL-2.0** (repo LICENSE covers the tree) | MDX/Markdown. git clone | Per release | Yes (tags/branches `v1.x`) | ~5–10 MB | **MVP** | The OSS replacement for Terraform docs (see #30). MPL-2.0 is file-level weak copyleft, so redistributing chunks requires keeping the license and offering source (pointer to upstream). ⚠ MPL on prose is unusual, so confirm with legal. |
| 6 | Helm docs (`helm/helm-www`) | **MIT** (repo LICENSE, © 2017 Microsoft) | Docusaurus Markdown in `docs/`, `versioned_docs/version-3`. git clone | Continuous | Yes (v3 + v4) | ~3–6 MB | **MVP** | Community section is imported from `helm/community` (Apache-2.0, unverified this pass). Skip it or check it separately. |
| 7 | Traefik docs (`traefik/traefik` `docs/content`) | **MIT** (`LICENSE.md`) | MkDocs Markdown. git clone | Per release | Yes (tags `v3.x`) | ~3–5 MB | **MVP** | |
| 8 | PostgreSQL docs (`doc/src/sgml` in postgres source) | **PostgreSQL** license (permissive, BSD-like) | DocBook SGML/XML in source tree. git clone `git.postgresql.org` or GitHub mirror, or release tarball | Major yearly, minor quarterly | Yes (per major version) | ~20–30 MB SGML | **MVP** | Docs ship in the source tree under the same license. Build to HTML with the in-tree toolchain, or parse the XML directly. |
| 9 | nginx docs (`nginx/nginx.org` XML) | **BSD-2-Clause** (repo `LICENSE` → `text/LICENSE`, © Igor Sysoev / Nginx, Inc.) | Custom XML + XSLT. git clone | Per release | Partial (directive "appeared in version" metadata) | ~5–10 MB XML | **MVP** ⚠ | The root LICENSE resolves to the nginx software license. Whether it is meant to cover the site prose is not stated explicitly, so it needs review. Custom XML needs a small parser. |
| 10 | tldr-pages (`tldr-pages/tldr`) | **CC-BY-4.0** (pages). MIT (scripts) | Markdown, one file per command. git clone or release zip | Continuous | No (rolling) | ~5 MB (en `pages/` ~1–2 MB) | **MVP** | High value for "how do I…" CLI queries. Attribution: "tldr-pages team and contributors". |
| 11 | OpenSSH man pages (`openssh/openssh-portable` `*.1 *.5 *.8`) | **BSD-style** ("all components under a BSD licence, or more free", LICENCE file) | mdoc roff. git clone or tarball | ~2 releases/yr | Yes (tags) | <1 MB | **MVP** | Convert with `mandoc -T markdown` or `pandoc`. SPDX: mixed BSD (use `LicenseRef-OpenSSH`). |
| 12 | systemd man pages (`systemd/systemd` `man/*.xml`) | **LGPL-2.1-or-later** (project default per `LICENSES/README.md`) | DocBook XML. git clone | ~2 releases/yr | Yes (tags `v25x`) | ~5 MB XML | **MVP** (local), pack ⚠ | Weak copyleft. Redistribution is fine if license text + source pointer accompany it. Check per-file SPDX headers. |
| 13 | NIST SP 800-123 (server security), SP 800-190 (container security) | US Government work: **not subject to copyright in the US** (17 USC §105). Attribution requested | PDF from csrc.nist.gov. HTTP fetch of 2 files | Rare (800-123 from 2008, 800-190 from 2017) | Revision IDs | ~2 MB PDF | **MVP** | SPDX: use `LicenseRef-US-Gov-PD`. Foreign copyright may still apply, so keep attribution. PDF→text extraction needed. |
| 14 | OWASP Cheat Sheet Series (`OWASP/CheatSheetSeries`) | **CC-BY-SA-4.0** (`LICENSE.md`) | Markdown in `cheatsheets/`. git clone | Continuous | No (rolling) | ~5 MB | **MVP** (SA pack) | Share-alike. Ship it in a separate SA-licensed pack, never mixed into a permissive pack (see licensing.md). |
| 15 | Git documentation (`git/git` `Documentation/`) | **GPL-2.0-only** (COPYING) | AsciiDoc. git clone | ~quarterly releases | Yes (tags) | ~5 MB | **MVP (local recipe)**, pack later ⚠ | Strong copyleft on docs. Local use is fine. A redistributed pack must be GPL-2.0 with source access. git-scm.com/book (Pro Git) is CC BY-NC-SA 3.0 (unverified this pass), so exclude it. |
| 16 | GitLab docs (`gitlab-org/gitlab` `doc/`) | **CC-BY-SA-4.0** (repo LICENSE: "All content residing under the doc/ directory … CC BY-SA 4.0") | Markdown. sparse git clone (repo is huge) | Monthly | Yes (version tags, archives site) | ~30–50 MB `doc/` | later | Sparse-checkout `doc/` only. SA pack. Very large: CI/CD subset first. |
| 17 | Ansible docs (`ansible/ansible-documentation`) | **GPL-3.0** (COPYING). Site footer "© Ansible project contributors" | reStructuredText. git clone | Continuous | Yes (branches `stable-2.x`) | ~20 MB RST | later ⚠ | Module docs are generated from `ansible/ansible` + collections (GPL-3.0-or-later). Copyleft pack only. |
| 18 | Azure docs (`MicrosoftDocs/azure-docs`) | **CC-BY-4.0** (docs), MIT (code, `LICENSE-CODE`) | Markdown. sparse git clone | Continuous | No | multi-GB repo (images) | later | Permissive, but huge and cloud-specific. Sparse-checkout AKS/DevOps folders later. |
| 19 | AWS docs | Live site: **CC-BY-SA-4.0** docs / MIT-0 code (AWS Site Terms). Site Terms **also prohibit "data mining, robots, or similar data gathering"** | Most `awsdocs/*` GitHub repos **archived June 2023** (stale). Live site HTML only | Continuous (site) | No | very large | later ⚠ | Licensed CC BY-SA, but crawling conflicts with the anti-robots clause. Option: archived awsdocs repos (stale, CC-BY-SA-4.0). Do not crawl docs.aws.amazon.com without legal sign-off. |
| 20 | Google Cloud docs | **CC-BY-4.0** content, Apache-2.0 samples (page footer "Except as otherwise noted…", Google Developers Site Policies) | No public source repo. HTTP crawl via sitemap only | Continuous | No | very large | later | Per-page exceptions exist ("otherwise noted"), so the per-page license footer must be parsed. |
| 21 | Ubuntu Server docs (`canonical/ubuntu-server-documentation`) | **Unverified for current repo** (no LICENSE file detected. `conf.py` license field empty). Ubuntu Documentation Team legal page: CC-BY-SA-4.0 unless stated otherwise | Sphinx Markdown/RST. git clone | Continuous | Per Ubuntu release | ~5 MB | later ⚠ | Strong candidate once the license is confirmed with Canonical. File an issue upstream asking them to add a LICENSE. |
| 22 | Debian Administrator's Handbook | **Dual: CC-BY-SA-3.0 or GPL-2.0-or-later** (debian-handbook.info) | DocBook/Publican XML (salsa.debian.org git, unverified path). git clone or Debian package `debian-handbook` | Per Debian stable | Per Debian release | ~10 MB | later | Pick CC-BY-SA-3.0 for packs (SA). |
| 23 | Arch Wiki | **GFDL-1.3-or-later** ("unless otherwise noted", site footer) | MediaWiki. `arch-wiki-docs` package / MediaWiki API (`action=parse`), respecting robots.txt (disallows `/index.php?`, `Special:` etc.) | Continuous | Page revision IDs | ~3,000+ pages, ~50–100 MB HTML | later ⚠ | GFDL requires the license text to travel with copies, plus history/title rules. Ingest locally via API at a polite rate. Pack only with legal review. |
| 24 | GNU manuals (Bash, coreutils, Make, grep, sed, tar…) | **GFDL-1.3-or-later** (e.g. Bash manual), some with Invariant Sections / Cover Texts | Texinfo in each package's source tarball (ftp.gnu.org). Tarball | Per package release | Yes | ~1–3 MB each | later ⚠ | Invariant Sections must be reproduced verbatim and cannot be removed. They also conflict with chunking. Local only until reviewed. |
| 25 | Linux man-pages project (kernel.org `man-pages.git`) | **Mixed, per file**: BSD-2/3, GPL-1.0+/2.0/3.0+, LGPL-3.0+, MIT, `Linux-man-pages-copyleft*` (see `LICENSES/`) | roff. git clone or tarball | ~quarterly | Yes (tags) | ~10 MB | later | Per-file SPDX headers make per-chunk licensing tractable. Good candidate for v0.2 with automated SPDX extraction. |
| 26 | Grafana docs (`grafana/grafana` `docs/sources`) | **AGPL-3.0-only** is the repo default (`LICENSING.md`). No docs-specific exception listed | Hugo Markdown. sparse git clone | Monthly | Yes (version branches) | ~20 MB | later ⚠ | AGPL on prose is unusual. Redistributing a pack would arguably carry AGPL terms. Local use only until clarified. |
| 27 | Caddy docs (`caddyserver/website`) | **No license file found**. Site footer "© 2026 ZeroSSL. All rights reserved." | Markdown in `src/docs/markdown`. git clone | Continuous | No | ~2 MB | excluded (packs) / later (local) ⚠ | No license means all rights reserved. Caddy software is Apache-2.0, but the docs are not covered. Ask upstream to add a license. |
| 28 | Redis docs (`redis/docs`) | **CC-BY-NC-SA-4.0** (portions from legacy `redis-doc` CC-BY-SA-4.0) | Hugo Markdown. git clone | Continuous | Partial | ~20 MB | **excluded** | NonCommercial is incompatible with an OSS tool usable commercially. The legacy `redis/redis-doc` (CC-BY-SA-4.0, archived) or Valkey docs (license unverified) are possible substitutes later. |
| 29 | MySQL Reference Manual | **Proprietary** (Oracle legal notice: "You shall not publish or distribute this documentation in any form or on any media" except as Oracle does) | HTML / downloadable | Per release | Yes | large | **excluded** | Local personal use allowed by notice, but redistribution is not. MariaDB KB is a possible substitute (license unverified). |
| 30 | Terraform docs (HashiCorp `web-unified-docs`) | **BUSL-1.1** (LICENSE, Licensor IBM) | Markdown/MDX. git clone | Continuous | Yes | large | **excluded** | Source-available, not open. Use OpenTofu (#5) instead. |
| 31 | MongoDB docs | **CC-BY-NC-SA-3.0-US** (mongodb.com/docs/…/about) | rST (repo `mongodb/docs`, license file not found) | Continuous | Yes | large | **excluded** | NonCommercial. |
| 32 | Google SRE book / SRE Workbook (sre.google) | **CC-BY-NC-ND-4.0** | HTML | Static | No | ~5 MB | **excluded** | NoDerivatives + NonCommercial. Chunking + embedding is arguably an adaptation. Link out only. |
| 33 | CIS Benchmarks | **CC-BY-NC-SA-4.0** for PDF versions + CIS Terms of Use (registration-gated) | PDF behind form | Per platform | Yes | large | **excluded** | NC + ToU + registration. Link to CIS. Use NIST/OWASP/K8s Pod Security Standards instead. |
| 34 | Stack Overflow / Server Fault | Posts are **CC-BY-SA** (2.5/3.0/4.0 by post date). Since 2024 the **dump is behind login + agreement not to use for LLM training**. Watermarking reported from the 2025-06-30 dump | Data dump (XML 7z) / API | Quarterly dump | Post revision history | 100+ GB | **excluded** | SA + per-post author attribution + dump ToS conflict with an LLM use case. Re-evaluate with legal only. |
| 35 | Wikipedia | **CC-BY-SA-4.0** (+ GFDL for older text) | Official dumps (dumps.wikimedia.org) | Twice monthly | Revision IDs | ~20+ GB (en) | later (curated subset) | Out of scope for DevOps. If ever used, ship only a tiny curated subset in an SA pack. |

## Recommended MVP set (14 sources)

Ordered by value/effort. Every row is git-cloneable or a small fixed download. Permissive or CC BY unless noted.

| Pack | Sources | License family | Pack redistributable? |
|---|---|---|---|
| `core-permissive` | Kubernetes (CC-BY-4.0), Docker (Apache-2.0), Prometheus (Apache-2.0), GitHub Actions subset (CC-BY-4.0), Helm (MIT), Traefik (MIT), PostgreSQL (PostgreSQL), tldr-pages (CC-BY-4.0), OpenSSH man pages (BSD), NIST SP 800-123/800-190 (US-Gov PD) | Permissive / attribution-only | **Yes**, with NOTICE |
| `core-permissive` ⚠ | nginx.org docs (BSD-2-Clause, scope of LICENSE to be confirmed) | Permissive | Yes after review |
| `weak-copyleft` | OpenTofu (MPL-2.0), systemd man pages (LGPL-2.1-or-later) | File-level/weak copyleft | Yes, separate pack with license texts + upstream source links, after review ⚠ |
| `share-alike` | OWASP Cheat Sheets (CC-BY-SA-4.0) | Share-alike | Yes, separate pack under CC-BY-SA-4.0 |
| `local-only` | Git `Documentation/` (GPL-2.0-only) | Strong copyleft | Recipe only in MVP |

Next wave (v0.2): Linux man-pages (per-file SPDX), GitLab `doc/` CI/CD subset (CC-BY-SA-4.0), Ubuntu Server docs (once the license is confirmed), Debian Handbook (CC-BY-SA-3.0), Azure AKS subset (CC-BY-4.0), Ansible (GPL-3.0), Arch Wiki (GFDL, local-only).

## Ingestion notes

- **Pin everything.** Record `{repo_url, commit_sha | tarball_sha256, retrieved_at}` per source in a lockfile so packs are reproducible and attributable.
- **Format converters needed for MVP:** Markdown/MDX + Hugo shortcodes (k8s, docker), Liquid (github/docs), Docusaurus (helm), MkDocs (traefik), DocBook SGML/XML (postgres, systemd), custom XML (nginx), mdoc roff (OpenSSH), PDF (NIST).
- **Versioning:** k8s, PostgreSQL, Helm, OpenTofu, Prometheus and Traefik expose per-version docs. Store `product_version` per chunk so answers can be scoped ("for Kubernetes 1.34…").
- **Read license per file where possible.** Several repos have mixed licensing (man-pages, systemd, GitHub docs content vs code, Azure docs vs code samples). Code blocks inside CC-BY docs may carry a different license (e.g. MIT, MIT-0, Apache-2.0). Record both in chunk metadata (see licensing.md §f).

## Sources

All retrieved 2026-11-30.

- Kubernetes website LICENSE (CC BY 4.0): https://github.com/kubernetes/website/blob/main/LICENSE
- Docker docs LICENSE (Apache-2.0): https://github.com/docker/docs/blob/main/LICENSE
- Prometheus docs LICENSE (Apache-2.0): https://github.com/prometheus/docs/blob/main/LICENSE
- GitHub docs LICENSE / LICENSE-CODE: https://github.com/github/docs/blob/main/LICENSE , https://github.com/github/docs/blob/main/LICENSE-CODE
- OpenTofu LICENSE (MPL-2.0): https://github.com/opentofu/opentofu/blob/main/LICENSE ; docs dir: https://github.com/opentofu/opentofu/tree/main/website
- Helm website LICENSE (MIT) and README: https://github.com/helm/helm-www/blob/main/LICENSE , https://github.com/helm/helm-www/blob/main/README.md
- Traefik LICENSE.md (MIT): https://github.com/traefik/traefik/blob/master/LICENSE.md
- PostgreSQL License: https://www.postgresql.org/about/licence/
- nginx.org repo README / text/LICENSE: https://github.com/nginx/nginx.org , https://github.com/nginx/nginx.org/blob/main/text/LICENSE
- tldr-pages LICENSE.md: https://github.com/tldr-pages/tldr/blob/main/LICENSE.md
- OpenSSH LICENCE: https://github.com/openssh/openssh-portable/blob/master/LICENCE
- systemd licensing: https://github.com/systemd/systemd/blob/main/LICENSES/README.md
- NIST copyright statements: https://www.nist.gov/oism/copyrights , https://www.nist.gov/open/copyright-fair-use-and-licensing-statements-srd-data-software-and-technical-series-publications ; publications: https://csrc.nist.gov/publications
- OWASP Cheat Sheet Series LICENSE.md (CC BY-SA 4.0): https://github.com/OWASP/CheatSheetSeries/blob/master/LICENSE.md
- Git COPYING (GPL-2.0): https://github.com/git/git/blob/master/COPYING
- GitLab LICENSE (doc/ under CC BY-SA 4.0): https://gitlab.com/gitlab-org/gitlab/-/blob/master/LICENSE
- Ansible docs COPYING / README: https://github.com/ansible/ansible-documentation
- Azure docs LICENSE / LICENSE-CODE: https://github.com/MicrosoftDocs/azure-docs
- AWS Site Terms (docs CC-BY-SA-4.0, code MIT-0, anti-robots clause): https://aws.amazon.com/terms/
- AWS retiring docs on GitHub (2023): https://aws.amazon.com/blogs/aws/retiring-the-aws-documentation-on-github/ ; https://www.infoq.com/news/2023/06/aws-documentation-github/
- Google Cloud docs license footer example: https://docs.cloud.google.com/docs ; Google Developers Site Policies: https://developers.google.com/site-policies
- Ubuntu Server docs repo / conf.py: https://github.com/canonical/ubuntu-server-documentation ; Ubuntu docs legal: https://help.ubuntu.com/legal.html
- Debian Administrator's Handbook license: https://debian-handbook.info/browse/stable/
- Arch Wiki license footer / robots.txt: https://wiki.archlinux.org/title/Main_page , https://wiki.archlinux.org/robots.txt
- GNU Bash manual (GFDL 1.3+): https://www.gnu.org/software/bash/manual/bash.html ; GFDL text: https://www.gnu.org/licenses/fdl-1.3.html
- Linux man-pages LICENSES dir: https://git.kernel.org/pub/scm/docs/man-pages/man-pages.git/tree/LICENSES
- Grafana LICENSING.md: https://github.com/grafana/grafana/blob/main/LICENSING.md
- Caddy website repo: https://github.com/caddyserver/website ; site footer: https://caddyserver.com/docs/
- Redis docs LICENSE (CC BY-NC-SA 4.0): https://github.com/redis/docs/blob/main/LICENSE
- MySQL 8.4 Preface and Legal Notices: https://dev.mysql.com/doc/refman/8.4/en/preface.html
- HashiCorp web-unified-docs LICENSE (BUSL-1.1): https://github.com/hashicorp/web-unified-docs/blob/main/LICENSE
- MongoDB docs "About" (CC BY-NC-SA 3.0 US): https://www.mongodb.com/docs/v8.2/about/
- Google SRE book ToC (CC BY-NC-ND 4.0): https://sre.google/sre-book/table-of-contents/ , https://sre.google/workbook/table-of-contents/
- CIS non-member terms: https://www.cisecurity.org/terms-of-use-for-non-member-cis-products
- Stack Exchange dump restrictions: https://www.devclass.com/development/2024/07/30/stack-exchange-restricts-access-to-dump-of-user-contributed-data-critics-complain-this-contradicts-license/1625192 , https://stackoverflow.blog/2024/09/30/ongoing-community-data-protection/ , https://archive.org/details/stackexchange_20251231 , https://wiki.archiveteam.org/index.php/Stack_Overflow
- Wikipedia license (CC BY-SA 4.0): https://en.wikipedia.org/wiki/Wikipedia:Copyrights
