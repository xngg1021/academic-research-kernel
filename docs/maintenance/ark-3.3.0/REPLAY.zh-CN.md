# 数值复算接口（`v3.3.0`）

`academic_research_kernel.mcp_server.replay_quantitative(name, inputs)` 是宿主直接调用的 Python 函数。调用方无需启动 MCP 服务。函数按现有工具的输入模式校验完整请求，按需载入原数值实现，返回一份新的计算结果。它不打开账本，不签发执行 ID，也不更改原有 MCP 工具。

| 工具名 | 原有别名 | 输入来源 |
|---|---|---|
| `academic_recompute_statistics` | `academic_recompute_stat` 或 `verify_statistical_consistency` | 完整统计请求，保留报告值字面量和比较符 |
| `academic_check_percentage` | 无 | 完整百分比请求，含原分母及精度参数 |
| `academic_table_forensics` | 无 | 原始表格与校验参数 |
| `academic_meta_analyze` | `run_meta_analysis` | 原始 `studies` 列表，保留顺序及分组信息 |

下面的例子用两项研究的方差倒数加权，手算固定效应为 0.15。宿主负责 JSON 的保存和传输。

```pycon
>>> import json, math
>>> from academic_research_kernel.mcp_server import replay_quantitative
>>> studies = [{"yi": 0.1, "vi": 0.01}, {"yi": 0.3, "vi": 0.03}]
>>> first = replay_quantitative("run_meta_analysis", {"studies": studies})
>>> math.isclose(first["outputs"]["fixed_effect"]["estimate"], 0.15, abs_tol=1e-14, rel_tol=0)
True
>>> saved = json.loads(json.dumps(first, allow_nan=False))
>>> again = replay_quantitative(saved["tool_name"], saved["inputs"])
>>> def canonical(value):
...     return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))
>>> canonical(again) == canonical(saved)
True
>>> saved["outputs"]["fixed_effect"]["df"] = True
>>> canonical(again) == canonical(saved)
False

```

返回字段是规范工具名 `tool_name`、当前运行包的 `kernel_version`、输入快照 `inputs` 和本次计算的 `outputs`。`kernel_version` 不标识具体构建。复现实验还要固定包摘要和数值库版本。旧版元分析响应没有保存完整原题，无法单凭旧响应恢复 `studies`。

宿主核验历史执行时，先以原库和正确的认证密钥调用 `ResearchStateDB.get_kernel_execution(execution_id)`。记录存在且认证通过后，宿主应将工具名和完整输入与独立留存的请求逐项核对，再从记录的 `inputs` 复算并对照 `outputs`。返回值内层的局部 `inputs` 不能替代原请求。比较 JSON 时要区分布尔量和数字；跨平台浮点容差需事先指定。`partial_failure` 必须保留，缺少布尔判定时不得当作通过。

接口拒绝包含顶层 `db_path` 的请求。其他工具不能通过此入口调用。外部 JSON 的输入和输出可以同时被替换，复算相符只说明数值可重现。新结果没有历史来源权限。宿主若需认证执行，仍须走原有受支持的登记路径。
