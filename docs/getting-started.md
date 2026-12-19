# Quick Start, Environment Onboarding & Host Wiring (`v3.3.0`)

[Home (`README.md`)](../README.md) · [简体中文](getting-started.zh-CN.md) · [Interactive Portal (`index.html`)](index.html) · [Kernel Architecture](kernel-architecture.md) · [Empirical Case Studies](case-studies.md) · [Distribution & Release](distribution-release.md)

`academic-research-kernel` (`v3.3.0`) runs as a standalone command-line tool, a zero-argument `stdio MCP` server, a stateless in-process Python library (`replay_quantitative`), or a seven-skill agent bundle across Python `3.10` through `3.15` on Linux, macOS, and Windows (including Windows 11 ARM).

---

## 1. Onboarding Across `v3.1.0` → `v3.3.0`

| Area | `v3.1.0` Setup Requirement | `v3.2.0` / `v3.3.0` Experience |
| :--- | :--- | :--- |
| **Python runtime range** | `mcp.json` hardcoded `--python 3.12`, forcing hosts without `3.12` to install an extra interpreter. | Hardcoded pin removed (`v3.2.0`) and runtime support widened through Python `3.15` (`>=3.10,<3.16` in `v3.3.0`), using conditional `3.15` wheel constraints without disturbing `3.10`–`3.14` pins. |
| **MCP launch & pure-Python replay** | Required passing `academic-research-kernel mcp`; calling the four numerical tools in-process went through MCP handlers that touched session state. | Zero-argument `academic-research-kernel-mcp` handles binary `Content-Length` and `NDJSON` frames across Windows pipes/Winsock and high-descriptor POSIX `poll()`. `v3.3.0` also exposes `replay_quantitative(name, inputs)` for pure calculations with zero SQLite files and zero `execution_id` side effects. |
| **Top-level exports & host-guarded SQLite merges** | Fewer top-level exports; cross-machine merges required copying full SQLite files and lacked host-authorizer rollback quarantine. | `PEP 562` lazy exports expose `ResearchStateDB`, validators, and recomputation helpers without eager `scipy` or `statsmodels` imports. `ledger` supports batched `import-ceg` and `import-decisions` merges, while `_WriteConnection` (`v3.3.0`) preflights `EXPLAIN ROLLBACK`, checks mandatory `PRAGMA`s, bounds lock waits to `<= 10 s`, and quarantines connections if mid-transaction rollback permission is revoked. |

### Installed Dependencies & On-Demand Loading

`uv tool install` automatically creates an isolated tool environment for `academic-research-kernel` and its dependencies. `pip install` uses the active or selected Python environment and does not create one. If you use `pip`, create and activate a virtual environment first.

Lazy loading speeds up startup without reducing the number of packages you download. The verifier does not require R, a LaTeX distribution, or a database server.

- **Core wheel dependencies** (installed automatically and loaded on demand; `doctor` loads `jsonschema`): `jsonschema>=4.23,<5`, `numpy>=1.26,<3`, `scipy>=1.11,<2`, and `statsmodels>=0.14,<0.16` (with conditional `[tool.uv]` constraints `pandas>=3.0.6` and `pyyaml>=6.0.5` on Python `3.15+`).
- **Recommended `[research]` extra** (for untrusted PDF text, `/Info`, and `XMP` extraction inside isolated `python -I -c` worker subprocesses): `pypdf==7.0.0` and `fonttools==4.65.0`.
- **Optional environment variables** (none required for local CLI checks, `replay_quantitative()`, or `:memory:` MCP sessions):
  - `ARK_EXECUTION_KEY_HEX`: Set a 64-character hexadecimal HMAC key when issuing or verifying execution-bound receipts in a disk-backed SQLite database. Ordinary database operations do not by themselves require the key.
  - `UNPAYWALL_EMAIL` / `OPENALEX_API_KEY`: Optional polite-pool contact email or quota key for live bibliographic and Open Access lookups (`doctor` and offline checks never touch the network).

---

## 2. Two-Minute Installation & First Offline Commands

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then install the latest published PyPI release (or install directly from a local `3.3.0` checkout via `uv tool install ".[research]"`, or `uv tool install .` for the base package without PDF extras):

```bash
uv tool install "academic-research-kernel[research]"
academic-research-kernel doctor --json
```

Run these offline checks without configuring an API key (replace `./manuscript/main.tex` with your draft's entry file):

```bash
# 1. Normalize a scholarly identifier offline
academic-research-kernel verify-work "10.1038/nature14539" --normalize-only

# 2. Replay a statistical audit in Python 3.3.0 without opening SQLite (run inside a 3.3.0 checkout via --with ., or run python -c inside a venv where academic-research-kernel>=3.3.0 is installed; uv tool install isolates CLI binaries only)
uv run --no-project --with . python -c 'from academic_research_kernel.mcp_server import replay_quantitative; print(replay_quantitative("academic_recompute_statistics", {"t_stat": 2.43, "df": 1315, "p_value_literal": "p = 0.0152"})["outputs"]["consistent"])'

# 3. Check a multi-file LaTeX draft against ICLR submission rules and uncited bibliography entries
academic-research-kernel lint-submission ./manuscript/main.tex --venue iclr --phase submission --check-academic-style

# 4. Export the audit-paper skill and its JSON schemas to a local directory
academic-research-kernel research skill --output ./audit-paper-skill
```

---

## 3. Wiring Into AI Coding & Research Hosts

### Claude Code CLI

```bash
# Ephemeral launch via uvx (tracks latest published PyPI release; pin ==3.3.0 after tagging if desired)
claude mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp

# Or point directly to an already-installed binary
claude mcp add academic-research-kernel -- academic-research-kernel-mcp
```

### OpenAI Codex CLI

```bash
codex mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp
```

### Cursor, desktop MCP clients, and Gemini CLI

Use the zero-argument server entry in your host's configuration (`mcp.json` in Cursor; `settings.json` in Gemini CLI). The executable must already be on the host's `PATH`:

```json
{
  "mcpServers": {
    "academic-research-kernel": {
      "command": "academic-research-kernel-mcp",
      "args": []
    }
  }
}
```

### Hermes Agent (7-Skill Plugin + Bundled MCP)

```bash
hermes plugins install xngg1021/academic-research-kernel --no-enable
hermes plugins enable academic-skills
```

---

## 4. Choosing Between Stateless Replay, `:memory:`, and Disk-Backed SQLite State

- **Stateless replay & ephemeral checks**: `replay_quantitative(name, inputs)` runs `academic_recompute_statistics`, `academic_check_percentage`, `academic_table_forensics`, and `academic_meta_analyze` directly on frozen JSON snapshots without opening SQLite, accepting `db_path`, or minting `execution_id` (see [Kernel Architecture](kernel-architecture.md)). CLI checks such as `lint-submission` and `sanitize-submission` and default `:memory:` `stdio MCP` sessions likewise require zero database files and zero environment variables.
- **Persistent project tracking**: Select a disk database with `--state-db ./project.sqlite3` in the `ledger` or watch CLI, or with `db_path` where the MCP tool accepts it. Set `ARK_EXECUTION_KEY_HEX` only when issuing or verifying execution-bound receipts on disk.
- **Portable JSON exchange**: Use `ledger --action export-ceg` or `ledger --action export-decisions` with `--state-db` and `--output`. Merge a JSON export via `ledger --action import-ceg` or `ledger --action import-decisions` with `--state-db` and `--payload-file`.
- **Preflight, transactional merge, and host authorizer rules**: MCP `claim_evidence_validate` and `decision_ledger_validate` can check an existing database read-only. Opening a closed `WAL` database this way leaves the main `.sqlite3` file bytes unchanged, but SQLite may create a zero-byte `-wal` file and a `-shm` shared-memory index. `import-ceg` and `import-decisions` reject malformed structures and schema violations before `BEGIN`. A top-level import uses `BEGIN IMMEDIATE` (bounded to at most `40` short waits within `min(busy_timeout, 10 s)` and never replaying caller bodies) to check semantic constraints and conflicts against a stable snapshot before writing. Preflight rejection leaves `sqlite3.Connection.total_changes` unchanged. A storage error triggers `ROLLBACK` at the top level; nested transactions use `SAVEPOINT` and `ROLLBACK TO SAVEPOINT`. Rollback restores the records, not the change counter. When a host installs `set_authorizer`, `_WriteConnection` prepares `EXPLAIN ROLLBACK` before admission and quarantines the connection until `conn.rollback()` completes if rollback permission is revoked mid-transaction.
