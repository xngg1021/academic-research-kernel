# Kernel Architecture, Lower-Triangular Topology & 24 MCP Tools (`v3.3.0`)

[Home (`README.md`)](../README.md) · [简体中文](kernel-architecture.zh-CN.md) · [Interactive Portal (`index.html`)](index.html) · [Quick Start](getting-started.md) · [Empirical Case Studies](case-studies.md) · [Distribution & Release](distribution-release.md)

## Overview

`academic-research-kernel` (`v3.3.0`) is an offline-first, deterministic scholarly verification and manuscript engineering runtime supporting Python `3.10`–`3.15`. It pairs a stateless numerical replay path (`replay_quantitative`) with a host-guarded `SQLite` state core (`STRICT` tables, `WAL` journaling for file-backed databases, `application_id = 0x41524B33`, `user_version = 4`), loading scientific and schema dependencies (`numpy`, `scipy`, `statsmodels`, `jsonschema`) on demand.

The verifier lives inside a single installable package (`src/academic_research_kernel/`), exposing **24 `stdio MCP` tools**, **26 canonical JSON Schemas** (`21` Draft 2020-12 + `5` Draft-07, all bound in `KIND_SCHEMA_MAP`), **20 canonical CLI command groups** excluding the separately counted `mcp` launcher and legacy aliases, **two dedicated console entry points** (`academic-research-kernel` and `academic-research-kernel-mcp`), **`mcp_server.replay_quantitative(name, inputs)`**, and **7 Agent Skills**:

![Monochrome Architecture of academic-research-kernel v3.3.0](assets/architecture.svg)

---

## Core Architectural Layers

### 1. Strictly Lower-Triangular Module Topology (`41` Modules, `107` Regression-Checked Edges)

The package contains `41` Python modules (`29,334` physical lines across `src/academic_research_kernel/`). The `test_package_dependency_matrix_is_strictly_lower_triangular` regression test checks acyclicity and lower-triangular order for a graph built from static AST imports, direct `_mod()` calls, and `mcp_server._LAZY_ATTRS`; that graph has `107` distinct package-internal edges in `v3.3.0`. Adding the targets of `__init__._LAZY_PUBLIC_EXPORTS` and the handlers' `srv._mod()` calls yields an expanded graph of `121` distinct edges, which is also acyclic:

| Subsystem | Modules & Line-Cap Contracts (`v3.3.0`) | Core Responsibility |
| :--- | :--- | :--- |
| **Package & CLI Entry** | `__init__.py`, `_version.py`, `cli.py`, `interop.py`, `release_gate.py` | `PEP 562` lazy top-level exports without eager `scipy` or `statsmodels` loading, CLI routing (`Python 3.10–3.15` guard), historical JSON normalization, and single-read release archive verification. |
| **Modular `stdio MCP` & Stateless Replay** | `mcp_server.py` (`< 700` lines), `_mcp_catalog.py`, `_mcp_handlers.py`, `_mcp_quant_handlers.py` | `Content-Length` and NDJSON framing, version-gated JSON-RPC batching, non-blocking POSIX `poll()` for high-numbered descriptors, Windows binary pipe and Winsock readers, and stateless `replay_quantitative(name, inputs)` over `_CALCULATIONS`. |
| **Modular SQLite State & Transaction Guard** | `state_db.py` (`< 1,800` lines, including `STRICT` DDL & `_WriteConnection`), `_stdlib.py`, `_state_validators.py` (`< 1,800` lines), `_state_ceg_decisions.py`, `_state_execution_auth.py` (`< 1,800` lines), `_state_portable_io.py` | `13` public and `14` lossless-import `STRICT` tables, host-authorizer `EXPLAIN ROLLBACK` preflight and rollback quarantine, bounded `<= 10 s` lock admission, batched `_ceg_keyed_rows` prefetch, plain-JSON schema caching, and `HMAC-SHA256` execution provenance. |
| **Deterministic Verification Engines** | `recompute.py`, `meta_core.py`, `verify_work.py`, `deduplicate_works.py`, `openreview_audit.py`, `pre_submission_linter.py`, `double_blind_sanitizer.py`, `watch.py`, `cross_review.py`, `compute_probe.py`, `receipt_to_latex_table.py`, `venue_template_manager.py`, `research/*` | Statistical $p$-value rounding intervals, table partition conservation, scaled inverse-variance meta-analysis (`loo_rows` hook), `_TitleGroup` first-hit work deduplication, multi-file LaTeX/BibTeX linting, isolated PDF worker scanning, and DNS-pinned HTTPS lookups. |

JSON-RPC arrays of `1` to `64` items are accepted only when the session has negotiated exactly MCP `2025-03-26` and received `notifications/initialized`. Empty or oversized arrays, batches before initialization completes, and batches under any other negotiated version return `-32600`. `initialize` itself is not allowed inside a batch. Notifications do not produce response entries.

### 2. Transactional SQLite Research State & Lossless Portable Merge (`state_db.py`)

`ResearchStateDB` stores research state in `13` public and `14` lossless-import tables, all declared `STRICT`. The database uses immediate foreign keys and SHA-256 digests of canonical JSON. It runs writes in transactions and uses `SAVEPOINT`s for nested write transactions:

- **Database identity and schema guard**: Writable initialization can claim an empty, uninitialized SQLite file. The state store otherwise rejects unrelated databases, migrates older ARK schemas to `user_version = 4` in an immediate transaction, and refuses newer schema versions.
- **Portable merge preflight**: `import_ceg_dict` and `import_decision_ledger_dict` check schema and semantics before writing imported rows. The database-dependent preflight checks evidence authority, manifests, decision timelines, and review items against a transaction-stable snapshot. If preflight rejects a conflict, `sqlite3.Connection.total_changes` remains unchanged from its pre-call value:
  - *Academic authority matching*: Qualified `evidence_receipt` anchors match across claim–evidence graphs and Research Decision Logs by `(claim_digest, payload_sha256)`—even when no physical artifact row was pre-registered—while ordinary `source` and `data_snapshot` citations remain cleanly isolated.
  - *Correction text and explicit nulls*: Native `correct_decision_outcome` and portable imports keep the original rationale for storage and hashing, including whitespace, newlines and Unicode composition. Reopening preserves the `outcome_digest`, explicit `metadata.verdict_override = null` and the `dl-<ledger_digest[:16]>` binding.
  - *First import and replay*: Importing one snapshot into an empty store preserves the authored order of every array. Replaying that identical snapshot makes zero SQLite changes.
  - *Peer merges*: By default, `adopt_order=False` merges distinct compatible snapshots in canonical stable-key order across all display collections. Even in a graph with no claims, unlinked anchors sort by `id` and external uncertainties by `item_id`. Events and corrections keep their public sequence numbers. All arrival orders produce the same export and digest. On both the original store and a fresh recipient of the merged export, replaying any contributor or the export itself leaves `total_changes` and `iterdump()` unchanged.
  - *Local presentation edits*: In Python, `adopt_order=True` on either import method saves the requested display order. Repeating the edit writes nothing. Content checks still apply. The order does not affect evidence eligibility or turn derived items into curated ones. When native evidence changes a claim’s status, obsolete `unverifiable_claim` or contested-claim items disappear. Separately authored review items remain. The CEG schema calls the latter `unresolved_contradiction`, not `contested_claim`.
  - *Standalone uncertainties*: If no peer defines the `subject_id` as a claim or decision, external items merge by `item_id`. The same ID with a different body is a conflict, whether the item is derived or curated. If a peer defines the subject but its snapshot omits the item, preflight rejects the second import as a history collision in either order, with zero SQLite writes. If the owning snapshot includes the matching item, every arrival order converges and replay writes nothing.
  - *Claim status*: When creating a claim in Python or through MCP, use `status` for the claim state. A duplicate `metadata.status` must match the resulting state. Portable snapshots retain their separately authored metadata.
- **Execution-bound provenance and HMAC key contract**: Creating or authenticating persisted execution receipts and artifact bindings requires a 64-hex-character `ARK_EXECUTION_KEY_HEX`. An in-memory database can use an ephemeral process key when the environment variable is unset.

### 3. Controlled Network & Subprocess I/O (`research/sources.py`, `double_blind_sanitizer.py`)

- **DNS-pinned public HTTP (`controlled_urlopen`)**: Disables ambient proxies (`ProxyHandler({})`), resolves and pins public IPs before socket connection to block DNS-rebinding TOCTOU attacks, revalidates redirects, and enforces strict response byte caps.
- **Isolated PDF worker subprocess (`controlled_read_pdf_pages`)**: Extracts PDF page text, `/Info` metadata dictionaries, and raw XMP XML streams inside a `python -I -c` child process with wall-clock timeouts and bounded output drains (`pypdf==7.0.0`, `fonttools==4.65.0`). `research prepare`, `lint-submission`, and `sanitize-submission` route untrusted PDFs exclusively through this isolated worker.

### 4. Deterministic Statistical, Meta-Analytic & Forensic Engines (`recompute.py`, `meta_core.py`, `openreview_audit.py`)

- **Single-paper statistical audit (`recompute.py`, `table-forensics`)**: Exact `Decimal` rounding-interval verification for $t$, $F$, $\chi^2$, and Wald $z$ $p$-values (within joint non-overflow IEEE-754 bounds `df in [1e-6, 1e8]`, `|t|, |z| <= 1e150`, `chi2 <= 1e300`, `F <= 1e300`, `df1 * F <= 1e300` using SciPy native `sf` and finite `logsf`, returning three-valued `None` when underflowed or out of domain), confidence-interval symmetry, `2x2` odds/risk ratios, `Cohen's d` / `Hedges' g`, percentage denominators, bounded-scale SD bounds, partition conservation, and ablation constant-offset shifts. The `table-forensics` CLI command and `academic_table_forensics` MCP tool also check physical storage and full-scan latency lower bounds under an assumed bandwidth ceiling. High-overlap non-exact bibliographic title comparisons (`verify_work.py`, word-token Jaccard `>= 0.85`, preserving relational comparators `<`, `>`, `<=`, `>=`, `!=`, `=`) return `"uncheckable"` (`None`) rather than fuzzy false positives, while lower-overlap titles (`< 0.85`) return `"mismatch"` (`False`).
- **Meta-analysis & stateless quantitative replay (`meta_core.py`, `_mcp_quant_handlers.py`, `mcp_server.py`)**: Fixed-effect and DerSimonian-Laird random-effects pooling, $Q / I^2 / \tau^2$ heterogeneity, leave-one-out sensitivity (with `_compute_meta(..., loo_rows=...)` supporting streaming or summary leave-one-out via `docs/maintenance/ark-3.3.0/meta_host.py`), Egger regression, and trim-and-fill, using `min(v_i) / v_i` scaled inverse-variance weights so ultra-small variances (`1e-320`) never overflow IEEE-754 `1/v` to `NaN`. Calling `mcp_server.replay_quantitative(name, inputs)` freezes and schema-validates the request for `academic_recompute_statistics` (aliases `academic_recompute_stat`, `verify_statistical_consistency`), `academic_check_percentage`, `academic_table_forensics`, and `academic_meta_analyze` (alias `run_meta_analysis`) while rejecting `db_path`, touching no SQLite database, and minting no `execution_id`.
- **OpenReview mirror analysis (`openreview_audit.py`)**: The kernel reads ICLR and COLM ratings, ICML recommendations and NeurIPS scores offline. At NeurIPS 2026, the main and `Evaluations & Datasets` tracks use `rating` on a 1–6 scale; `Position` uses `agreement` on a 1–5 scale.
  - `summarize_venue_mirror` reports score histograms and median review length by confidence level. Among papers with multiple positive scores, it reports the share with identical scores after rounding to four decimal places. The benchmark runner separately computes quantiles of paper means and the unanimity baseline for independent draws from the observed score distribution.
  - Only the venue summary uses `replies_avg[0]`. A record counts toward the discussion statistics if it has raw scores and the first element of `replies_avg` is a finite nonnegative JSON number. Integers need not fit in a float. Booleans never count.

### 5. Pre-Submission LaTeX, BibTeX & CEG Gatekeeper (`pre_submission_linter.py`)

- Resolves root-relative and parent-relative `\input{...}` and braceless `\input file` trees while masking comments, `\verb`, and `verbatim` / `lstlisting` / `minted` / `comment` environments line-accurately.
- Scopes BibTeX key and duplicate checks strictly to `\bibliography{...}` and `\addbibresource[...]{...}` declarations (with transitive `crossref` / `xdata` closure for `--check-academic-style` uncited-entry checks).
- Distinguishes conference template `[final]` / `[preprint]` / `[cameraready]` leaks from benign typesetting package options (`\usepackage[final]{microtype}`, `hyperref`, `listings`, `graphicx`).
- Counts shared body+`References` transition pages accurately toward main-body page limits when substantive prose precedes the bibliography heading.
- Verifies per-line `% ark:claim=<ID>` bindings against `eligible` CEG anchors and checks numeric/lexical consistency between manuscript sentences (including escaped `12.5\%`) and bound CEG claim statements.

---

## All 24 MCP Tools (`academic_research_kernel.mcp_server`)

1. `research_state_ingest` — Batch ingestion of research artifacts and lineage edges into SQLite `STRICT` state; atomic by default (`atomic` can be disabled).
2. `research_artifact_ingest` — Ingest one research artifact or `v2.4` envelope and return an ingestion receipt and state digest; also supports dry-run validation.
3. `research_artifact_validate` — Validate an artifact or `v2.4` envelope against the canonical JSON schema and kind-specific invariants without mutating state.
4. `research_receipt_verify` — Verify the canonical SHA-256 payload digest or check an academic-evidence or lineage payload against its `ReceiptRef`.
5. `research_object_resolve` — Deterministic five-state entity resolution (`EXACT`, `STRONG_MATCH`, `CANDIDATE`, `CONFLICT`, `UNRESOLVED`).
6. `research_lineage_trace` — Traverse transitive ancestors using SQLite or an inline lineage graph. Inline traversal is `unchecked`; the SQLite route verifies stored hashes.
7. `claim_evidence_add` — Transactional insertion of claims and evidence bindings.
8. `claim_evidence_validate` — Check the CEG schema and `validate_ceg_semantics` rules for an inline `ceg` or `graph`, or a graph exported from `db_path`. Optionally require authenticated support provenance with `strict_provenance`.
9. `claim_evidence_trace` — Export the graph or return a claim and its evidence edges from SQLite or an inline graph. For a specified claim, the inline route also returns its anchor and evidence eligibility.
10. `decision_record` — Append-only research decision & negative-result logging.
11. `decision_transition` — Append a prune or reopen event to an existing decision. Lifecycle states are `active`, `pruned`, and `reopened`; new decisions begin `active` or `pruned`. Existing decisions can move from `active` or `reopened` to `pruned`, or from `pruned` to `reopened`. Superseding a decision uses `new_state = "pruned"` and `reason = "superseded"`, with `superseded_by_id` naming the replacement decision.
12. `decision_ledger_validate` — Validate Decision Ledger schema and semantics for an inline receipt or stored ledger; report whether verification includes artifact payloads or only structure and self-consistency.
13. `decision_trace` — Read the decision record and its chronological events. The inline-ledger path also returns corrections, bases, and uncertainties.
14. `academic_recompute_statistics` — Recompute $t$, $F$, $\chi^2$, and Wald $z$ statistics or $p$-values as applicable. Check effects and ratios, confidence intervals, SD bounds, sample size against degrees of freedom, and power or required sample size.
15. `academic_check_percentage` — Integer numerator / denominator compatibility verification.
16. `academic_table_forensics` — Check partition conservation and constant-offset ablation deltas. The `storage_bandwidth` input checks physical storage and uncompressed full-scan latency lower bounds under an assumed bandwidth ceiling.
17. `academic_meta_analyze` — Fixed/DL random-effects pooling, $Q/I^2/\tau^2$, subgroup $Q_{\text{between}}$, WLS meta-regression, LOO, Egger test, and trim-and-fill.
18. `academic_verify_source` — Normalize publication identifiers and compare DOI records from Crossref and OpenAlex. Reads supplied records offline; live lookups require `live`.
19. `academic_openreview_audit` — Audit OpenReview forum notes or venue rating distributions from supplied data, with a forum lookup when only `forum_id` is provided.
20. `academic_double_blind_sanitize` — Scan manuscript files or directories, including TeX, BibTeX, and PDF `/Info` and XMP metadata, for double-blind leaks; redact matched fragments in the public output (`matched="[REDACTED]"`).
21. `academic_pre_submission_lint` — Check TeX includes, references, bibliography, venue layout, and blind leaks, with page limits, CEG claim bindings, and academic-style checks when configured.
22. `academic_retraction_watch` — Check DOI retraction and correction deltas using SQLite state and compare-and-swap ordering.
23. `academic_scfabric_hardware_probe` (alias `academic_compute_probe`) — Degradation-tolerant CPU/GPU/library probe and optional `compute-receipt-1.0` benchmark.
24. `academic_cross_review` (alias `cross_review_deliberate`) — Multi-model sparse deliberation clustering, $O(N^3)$ derangement, anonymous challenge planning, and minority-protected synthesis.

---

## Host-Managed SQLite Write Policy & Quarantine (`v3.3.0`)

A host embedding `ResearchStateDB.transaction()` must permit rollback for the entire write scope:

- **Pre-admission `EXPLAIN ROLLBACK` & mandatory `PRAGMA` check**: Connections carrying a host `set_authorizer` prepare `EXPLAIN ROLLBACK` before the outer `BEGIN IMMEDIATE` (triggering policy evaluation without executing a rollback). Refusal stops admission before any transaction begins. Returning `SQLITE_IGNORE` on `SQLITE_TRANSACTION` or `SQLITE_SAVEPOINT` is converted into `SQLITE_DENY`, and suppressing mandatory `PRAGMA foreign_keys`, `PRAGMA recursive_triggers`, or `PRAGMA busy_timeout` reads raises `sqlite3.OperationalError`. Business table permissions set by the host are never overridden.
- **Mid-transaction revocation & connection quarantine**: If the host revokes rollback permission mid-transaction or a nested `SAVEPOINT` cleanup fails, the primary failure is raised with the cleanup error chained (`__cause__`), and `_WriteConnection` marks the connection `_quarantined = True` rather than silently swapping connections (which would discard private `:memory:` state while SQLite may still hold a write lock). A failed savepoint cleanup aborts the outer transaction even when caller code catches the inner error. To recover, the host must stop using open handles, restore rollback permission, call `conn.rollback()` on the owning thread, and confirm `conn.in_transaction` is `False` before retrying.
- **Bounded write-lock admission**: `begin_immediate()` slices lock contention into at most `40` short waits (`<= 250 ms` each) within `min(busy_timeout, 10 s)` and never replays caller transaction bodies. A lock granted after the deadline is rolled back before caller code runs; a zero timeout makes a single immediate attempt.

## Result-Field Contracts (`convergence_status` & `strict_provenance`)

For `cross-review --stage synthesize` and `review-panel`, `convergence_status` reports the deliberation outcome. `unresolved_count` counts entries in the minority-protected ledger, whereas `receipt.convergence.unresolved_issues_count` also counts contradictions awaiting adjudication. CLI exit `0` indicates that synthesis ran to completion; on inline MCP calls, read `synthesis.convergence_status` when synthesis is present:

| Findings | Ledger count (`unresolved_count`) | Receipt count (`unresolved_issues_count`) | `convergence_status` |
|---|---:|---:|---|
| Two reviewers agree, no pending questions | 0 | 0 | `CONVERGED` |
| Two disagree, no uninvolved reviewer | 0 | 1 | `UNRESOLVED_CONTESTED` |
| A third reviewer is assigned but has not replied | 0 | 1 | `PARTIAL_PROGRESS` |

In CEG validation, `supported` indicates that a claim carries positive support edges from caller-supplied artifacts or kernel execution receipts. Read `valid`, `errors`, and `provenance_summary` together: default validation checks graph structure and anchor bindings, whereas `strict_provenance` requires at least one HMAC-authenticated kernel execution support edge (verified against the originating store's key) per `supported` claim alongside any external edges. On MCP, transport success (`isError: false`) delivers the validation verdict in `valid`; on the CLI, inspect both the exit code and the JSON validation report.
