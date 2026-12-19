# academic-research-kernel `v3.3.0`

<!-- mcp-name: io.github.xngg1021/academic-research-kernel -->

[English](README.md) · [简体中文](README.zh-CN.md) · [交互式多分页门户](docs/index.html) · [快速入门](docs/getting-started.zh-CN.md) · [架构与 24 项工具](docs/kernel-architecture.zh-CN.md) · [实测案例与基准](docs/case-studies.zh-CN.md) · [分发与发布门禁](docs/distribution-release.zh-CN.md)

**离线优先的确定性论文统计核查、多文件 LaTeX 双盲投稿门禁、无状态定量重放与受控 SQLite 证据状态内核，支持 Python `3.10` 至 `3.15`，同时提供独立 `CLI`、零参数 `stdio MCP`、`replay_quantitative()` 与 `7` 项工作流技能。**

大语言模型擅长概括论文大意，但在精确算术与外部记录核对上容易出错：阅读外部论文时常顺着原文复述算错的 $p$ 值与失衡表格，或漏掉已撤稿文献与未被引用的悬空书目；准备自有投稿时，单靠自然语言提示词也拦不住双盲 PDF 元数据里的作者实名残留、跨文件悬空标签与版面超页。

`academic-research-kernel` `3.3.0` 将文本阅读与确定性算子拆开。您可以在终端直接运行子命令，也可以在 Python 进程内调用 `replay_quantitative(name, inputs)` 执行无数据库副作用的纯数值复算，或通过零参数入口 `academic-research-kernel-mcp` 与 `SKILL.md` 接入各类智能体客户端：

```bash
# 从 PyPI 安装最新已发布稳定版；当前公网上架版为 3.2.0，3.3.0 正式打标发布后同一命令即安装 3.3.0
uv tool install "academic-research-kernel[research]"
academic-research-kernel verify-work "10.1038/nature14539" --normalize-only
# -> {"input": "10.1038/nature14539", "type": "doi", "value": "10.1038/nature14539", "canonical": "https://doi.org/10.1038/nature14539"}
```

![academic-research-kernel v3.3.0 黑白分层架构图](docs/assets/architecture.zh-CN.svg)

---

## 专题文档入口

| 专题分页入口 | 页面收录内容 |
| :--- | :--- |
| **[交互式多分页门户 `docs/index.html`](docs/index.html)** | 零外部依赖的黑白双语网页门户，包含 `5` 个功能分页与宿主一键复制配置，内置浏览器端 `GRIM` 百分比核验器及 `24` 项工具检索器。 |
| **[快速入门与宿主接入](docs/getting-started.zh-CN.md)** | Python `3.10` 至 `3.15` 两分钟安装步骤、`v3.3.0` 纯计算重放与状态库选型说明，并附依赖按需加载明细及主流客户端接入命令。 |
| **[内核架构与 24 项工具手册](docs/kernel-architecture.zh-CN.md)** | 对比纯计算路径与 `_WriteConnection` 状态事务路径，展示 `41` 个模块与 `107` 条无环依赖边，说明宿主回滚隔离规则与 `24` 项 MCP 工具。 |
| **[实测案例与基准深度报告](docs/case-studies.zh-CN.md)** | 详列 **`openai/math` `721` 篇 AI 数学手稿规模化核查**、**四大顶会七份快照主口径 `276,114` 条官方正分评审**与 **`NeurIPS 2026` 六个子队列**、**`30` 例离线真值回归集**及 **`60` 篇四臂对照消融**。 |
| **[分发打包与发布门禁](docs/distribution-release.zh-CN.md)** | 说明 `wheel` 与 `sdist` 收录范围及 Python `3.15` 条件依赖约束，介绍 `v3.1.0` 便携 JSON 迁移、`2.x -> 3.0.0+` 兼容适配与单次读字节核验。 |

---

## 一、快速上手与 `v3.3.0` 核心演进

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，随后在 Python `3.10` 至 `3.15` 环境下运行；顶层包通过 `PEP 562` 按需导出，不在导入时提前加载 `scipy` 与 `statsmodels`：

```bash
# 方式一：独立命令行工具；已发布版运行 uv tool install "academic-research-kernel[research]"，本地 3.3.0 检出运行 uv tool install ".[research]" 或基础版 uv tool install .
academic-research-kernel doctor
academic-research-kernel lint-submission ./manuscript/main.tex --venue iclr --phase submission --check-academic-style

# 方式二：零参数 stdio MCP 服务，提供 24 项工具，支持 2024-11-05 至 2026-07-28 协议协商
claude mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp
codex mcp add academic-research-kernel -- uvx --from "academic-research-kernel[research]" academic-research-kernel-mcp

# 方式三：Python 3.3.0 进程内无状态定量重放；在 3.3.0 源码目录通过 --with . 运行，或在已安装 3.3.0 库的虚拟环境中直接调用 python -c
uv run --no-project --with . python -c 'from academic_research_kernel.mcp_server import replay_quantitative; print(replay_quantitative("academic_check_percentage", {"count": 18, "sample_size": 20, "percent": 90.0, "decimals": 1})["outputs"]["consistent"])'
academic-research-kernel research skill --output ./audit-paper
```

`v3.3.0` 在 `v3.2.0` 模块化底座上的三项实质更新详见 [`docs/kernel-architecture.zh-CN.md`](docs/kernel-architecture.zh-CN.md)：
- **宿主受控 SQLite 写事务与失权隔离 `_WriteConnection`**：安装宿主授权回调的连接在 `BEGIN IMMEDIATE` 前执行 `EXPLAIN ROLLBACK` 预检，拦截被屏蔽的必需 `PRAGMA` 读取，将写锁竞争控制在 `10` 秒内最多 `40` 次短等待且不重放业务函数体；若事务中途回滚权限被撤回或保存点清理失败，连接立即进入 `_quarantined` 隔离态阻止错误提交。
- **无状态定量重放 `replay_quantitative` 与流式留一法钩子 `loo_rows`**：四项纯数值审校工具可直接对冻结 JSON 快照执行进程内复算，无需打开 SQLite 数据库或配置 HMAC 密钥；`docs/maintenance/ark-3.3.0/` 同时提供常数内存流式留一法与带工作区校核的宿主参考适配器。
- **账本批量预取与 Python `3.10` 至 `3.15` 版本适配**：`import_ceg_dict` 改用 `_ceg_keyed_rows` 批量主键探测，`import_decision_ledger_dict` 复用纯内置 JSON 子树模式校验，补充 `decision_events(decision_id, seq)` 索引与 `_TitleGroup` 首见位置去重，厘清 `convergence_status` 与 `strict_provenance` 字段语义，并将轮子安装验证扩展至 Python `3.15` 与 Windows 11 ARM。

---

## 二、四组实测证据与可复核收据速览

下表每项实测数字均对应确定性脚本或 `SHA-256` 收据，完整样本分母、复现命令与适用范围详见 [`docs/case-studies.zh-CN.md`](docs/case-studies.zh-CN.md)：

| 实测专题与样本基数 | 核心检出结果与量化观察 | 适用范围与原始收据 |
| :--- | :--- | :--- |
| **`openai/math` AI 数学手稿审计**：`721` 篇 `.tex` 手稿、`373` 个结果族与约 `277` 万行源码 | 随包 `lint-submission` 与 `research prepare` 在 `86.1 s` 内检出 **`141` 篇占 `19.6%` 含 `645` 条未引用悬空书目** `UNCITED_BIBLIOGRAPHY_ENTRY` 与 **`9` 篇含 `342` 处未解标签引用** `UNRESOLVED_REFERENCE`；配套脚本另统计出 **`448` 篇占 `62.1%` 摘要强结论缺定理 `\ref` 锚点**与 **`387` 篇占 `53.7%` 构成的 `593` 条伴随预印本互引边**，且 `lean/formalization.yaml` 主结论独立手稿覆盖 `175/721` 占 `24.3%`，**`46/245`** 份说明标注核心条款 `not included` | 对 `microtype[final]` 保持零误报；`UNCITED_BIBLIOGRAPHY_ENTRY` 统计文末列出但正文未引用的条目，外部 DOI 存在性与撤稿状态由 `verify-work` 核查；外部批跑脚本与第三方手稿语料未打入安装包，详见[案例一](docs/case-studies.zh-CN.md) |
| **四大 AI 顶会七份公开审稿快照 `2025–2027`**：主口径覆盖 `83,364` 篇去重投稿、`81,018` 篇有正分与 `276,114` 条官方正分评审；全镜像去重为 `88,727` 篇 | **`NeurIPS 2026`** 全镜像六个队列共 `9,390` 篇投稿与 `29,480` 条评审；主轨录用队列 `7,897` 篇有分稿篇均 `3.13` 条评审，词数中位数达 **`494` 词**，较 `2025` 年 `389` 词增长 `+27.0%`，全员同分率 **`22.43%`** 高于独立抽样基线 **`17.30%`** 达 `+5.13` 个百分点；立场论文轨按 `1–5` 分 `agreement` 量表单独统计。**`ICLR 2027`** `40,777` 篇有分稿全员同分率为 **`25.92%`** 对基线 **`13.84%`**；`ICLR 2026` 主题词提及率在口头报告组为 **`48.2%`**，桌拒组为 **`63.6%`** | 统计各公开镜像队列的评分分布、多评审同分率与评审文本主题词命中率，见[v2 收据 JSON](https://github.com/xngg1021/academic-research-kernel/blob/main/docs/benchmarks/peer-review-forensics-2025-2027-v2.json) |
| **`30` 例真实撤稿与统计误差回归集**：`16` 例冻结引文撤稿加 `14` 例统计与门禁 | 书目与撤稿轨 **`TP=10, TN=6, FP=0, FN=0`**；统计与门禁轨 **`TP=8, TN=5, FP=1, FN=0`**；合计 **`TP=18, TN=11, FP=1, FN=0`** | 公开披露 `S14` 即 `t(15)=2.3, p=.033` 在一位小数粗舍入点值复算下的唯一已知假阳性，`--offline` 对照 `v3.0.0` 冻结收据逐行校验实质结果，见[收据 JSON](https://github.com/xngg1021/academic-research-kernel/blob/main/docs/benchmarks/real-world-audit-benchmark-v1.json) |
| **`60` 篇外部论文 `120` 条论断四臂消融**：配套外部评测包，由 `gpt-6.2-sol` 执行与 `gpt-6.2-astra` 复核 | 无状态工具组 `Arm-C` 在 `S1` 野生统计层实现零漏放即 **`29/30`**，而旧版硬门禁 `Arm-D` 得 `111/120` 且 `58/60` 完赛，对比自由问答 `116/120` 暴露了 `0.60` 标题词袋阈值碰撞 | 直接推动 `v3.1.0+` 对词项 Jaccard 不低于 `0.85` 的非逐字一致标题返回三值 `"uncheckable"`，硬门禁严格限定于精确数学与哈希不变量，见[案例四](docs/case-studies.zh-CN.md) |

---

## 三、七项工作流技能与任务分流表

自 `3.0.0` 起将旧版按脚本拆分的十四项目录收拢为七项面向具体科研任务的技能：

| 技能目录 | 具体任务与能力范围 | 常用子命令与 MCP 工具 |
| :--- | :--- | :--- |
| [`skills/audit-paper`](skills/audit-paper/SKILL.md) | 核查外部论文的统计结果与复现清单；表格取证另检查分区守恒与存储带宽下界 | `research` 与 `repro-checklist`；`ledger`；`table-forensics`；`academic_recompute_statistics` 与 `academic_table_forensics` |
| [`skills/verify-citations`](skills/verify-citations/SKILL.md) | 双源核对 DOI 与元数据，基于 SQLite 监控撤稿与新文献并定位合法开放获取全文 | `verify-work` 与 `retraction-watch`；`collect-corpus` 与 `locate-oa` |
| [`skills/audit-peer-review`](skills/audit-peer-review/SKILL.md) | 离线统计 OpenReview 公开评审分数、篇幅和同分基线并盘点配套代码仓 | `openreview-audit` 与 `repo-forensics`；`academic_openreview_audit` |
| [`skills/meta-analysis`](skills/meta-analysis/SKILL.md) | 合并多项研究固定与随机效应量，执行亚组检验、加权最小二乘元回归与发表偏倚诊断 | `meta-analyze` 与 `bibliography`；`academic_meta_analyze` |
| [`skills/check-submission`](skills/check-submission/SKILL.md) | 投稿前检查**自有待投稿稿件**：核对多文件 LaTeX 页数规范与双盲匿名残留，校验论断锚点并渲染三线表 | `lint-submission` 与 `sanitize-submission`；`generate-table` 与 `check-venue` |
| [`skills/cross-review`](skills/cross-review/SKILL.md) | 组织多模型独立盲审、错位匿名质询与绑定哈希的少数派保护汇总 | `cross-review` 与 `academic_cross_review` |
| [`skills/compute-math`](skills/compute-math/SKILL.md) | 容错探测处理器与已装科学计算库环境，生成实测基准记录并路由数理计算任务 | `compute-probe` 与 `academic_scfabric_hardware_probe` |

---

## 四、常用端到端工作流与本地验收门禁

示例中的输入路径指向您自己的文件。`sanitize-submission` 只报告身份残留，不会改写投稿文件。`retraction-watch --live` 会发起网络请求。

```bash
# 工作流一：核查外部论文表格守恒，并在事务型 SQLite STRICT + WAL 状态库中追踪撤稿
academic-research-kernel research prepare ./paper.pdf --project ./paper-state
academic-research-kernel table-forensics --input ./table-spec.json
academic-research-kernel retraction-watch --dois "10.1038/nature14539" --state-db ./watch.sqlite3 --live

# 工作流二：扫描自有投稿的身份残留，再检查多文件 LaTeX 与已编译 PDF
academic-research-kernel sanitize-submission ./submission-dir --forbidden-token "Author Name"
academic-research-kernel lint-submission ./submission-dir/main.tex \
  --venue iclr --phase submission --pdf ./submission-dir/main.pdf \
  --ceg ./ceg.json --require-ceg-binding --check-academic-style
```

在开发检出目录可运行完整测试与双隔离环境装包验收门禁：

```bash
uv lock --check
uv run --frozen --extra qa --extra research pytest -q tests
uv build --no-create-gitignore
uv run --frozen --extra qa --no-editable python -m twine check --strict dist/*
uv run --frozen --extra qa --extra research python -m academic_research_kernel.release_gate --package-acceptance --dist dist
```

---

## 五、作者与许可证

作者为 Junfu Shi，笔名 SJF，GitHub 账号 `xngg1021`。本仓库受保护的项目材料在 [LICENSE-APPLICATION.md](LICENSE-APPLICATION.md) 规定范围内适用 **Source Lineage License 1.0**，标识符为 `LicenseRef-Source-Lineage-1.0`；来源谱系与保留上游 MIT 文件的 SHA-256 清单见 [SLL-APPLICATION.json](SLL-APPLICATION.json) 与 [SOURCE-LINEAGE.md](SOURCE-LINEAGE.md)，以及 [LICENSE-HISTORY.md](LICENSE-HISTORY.md) 与 [REPOSITORY-IDENTITY.md](REPOSITORY-IDENTITY.md)。SLL 1.0 允许学术与商业自由使用及修改，同时允许重分发与闭源扩展，前提是保留规定的许可与来源声明；单纯通过 `pip` 或 `uv` 安装并在本地运行或提供网络服务且不对外分发受保护副本时，调用方自有仓库无需开源也无需附加服务署名；若对外分发未修改或修改后的受保护材料，须按 [LICENSE](LICENSE) 第 `3.2` 条与第 `4` 至第 `6` 条表明 SLL 1.0 继续适用于相关上游权利，随附未修改的 [LICENSE](LICENSE) 全文，保留所附相关的版权许可声明与免责声明及来源谱系信息，见 [LICENSE-APPLICATION.md](LICENSE-APPLICATION.md) 与 [SOURCE-LINEAGE.md](SOURCE-LINEAGE.md)，并在分发修改材料时标明已作修改且保留既有的在先修改说明；较大作品的附加条款不得限制或覆盖本许可证就受保护材料授予的权利，分发亦不得歪曲来源谱系或暗示原作者背书与官方地位。本段仅为非规范性导读，[tests/upstream/LICENSE](tests/upstream/LICENSE) 等第三方测试文件继续适用各自原有许可证。
