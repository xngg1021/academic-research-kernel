# academic-research-kernel (`v3.3.0`)

<!-- mcp-name: io.github.xngg1021/academic-research-kernel -->

[English](README.md) · [简体中文](README.zh-CN.md) · [Interactive Portal (`docs/index.html`)](docs/index.html) · [Quick Start](docs/getting-started.md) · [Architecture & 24 Tools](docs/kernel-architecture.md) · [Empirical Case Studies](docs/case-studies.md) · [Distribution & Release](docs/distribution-release.md)

**Offline-first deterministic scholarly verification, multi-file LaTeX submission gates, stateless quantitative replay, and host-guarded SQLite evidence state (`CLI` + zero-arg `stdio MCP` + `replay_quantitative()` + `7` Agent Skills) across Python `3.10`–`3.15`.**

Language models summarize papers fluently yet fail predictably on exact arithmetic and external records: they repeat miscalculated $p$-values, miss rounding-impossible percentages, cite retracted or unused bibliography entries, leave author names inside double-blind PDF metadata, and lose track of which table backs which claim.

`academic-research-kernel` (`3.3.0`) separates prose reading from deterministic verification. Run it from your terminal, call `replay_quantitative(name, inputs)` in Python without opening a database, or connect the zero-argument `academic-research-kernel-mcp` server to an MCP or `SKILL.md` host:

```bash
# Latest published release on PyPI (currently 3.2.0; installs 3.3.0 once tagged and published)
uv tool install "academic-research-kernel[research]"
academic-research-kernel verify-work "10.1038/nature14539" --normalize-only
# -> {"input": "10.1038/nature14539", "type": "doi", "value": "10.1038/nature14539", "canonical": "https://doi.org/10.1038/nature14539"}
```

![Monochrome Architecture of academic-research-kernel v3.3.0](docs/assets/architecture.svg)

---

## Documentation Hub

| Entry Page | Scope & Contents |
| :--- | :--- |
| **[Interactive Portal (`docs/index.html`)](docs/index.html)** | Zero-dependency monochrome bilingual HTML portal with `5` tabs, copyable host configs, an in-browser `GRIM` percentage verifier, and a searchable 24-tool catalog. |
| **[Quick Start & Host Wiring (`docs/getting-started.md`)](docs/getting-started.md)** | Two-minute setup across Python `3.10`–`3.15`, `v3.3.0` stateless replay and host transaction overview, dependency breakdown, and configurations for Claude Code, Codex, Cursor, and Hermes Agent. |
| **[Kernel Architecture (`docs/kernel-architecture.md`)](docs/kernel-architecture.md)** | Pure-compute vs. `_WriteConnection` state paths, the `41`-module / `107`-edge lower-triangular DAG, host SQLite rollback quarantine, result-field contracts, and all `24` MCP tools. |
| **[Empirical Case Studies (`docs/case-studies.md`)](docs/case-studies.md)** | Denominators, reproduction commands, and scope limits for **`721` `openai/math` manuscripts**, **`276,114` OpenReview positive-score reviews across `7` snapshots** (including `6` `NeurIPS 2026` mirror cohorts), the **30-case ground-truth suite**, and the **60-paper 4-arm ablation**. |
| **[Distribution & Release Gate (`docs/distribution-release.md`)](docs/distribution-release.md)** | Wheel/`sdist` layout, Python `3.15` conditional constraints, portable JSON migration from `v3.1.0`, `v2.x -> v3.0.0+` compatibility adapters, and single-read SHA-256 release verification. |

---

## 1. Quick Start & What `v3.3.0` Adds

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run the kernel on Python `3.10`–`3.15` (`PEP 562` lazy exports keep top-level package import free of eager `scipy` and `statsmodels` loads):

```bash
# Mode A — Direct CLI (published PyPI release: uv tool install "academic-research-kernel[research]"; local 3.3.0 checkout: uv tool install ".[research]" or base uv tool install .)
academic-research-kernel doctor
academic-research-kernel lint-submission ./manuscript/main.tex --venue iclr --phase submission --check-academic-style

# Mode B — Zero-arg stdio MCP server (24 tools; protocol 2024-11-05 through 2026-07-28)
claude mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp
codex mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp

# Mode C — Pure in-process Python 3.3.0 replay (run from a 3.3.0 checkout via --with ., or run python -c inside a venv with academic-research-kernel>=3.3.0 installed)
uv run --no-project --with . python -c 'from academic_research_kernel.mcp_server import replay_quantitative; print(replay_quantitative("academic_check_percentage", {"count": 18, "sample_size": 20, "percent": 90.0, "decimals": 1})["outputs"]["consistent"])'
academic-research-kernel research skill --output ./audit-paper
```

Key `v3.3.0` capabilities on top of `v3.2.0` (details in [`docs/kernel-architecture.md`](docs/kernel-architecture.md)):
- **Host-guarded SQLite write transactions (`_WriteConnection`)**: Prepares `EXPLAIN ROLLBACK` before `BEGIN IMMEDIATE` when a host authorizer is installed, rejects suppressed `PRAGMA` reads, bounds write-lock waits to `<= 40` slices within `10 s` without replaying caller bodies, and quarantines connections if mid-transaction rollback permission is revoked.
- **Stateless quantitative replay (`replay_quantitative`) & streaming LOO (`loo_rows`)**: Runs the four numerical audit tools directly from frozen JSON snapshots without opening SQLite or minting `execution_id`, paired with opt-in host adapters in `docs/maintenance/ark-3.3.0/`.
- **Batched ledger prefetch & Python `3.10`–`3.15` matrix**: Batches CEG import probes (`_ceg_keyed_rows`), caches plain-JSON schema subtrees, indexes `decision_events(decision_id, seq)` and first-hit title groups (`_TitleGroup`), clarifies `convergence_status` vs. `strict_provenance`, and validates wheel installs through Python `3.15` and Windows 11 ARM.

---

## 2. Empirical Results & Reproducible Receipts at a Glance

Every measurement below pairs a deterministic command or SHA-256 receipt with its explicit scope boundary (full tables in [`docs/case-studies.md`](docs/case-studies.md)):

| Study & Corpus | Deterministic & Audit Measurements | Scope Boundary & Receipt |
| :--- | :--- | :--- |
| **`openai/math` AI Manuscripts** (`721` `.tex` papers, `373` families, `~2.77M` TeX lines) | `lint-submission` + `research prepare` flag **`645` uncited bibliography entries** (`UNCITED_BIBLIOGRAPHY_ENTRY`) across `141` papers (`19.6%`) and **`342` unresolved TeX `\ref` targets** (`UNRESOLVED_REFERENCE`) across `9` papers (`86.1 s`, `0` false alarms on `microtype[final]`); companion corpus scripts map **`448` unanchored abstract strong claims** (`62.1%`), **`387` papers (`53.7%`)** forming **`593` internal preprint edges**, and `175/721` (`24.3%`) main-result Lean mappings (`46/245` scope docs marking clauses `not included`) | `UNCITED_BIBLIOGRAPHY_ENTRY` counts listed references unused in body citations (`verify-work` checks DOI existence and retractions); external sweep scripts & third-party manuscripts are kept outside the wheel ([details](docs/case-studies.md#case-study-1-scale-auditing-721-ai-generated-mathematical-manuscripts-openaimath)) |
| **Four AI Conference Series, Seven Snapshots (`2025–2027`)** (`83,364` primary-cohort papers / `88,727` full-mirror unique, `81,018` scored, `276,114` positive-score official reviews) | **`NeurIPS 2026`** (`9,390` full-mirror papers across `6` cohorts, `29,480` total reviews): main-track accepted (`7,897` scored, `3.13` reviews/paper) reaches **`494`** median words (`+27.0%` vs `389` in `2025`) and **`22.43%`** unanimity vs **`17.30%`** `i.i.d.` baseline (`+5.13 pp`); `Position` audited separately on `1–5` `agreement`. **`ICLR 2027`** (`40,777` scored, `1–4` scale) reaches **`25.92%`** unanimity vs **`13.84%`** baseline; `ICLR 2026` topic mentions span **`48.2%`** (Oral) to **`63.6%`** (Desk Reject) | Reports public-mirror cohort score distributions, multi-reviewer unanimity shares, and lexical topic-mention rates ([v2 receipt JSON](https://github.com/xngg1021/academic-research-kernel/blob/main/docs/benchmarks/peer-review-forensics-2025-2027-v2.json)) |
| **30-Case Offline Ground-Truth Suite** (`16` DOI/retraction + `14` Nuijten/Bakker & gate cases) | Bibliographic/retraction: **`TP=10, TN=6, FP=0, FN=0`**; Statistical/gate: **`TP=8, TN=5, FP=1, FN=0`** (**`TP=18, TN=11, FP=1, FN=0`** overall) | Discloses the frozen runner's single point-statistic rounding `FP` on `t(15)=2.3, p=.033` (`S14`); `--offline` checks substantive parity against the frozen `v3.0.0` receipt ([receipt JSON](https://github.com/xngg1021/academic-research-kernel/blob/main/docs/benchmarks/real-world-audit-benchmark-v1.json)) |
| **60-Paper (`120`-Claim) 4-Arm Ablation** (external harness; `gpt-6.2-sol` + `gpt-6.2-astra` audit) | Stateless tools (`Arm-C`) cut missed statistical defects in `S1` to **`0`** (`29/30`), while `v3.0.0` hard-gated `Arm-D` (`111/120`, `58/60` completed) exposed a `0.60` title-overlap heuristic collision against free-text QA (`116/120`) | Drove `v3.1.0+` three-valued `"uncheckable"` matching on high-overlap non-exact titles (word Jaccard `>= 0.85`) so hard SQLite blocks guard only exact invariants ([details](docs/case-studies.md#case-study-4-60-paper-120-claim-four-arm-controlled-ablation--gate-evolution)) |

---

## 3. Seven Workflow Skills & Task Routing

Consolidated since `3.0.0` from `14` legacy scripts into **seven task-oriented skills**:

| Skill Directory | Concrete Task & Scope Boundary | Key CLI Commands & MCP Tools |
| :--- | :--- | :--- |
| [`skills/audit-paper`](skills/audit-paper/SKILL.md) | Check statistics, tables, source locators, and reproducibility checklists in an external/paired paper, including storage/bandwidth bounds. | `research`, `table-forensics`, `repro-checklist`, `ledger`, `academic_recompute_statistics`, `academic_table_forensics` |
| [`skills/verify-citations`](skills/verify-citations/SKILL.md) | Verify DOIs/metadata, track Crossref/OpenAlex retractions in SQLite, merge corpora, and locate legal OA PDFs. | `verify-work`, `retraction-watch`, `literature-watch`, `collect-corpus`, `locate-oa` |
| [`skills/audit-peer-review`](skills/audit-peer-review/SKILL.md) | Analyze offline OpenReview score/length/unanimity distributions and companion GitHub repositories. | `openreview-audit`, `repo-forensics --github-repo`, `academic_openreview_audit` |
| [`skills/meta-analysis`](skills/meta-analysis/SKILL.md) | Pool fixed/random effects (`DL`), run subgroup $Q_{\text{between}}$ & WLS meta-regression, Egger, and trim-and-fill. | `meta-analyze`, `bibliography`, `academic_meta_analyze` |
| [`skills/check-submission`](skills/check-submission/SKILL.md) | Gate **your own draft**: multi-file LaTeX, venue limits, double-blind PDF/source anonymity, `CEG` anchors, and `booktabs` tables. | `lint-submission`, `sanitize-submission`, `generate-table`, `check-venue` |
| [`skills/cross-review`](skills/cross-review/SKILL.md) | Coordinate live multi-model blind review, anonymous `Proposal-N` challenge, and SHA-bound minority-protected synthesis. | `cross-review`, `academic_cross_review` |
| [`skills/compute-math`](skills/compute-math/SKILL.md) | Probe CPU/GPU/BLAS environments, emit schema-validated `ComputeReceipt`, and route scientific tasks. | `compute-probe`, `academic_scfabric_hardware_probe` |

---

## 4. Core End-to-End Commands & Local QA Gate

Replace the example paths with your files. `sanitize-submission` reports identity leaks without modifying manuscript files; `retraction-watch --live` performs network requests.

```bash
# Audit an external paper & track retractions in transactional SQLite STRICT + WAL state
academic-research-kernel research prepare ./paper.pdf --project ./paper-state
academic-research-kernel table-forensics --input ./table-spec.json
academic-research-kernel retraction-watch --dois "10.1038/nature14539" --state-db ./watch.sqlite3 --live

# Scan your own submission for identity leaks, then lint LaTeX and the compiled PDF
academic-research-kernel sanitize-submission ./submission-dir --forbidden-token "Alice Smith"
academic-research-kernel lint-submission ./submission-dir/main.tex \
  --venue iclr --phase submission --pdf ./submission-dir/main.pdf \
  --ceg ./ceg.json --require-ceg-binding --check-academic-style
```

From a development checkout, run the full test suite and out-of-tree wheel/`sdist` acceptance gate:

```bash
uv lock --check
uv run --frozen --extra qa --extra research pytest -q tests
uv build --no-create-gitignore
uv run --frozen --extra qa --no-editable python -m twine check --strict dist/*
uv run --frozen --extra qa --extra research python -m academic_research_kernel.release_gate --package-acceptance --dist dist
```

---

## 5. Author & License

Author: Junfu Shi (SJF, `xngg1021`). Covered material in this repository is licensed under the **Source Lineage License 1.0** (`LicenseRef-Source-Lineage-1.0`) within the scope stated in [LICENSE-APPLICATION.md](LICENSE-APPLICATION.md); provenance and preserved-MIT upstream boundaries (`SLL-APPLICATION.json`) are documented in [SOURCE-LINEAGE.md](SOURCE-LINEAGE.md), [LICENSE-HISTORY.md](LICENSE-HISTORY.md), and [REPOSITORY-IDENTITY.md](REPOSITORY-IDENTITY.md). SLL 1.0 permits free academic and commercial use, modification, redistribution, and proprietary extensions provided required license and lineage notices are preserved; installing via `pip`/`uv` or invoking the CLI/MCP server locally or as a network service without distributing covered copies creates no attribution or open-sourcing obligation on your own repository; when distributing unmodified or modified covered material, Sections 3.2, 4, 5.1, and 6 of [LICENSE](LICENSE) require identifying continued SLL 1.0 application, accompanying the copy with an unmodified copy of [LICENSE](LICENSE), retaining supplied copyright/license notices, warranty/liability disclaimers, and relevant Source Lineage Information (see [LICENSE-APPLICATION.md](LICENSE-APPLICATION.md) and [SOURCE-LINEAGE.md](SOURCE-LINEAGE.md)), and accurately indicating modifications while retaining supplied indications of prior modification; additional terms on larger works may not restrict or override upstream rights under SLL 1.0, and distribution may not misrepresent lineage or imply endorsement or official status (this summary is non-normative; third-party files such as [tests/upstream/LICENSE](tests/upstream/LICENSE) remain under their original licenses).
