# 快速入门、环境配置与跨宿主接入指南 `v3.3.0`

[返回主页][home] · [English][en] · [交互式门户][portal] · [内核架构与 24 项工具][architecture] · [实测案例与基准验证][cases] · [分发打包与发布门禁][release]

`academic-research-kernel` `v3.3.0` 支持在 Linux、macOS 及 Windows 系统上配合 Python `3.10` 至 `3.15` 运行，涵盖 Windows 11 ARM 环境。您既可将其作为独立命令行工具使用，也可作为零参数 `stdio MCP` 服务、进程内无状态复算库 `replay_quantitative` 或七项工作流技能包接入智能体客户端。

---

## 一、从 `v3.1.0` 到 `v3.3.0` 的使用体验演进

| 配置与运行环节 | `v3.1.0` 原有要求 | `v3.2.0` 与 `v3.3.0` 现行体验 |
| :--- | :--- | :--- |
| **Python 运行时范围** | `mcp.json` 硬编码了 `--python 3.12`，本机未装 `3.12` 时需额外配置解释器。 | `v3.2.0` 移除硬编码限制，`v3.3.0` 进一步将支持范围扩至 Python `3.10` 至 `3.15`，仅对 `3.15` 施加条件版本约束，不改动 `3.10` 至 `3.14` 的锁定依赖。 |
| **MCP 启动与纯计算重放** | 需传入子命令 `academic-research-kernel mcp`；进程内调用四项数值工具时默认经过带会话状态的分发层。 | 独立入口 `academic-research-kernel-mcp` 零参数即可启动，兼容 Windows 二进制管道与 Winsock 以及高描述符 POSIX `poll()`。`v3.3.0` 新增 `replay_quantitative(name, inputs)`，不触碰 SQLite 也不签发 `execution_id`。 |
| **顶层延迟导出与受控状态合并** | 顶层包导出符号较少；跨设备合并记录需整体拷贝 SQLite 文件，且缺少宿主授权回调下的回滚隔离保护。 | 顶层包通过 `PEP 562` 按需导出 `ResearchStateDB` 与核心核验函数，不在导入时加载 `scipy` 与 `statsmodels`。`ledger` 支持批量预取的便携 JSON 合并，`v3.3.0` 的 `_WriteConnection` 新增 `EXPLAIN ROLLBACK` 预检、`10` 秒有界抢锁与中途失权隔离。 |

### 运行时依赖与按需加载机制

`uv tool install` 会自动创建隔离的工具环境，在其中安装 `academic-research-kernel` 及其依赖。`pip install` 使用当前激活的 Python 环境或您指定的环境，不会自动创建虚拟环境。如果您使用 `pip`，请先创建并激活虚拟环境。

内核通过 `PEP 562` 按需加载科学计算模块，安装时仍需下载相同的依赖包。命令行工具或 MCP 服务的首次响应时间仍包括 Python 解释器的启动时间。您无需另装 R 或 LaTeX，也无需配置独立的数据库服务。

- **基础自动安装依赖**：包含 `jsonschema>=4.23,<5` 与 `numpy>=1.26,<3`，以及 `scipy>=1.11,<2` 与 `statsmodels>=0.14,<0.16`；Python `3.15` 环境下由 `[tool.uv]` 条件约束自动选用 `pandas>=3.0.6` 与 `pyyaml>=6.0.5`。基础命令行分发、SQLite 状态读写与 MCP 握手仅使用标准库，`doctor` 自检与工件校验按需加载 `jsonschema`，数值计算路径再按需加载科学计算库。
- **推荐安装的 `[research]` 扩展**：包含 `pypdf==7.0.0` 与 `fonttools==4.65.0`，供受控隔离子进程 `python -I -c` 解析本地 PDF 正文、`/Info` 元数据字典与 `XMP` 数据流。
- **按需选配的环境变量**：日常离线命令行核查、`replay_quantitative()` 纯数值重放与纯内存 `:memory:` 会话均无需配置任何环境变量。
  - `ARK_EXECUTION_KEY_HEX`：若要在磁盘 SQLite 库中签发或核验绑定内核执行的收据，须设置 64 个十六进制字符作为 HMAC 密钥。日常数据库读写无需设置该密钥。
  - `UNPAYWALL_EMAIL` 与 `OPENALEX_API_KEY`：仅在联网查询开放获取全文或提高检索配额时选配，`doctor` 与离线核查全程不发起网络请求。

---

## 二、两分钟安装与四条离线初体验命令

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，随后一条命令装好带 PDF 解析能力的已发布稳定版并运行离线健康自检；若从本地 `3.3.0` 源码检出安装，可改用 `uv tool install ".[research]"`，仅装核心包则运行 `uv tool install .`：

```bash
uv tool install "academic-research-kernel[research]"
academic-research-kernel doctor --json
```

安装完成后，以下四条离线命令均无需配置密钥。`uv tool install` 仅将命令行程序装入隔离工具环境；进程内导入 `v3.3.0` 的 `replay_quantitative` 可在 `3.3.0` 源码目录通过 `uv run --no-project --with .` 执行，或在已安装 `academic-research-kernel>=3.3.0` 的虚拟环境中调用 `python -c`。示例中的 `./manuscript/main.tex` 指向您自己的草稿入口文件：

```bash
# 1. 离线规范化学术文献标识符
academic-research-kernel verify-work "10.1038/nature14539" --normalize-only

# 2. 在 Python 3.3.0 进程内无状态重放统计检验一致性，不创建任何 SQLite 文件
uv run --no-project --with . python -c 'from academic_research_kernel.mcp_server import replay_quantitative; print(replay_quantitative("academic_recompute_statistics", {"t_stat": 2.43, "df": 1315, "p_value_literal": "p = 0.0152"})["outputs"]["consistent"])'

# 3. 按 ICLR 投稿规范扫描多文件 LaTeX 草稿，并检查正文未引用的悬空书目
academic-research-kernel lint-submission ./manuscript/main.tex --venue iclr --phase submission --check-academic-style

# 4. 将单篇论文核查技能与配套 JSON Schema 导出到本地目录
academic-research-kernel research skill --output ./audit-paper-skill
```

---

## 三、主流智能体客户端一行接入配置

### Claude Code CLI

```bash
# 通过 uvx 免预装隔离拉起最新已发布版；3.3.0 发布后如需锁定版本可附加 ==3.3.0
claude mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp

# 若已通过 uv tool install 全局安装，也可直接注册可执行入口
claude mcp add academic-research-kernel -- academic-research-kernel-mcp
```

### OpenAI Codex CLI

```bash
codex mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp
```

### Cursor 与桌面 MCP 客户端，以及 Gemini CLI

Cursor 使用 `mcp.json`，Gemini CLI 使用 `settings.json`。宿主的 `PATH` 须能找到已安装的可执行文件：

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

### Hermes Agent 七技能插件与内置 MCP

```bash
hermes plugins install xngg1021/academic-research-kernel --no-enable
hermes plugins enable academic-skills
```

---

## 四、无状态重放与 SQLite 状态库的选型

- **纯计算无状态重放与单次核查**：`replay_quantitative(name, inputs)` 直接对冻结 JSON 快照执行 `academic_recompute_statistics` 与 `academic_check_percentage`、`academic_table_forensics` 与 `academic_meta_analyze` 四类计算，拒收 `db_path`，不打开 SQLite，也不签发 `execution_id`，接口规范见[内核架构手册][architecture]。LaTeX 投稿门禁、双盲实名扫描与默认纯内存 `stdio MCP` 会话同样无需数据库文件与环境变量。
- **跨周期项目持久追踪**：`ledger` 与监控命令可通过 `--state-db ./project.sqlite3` 选用磁盘数据库，支持磁盘库的 MCP 工具使用 `db_path`。只有签发或验证绑定内核执行的收据时才需配置 `ARK_EXECUTION_KEY_HEX`。
- **便携 JSON 交换**：`ledger --action export-ceg` 与 `ledger --action export-decisions` 使用 `--state-db` 指定数据库并用 `--output` 保存 JSON；`ledger --action import-ceg` 与 `ledger --action import-decisions` 使用 `--state-db` 指定目标库并用 `--payload-file` 传入待合并文件。
- **写前预检与受控事务合并**：MCP 工具 `claim_evidence_validate` 与 `decision_ledger_validate` 可以只读方式核验现有数据库。SQLite 以这种方式打开已经关闭的 `WAL` 数据库时，主文件 `.sqlite3` 的字节保持不变，但 SQLite 可能创建一个零字节的 `-wal` 文件和一个 `-shm` 共享内存索引文件。`import-ceg` 与 `import-decisions` 在 `BEGIN` 之前拒绝结构错误或不符合 Schema 的文档。顶层导入用 `BEGIN IMMEDIATE` 开启写事务，写锁竞争限制在 `10` 秒内最多 `40` 次短等待且绝不重放业务函数体，在写入前依据同一份快照核验语义并检查冲突。预检拒绝时，`sqlite3.Connection.total_changes` 保持不变。存储出错时，顶层事务用 `ROLLBACK` 回滚，嵌套事务用 `SAVEPOINT` 设置保存点并用 `ROLLBACK TO SAVEPOINT` 回滚。回滚会恢复记录，但不会重置变更计数。若宿主为连接设置了 `set_authorizer`，`_WriteConnection` 会在开启事务前执行 `EXPLAIN ROLLBACK` 预检，并在事务中途回滚权限被撤回时将连接置为隔离态直至显式完成 `conn.rollback()`。

[home]: ../README.zh-CN.md
[en]: getting-started.md
[portal]: index.html
[architecture]: kernel-architecture.zh-CN.md
[cases]: case-studies.zh-CN.md
[release]: distribution-release.zh-CN.md