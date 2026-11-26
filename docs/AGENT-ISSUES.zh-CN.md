# Agent 学习与项目问题台账

这份文件记录两类东西：

1. 在 agent / harness 相关学习过程中，**读代码或读协议时发现的、本项目可能有问题的地方**；
2. 在追问中暴露出来的**理解偏差与设计假设**，如果它对应代码里的一个具体缺口，也记在这里。

它不是 bug 修复日志，也不是路线图。它只回答四个问题：**哪里有问题、凭什么说有问题、影响是什么、怎么验证修好了。**

- 建立日期：2026-11-23
- 代码基线：commit `9cba0b2`
- 配套讲义：[docs/tutorials/TOOL-CALLING.zh-CN.md](tutorials/TOOL-CALLING.zh-CN.md)
- 状态：39 条均经独立审计（`docs/AUDIT-AGENT-ISSUES.md`，2026-11-26）；2026-11-26 起已实施第一批 fix-now（I-22、I-16、I-34 已修；I-01 只加了观测，见各条「修复」字段）
- 审计后基线：12 条成立、21 条部分成立、1 条不成立、5 条设计取舍；严重度升级 1 条、降级 24 条、维持 14 条
- **给修复者**：先读「修复顺序与兼容性」，再动代码。改动前请确认是否会改变 `runtime_fingerprint` / 报告口径

## 怎么追加新条目

后续每次学习（agent 循环、上下文、MCP、沙箱、评测、训练接口等）发现问题时，按下面顺序做：

1. 先在本文件末尾按模板新增一条，编号从 **`I-40`** 起顺延，不要插入或复用旧编号。
2. 同时在「索引」表加一行。
3. 写清**证据**：`文件:行号` 或官方文档链接。行号会漂移，所以必须同时写函数名。
4. 写清**验证方式**：最好是一条可以失败、可以变绿的测试；其次是可复现的命令或轨迹。
5. 如果只是怀疑、还没证实，状态写 `needs-verification`，并在「待确认」一节登记。
6. 修好之后**不要删条目**：把状态改成 `fixed`，补一行「修复方式 + 验证证据」。
7. 如果结论是“这不是问题”，状态写 `not-an-issue`，在「已核实但不是问题」里保留理由，避免下次重复排查。

模板：

```markdown
### I-XX 一句话标题

- 严重度：P0 / P1 / P2 / P3
- 状态：open / needs-verification / fixed / not-an-issue / accepted-risk
- 首次记录：YYYY-MM-DD
- 来源：哪次学习 / 哪份讲义 / 哪次对话
- 审计结论（YYYY-MM-DD）：成立 / 部分成立 / 不成立 / 设计取舍（严重度 → Px）
- 处置：`fix-now` / `fix-scheduled` / `accept` / `needs-evidence` / `drop` — 一句话依据
- 涉及：`文件`（函数名）

**现象**

**证据**

**影响**

**建议修法（未实施）**

**验证方式**

**边界**
```

## 严重度与状态

| 级别 | 含义 |
|---|---|
| P0 | 会让运行结果失真或破坏工作区，或让安全边界名不副实 |
| P1 | 会让模型恢复能力、重试正确性、成本控制明显变差 |
| P2 | 指标失真、可观测性不足、实验解释受限 |
| P3 | 语义/文档层面的不准确，短期不影响结果 |

| 状态 | 含义 |
|---|---|
| `open` | 已核实，未修 |
| `needs-verification` | 有证据但依赖外部行为，尚未证实 |
| `fixed` | 已修，附验证证据 |
| `not-an-issue` | 核实后不是问题，附理由 |
| `accepted-risk` | 已知取舍，明确接受 |

## 索引

| ID | 标题 | 严重度 | 一致结论 | 处置 | 组 |
|---|---|---|---|---|---|
| I-01 | 截断/拒绝可能被当作成功，且会执行被截断的工具调用 | P1 | 部分成立 | fix-now | G7 |
| I-02 | 可选整型字段不接受 `null`，一个 `null` 会让整批调用失败 | P3 | 部分成立 | accept | — |
| I-03 | 未启用 strict，且多数 schema 不满足 strict 兼容条件 | P2 | 部分成立 | fix-scheduled | — |
| I-04 | `edit_file` / `search_replace` 标成幂等写，实际不幂等 | P3 | 部分成立 | accept | G6 |
| I-05 | 重试缺 `Retry-After`、jitter 与 402/billing 分类 | P3 | 部分成立 | accept | — |
| I-06 | 工具错误消息没有结构化 `code/retryable/hint` | P2 | 成立 | fix-scheduled | **G1（规范）** |
| I-07 | 批次全有或全无，一个坏调用拖累只读兄弟 | P3 | 设计取舍 | accept | — |
| I-08 | 提示要求只读并行，运行时实际串行 | P3 | 成立 | accept | — |
| I-09 | `tool_choice` 硬编码 `auto`，无法强制/禁用工具 | P3 | 设计取舍 | accept | — |
| I-10 | `run_command` 不受 `Sandbox` 约束，命令策略只是字符串匹配 | P2 | 部分成立 | accept | — |
| I-11 | `docker_linux` 下 `Sandbox` 与 `policy.sandbox` 配置静默失效 | P3 | 部分成立 | accept | — |
| I-12 | MCP 接入前必须处理的九项检查 | — | 不成立 | drop | — |
| I-13 | 可观测性缺 `finish_reason` / `request_id` / `error_code` | P3 | 部分成立 | fix-scheduled | G7 |
| I-14 | 重复干预只有提醒，没有硬停止与无进展检测 | P2 | 部分成立 | needs-evidence | — |
| I-15 | `policy_blocks` 双计与漏计 | P2 | 成立 | fix-scheduled | G1 |
| I-16 | `tool_failures` 与 `total_tool_invocations` 口径不一致 | P2 | 成立 | fix-now | — |
| I-17 | 流式聚合在缺 `finish_reason` 时伪造 `"stop"` | P3 | 成立 | fix-scheduled | G7 |
| I-18 | `subagent_task` 标 `READ_ONLY`，但会消耗模型预算与延迟 | P3 | 设计取舍 | accept | — |
| I-19 | 同名 `masking` 在两套钩子下语义不同（`read_file` 是否保留） | P3 | 部分成立 | accept | **G2（规范）** |
| I-20 | 摘要失败/预算耗尽的终止语义不一致，失败会消耗唯一额度 | P3 | 部分成立 | accept | — |
| I-21 | `remaining model calls` 注入不计入准入估算与 `view_hash` | P3 | 成立 | accept | — |
| I-22 | 会话日志 append 为 O(n²)：每次全量读事件并展开 artifact | P1 | 成立 | fix-now | — |
| I-23 | 默认 compact 触发口径与准入口径不一致 | P3 | 部分成立 | accept | — |
| I-24 | 遮蔽边界逐轮移动，导致前缀缓存持续失效 | P3 | 部分成立 | needs-evidence | **G3（规范）** |
| I-25 | 每轮 `deepcopy` 整个历史 | P3 | 部分成立 | accept | — |
| I-26 | 保护规则是散点集合，遮蔽不构成连续前缀 | P3 | 设计取舍 | accept | G3 |
| I-27 | 旧装配路径的窗口上限与准入口径退化 | P3 | 部分成立 | accept | G2 |
| I-28 | 采集与观察两层都只保留头部，大输出的失败详情全丢 | P3 | 部分成立 | needs-evidence | **G4（规范）** |
| I-29 | `edit_file` 与 `search_replace` 对多处匹配处理相反 | P2 | 成立 | fix-scheduled | **G6（规范）** |
| I-30 | Docker 下文件工具的语义错误全部塌陷成 `nonzero_exit` | P2 | 部分成立 | fix-scheduled | G1 |
| I-31 | `ContainerFileTool` 用前缀切片截断，丢掉尾部 meta | P3 | 成立 | fix-scheduled | G4 |
| I-32 | 截断后没把原件位置告诉模型，且 artifact 两种模式下都不可达 | P3 | 部分成立 | needs-evidence | — |
| I-33 | Docker 下 `path denied` 变成 `nonzero_exit`，`policy_blocks` 完全漏计 | P2 | 部分成立 | fix-scheduled | G1 |
| I-34 | `reap_on_timeout` 默认 False 且无配置开启：超时后进程不被回收 | P1 | 成立 | fix-now | — |
| I-35 | 判分 receipt 在容器 `/tmp` 可写，候选代码可覆盖伪造 | P1 | 部分成立 | fix-scheduled | G5 |
| I-36 | rebench 判分路径只“标记”配置改动，不拒绝 | P2 | 成立 | fix-scheduled | **G5（规范）** |
| I-37 | `bridge` 网络无域名策略，但 capability 仍声明 `network_control=true` | P3 | 设计取舍 | accept | — |
| I-38 | `DockerExecutionBackend` 记录 `image_id` 但未与 pin 的 digest 断言 | P3 | 部分成立 | accept | — |
| I-39 | manifest 未记录内核版本与 Docker daemon 版本 | P3 | 成立 | fix-scheduled | — |

# 修复顺序与兼容性

> 依据：`docs/AUDIT-AGENT-ISSUES.md`（2026-11-26，独立审计，已用 Docker 实测 I-34/I-35，已复核 fix15 的 180 个会话）。
> 本节是给修复者的执行清单。**动代码前先确认下面「兼容性」一栏**。

## 处置分布

| 处置 | 条数 | 编号 |
|---|---|---|
| `fix-now` | 4 | I-01, I-16, I-22, I-34 |
| `fix-scheduled` | 12 | I-03, I-06, I-13, I-15, I-17, I-29, I-30, I-31, I-33, I-35, I-36, I-39 |
| `needs-evidence` | 4 | I-14, I-24, I-28, I-32 |
| `accept` | 18 | 其余（含 5 条设计取舍） |
| `drop` | 1 | I-12（移入设计文档） |

\* `I-35` 的严重度按用途分档：只作评测时 P2，作为 RL 奖励时 P1。

## 第一批：现在改（不影响历史结论）

| 顺序 | ID | 改什么 | 最小修法 | 兼容性 |
|---|---|---|---|---|
| 1 | **I-22** | `RunSession.append` 每次全量 `refresh` | `append` 对新事件增量 `reduce`；全量 `refresh` 只在打开/恢复/导出时做 | 事件内容、判定、循环行为都不变。**只有 `timing.session_record_seconds` 会大幅下降**，旧报告的耗时不能与新跑直接比 |
| 2 | **I-16** | 校验失败计入 `tool_failures` 却不计入 `total_tool_invocations` | 新增 `tool_validation_failures` 计数，报告同时列 invocations / executed / blocked / failed | 只加字段，不改旧口径 |
| 3 | **I-34** | 超时后容器内进程不回收 | rebench 配置加 `policy.command.docker_reap_on_timeout: true`（`_reap_exec` 已有实现） | **改变 `capabilities` → 改变 `runtime_fingerprint` → 旧 session 不能 resume**；新跑与旧跑的配置 hash 不同。报告需注明"本批起启用 reap" |
| 4 | **I-01** | 非 strict 配置下 `finish_reason=length` 仍走成功分支 | 把 `RetryPolicy.execute` 里 `finish_reason not in ('stop','tool_calls')` 的检查从 `if strict` 拆出；或在 `_run_loop` 进入 ACTING 前加同一判断 | 见下方「I-01 的兼容性」 |

> **实施状态（2026-11-26）**：1–3 已修（I-34 以新增 `*_reap.yaml` 变体落地，历史配置未改）；4 只完成观测（I-13 部分、I-17），拦截未改。详见各条「修复」字段。
>
> **第二批（2026-11-26）**：I-39 已修；I-14 只测量（见 `docs/analysis/I14-REPEAT-CALLS.zh-CN.md`）；G1（I-06/I-15/I-30/I-33）已修。G5（I-35/I-36）、G6（I-29/I-04）暂缓，未动。口径断代两处：session 记录耗时（I-22）与 failure classification v2（G1），新批次报告须注明。

### I-01 的兼容性（唯一可能动到历史结论的一条）

- **不受影响**：`fix13*`、`fix14*`、`fix15*`、`unleash*`、`p4-*`——都已 `stop_on_unknown_usage: true`，逻辑等价。
- **受影响**：`b0-v1/v2`（a5-main、a6-retry 用的就是它）、`cr2*`、`cr2e*`、`sprint*`、`baseline`、`hardened`、`plan_act*`、`docker`、`deepseek`。
- **方向**：只会让成功率下降或不变（原本被当成功的截断变成失败），不会上升。
- **已核对的现有数据**（`runs/` 的 `stop_reason` 分布）：
  - `sprint4-b0-v2`（43）：completed 30、max_model_calls 12、StoreError 1
  - `cr2e`（24）：max_model_calls 20、completed 4
  - `a5-main`（399）：completed 281、max_model_calls 109、cleanup_failed 2、candidate_snapshot_failed 5、**model_parse_error 2**
  - `sprint3-b0`（42）：completed 28、max_model_calls 14
  - 没有 `response_incomplete`（非 strict 无此终止码）；`a5-main` 的 2 次 `model_parse_error` 是截断最可能的表现，已被 parse 检查挡住，**改拦截不会改变这些运行的判定**。
- **建议**：先做 I-13/I-17（补 `finish_reason` 观测，允许 None），跑一轮看非 strict 线有多少 `length`，再决定改不改。不要在跑中的对比里直接改。
- **修法细节**：DeepSeek 有私有取值 `insufficient_system_resource`、`aborted`，严格拦截会把它们当作不完整——这是对的。原文"I-01 边界"里"未知值宽容"那句要同步改掉。

## 第二批：同一根因，一起改

改动顺序建议按依赖排：

| 组 | 规范条目 | 成员 | 为什么必须一起改 | 前置 |
|---|---|---|---|---|
| **G1 结构化错误码** | I-06 | I-15, I-30, I-33 | 容器内业务错误塌陷成 `nonzero_exit` 是根因；`policy_blocks` 的双计（字符串匹配）和漏计（Docker 下恒 0）、失败分布只有一类，都是它的下游症状 | 先定一套 host/container 共用的语义码（`path_denied` / `not_found` / `search_not_found` / `search_not_unique` / `file_too_large` / `dir_entry_limit` / `decode_error`） |
| **G7 finish_reason 链路** | I-01 | I-13, I-17 | 观测（I-13）、伪造（I-17）、拦截（I-01）是同一条链路上的三个点，分开改会互相矛盾 | 无 |
| **G4 截断保留头尾** | I-28 | I-31 | 两层都要改：`collector` 的 64 KiB 采集 + `command.py` 的 16,000 字符截断；只改一层无效 | 写一个共用的 `truncate_preserving_trailer(head_tail=True)` |
| **G6 编辑工具语义** | I-29 | I-04 | 参数名混用是实测最高频的 schema 失败（35 次 / 653 次调用 = 5.4%），统一语义后再讨论 `side_effect` 标注 | 改工具集属实验变量，**必须单独成组**，不能插进进行中的对比 |
| **G5 判分防作弊** | I-36 | I-35 | 两条是同一个可信性问题的两面；而且 I-35 的"覆盖 receipt"路径会被 I-36 的 `conftest.py` 路径取代（更容易） | 先确认判分结果是否要作为 RL 奖励 |
| **G2 旧装配路径** | I-19 | I-27 | 同一个 `isinstance(WindowPolicyHooks)` 分支同时控制 `preserve_tools`、窗口上限、准入口径 | 无（但优先级低，见兼容性） |
| **G3 遮蔽水位线** | I-24 | I-26 | I-26 只是 I-24 修法的实现约束 | 需要先做离线模拟，见 I-24 |

## 第三批：低风险补充

| ID | 修法 | 兼容性 |
|---|---|---|
| I-39 | `start()` 后记 `docker version` 与容器内 `uname -r`，写进 `capabilities` | 会改变 `capabilities` → 若同时进 `runtime_fingerprint`，旧 session 不能 resume。**建议只进 manifest，不进指纹** |
| I-29 | 统一两个编辑工具的参数名，或删掉一个 | 实验变量，单独成组 |
| I-03 | 加 `llm.strict_tools` 开关 + 启动兼容性检查 | 开 strict 需要 `/beta` 端点且同请求全部 function 都开；`run_command` 会让整组开不了 |
| I-36 | `CONFIG_NAMES` 命中即 `solved=False`，或要求任务元数据显式声明 | 会改变 rebench 的判定口径。**需先统计 gold patch 里有多少任务改 `setup.py`/`pyproject.toml`**，否则误伤 |

## 明确不改（不要动）

| ID | 理由 |
|---|---|
| I-02 | "模型经常写 null"在 18,545 个参数里没有证据。改成 nullable 反而会让 schema 更复杂 |
| I-04 | 没有消费方区分幂等性；改标注会动指纹、破坏 resume。加注释即可 |
| I-05 | 付费配置不重试，jitter/Retry-After 用不上；`status_code` 已记录 |
| I-07 | 全有或全无在"被拦的都是写操作"时是正确行为 |
| I-08 / I-09 | 功能缺口，属实验变量 |
| I-10 / I-11 | 付费实验 100% 走 `docker_linux`；只需文档 + 启动告警 |
| I-18 / I-26 / I-37 / I-38 | 可达性为 0 或接近 0；I-38 的 digest 引用本身内容寻址 |
| I-19 / I-27 | 只有 `context_compact*.yaml` 两个 `legacy_host` 配置可达，且都没设 `max_tokens` |
| I-20 | 没有配置启用 `summary_provider: llm` |
| I-21 | rebench 全部 `hide_remaining_calls: true` |
| I-25 | 0.96 ms/次，比 I-22 小两三个数量级，已转 `not-an-issue` |

## 审计对台账的修正记录

| 条目 | 原文 | 修正 |
|---|---|---|
| I-30 | `run_command` 的 `nonzero_exit` 392 次 | **382** 次（382 + 11 = 393 = 失败总数） |
| I-30 | fix15 "没有任何 `schema` / `batch_blocked`" | 实际有 **35 次 `schema` + 2 次 `batch_blocked`**，只出现在 `state.saved`，不产生 `tool.result` |
| I-28 | 修法"局限在 collector/base，不需要动 loop/window" | **漏了 `command.py`**：16,000 字符截断也是 `body[:keep]`，只改采集层无效 |
| I-35 | 负面测试"在 `pytest_sessionfinish` 覆盖 receipt" | **会得出假阴性**：runner 在 `pytest.main` 返回后才写 receipt。应改 `sys.modules['__main__'].receipt` 或留后台进程 |
| I-24 | 价差"未命中是命中的 50 倍" | 只适用 `deepseek-flash`；`v4-pro` 是 30 倍 |
| I-23 | "仍用默认 trigger 的只有两个配置" | 清单错：cr2*/b0*/unleash-a/p4-sphinx 也用默认 trigger，但它们没设阈值，所以不受影响 |
| I-24 | "当前最大的可优化成本项" | 在当前 rebench 配置下遮蔽**从未触发**（阈值 880k、峰值 550k、命中率 98%），该说法只对无阈值旧配置成立 |

## 审计不确定的地方（修之前要知道）

- 数据结论全部来自 fix15（DeepSeek flash + docker_linux + rebench 任务集）。换模型或任务集后，null 参数、截断、多调用批次的频率都可能不同。
- I-22 的 56% 含 SQLite 提交与 artifact 写入，**没有拆出 `refresh` 单独占多少**。改之前建议先做一次计时拆分。
- I-24 的"遮蔽从未触发"依据是 546 个内联事件抽查 + 峰值小于阈值的推理，**全量扫描没跑完**。
- I-34 的实测是直接杀 docker CLI，没有走 `_reap_cli` 代码路径。
- I-35 的进程内篡改路径是读代码推出来的，**没有实际构造伪造用例**。
- I-01 的 refusal 分支、I-05 的 Retry-After 需要真实请求才能证实。

---

# 问题详情

## I-01 截断/拒绝可能被当作成功，且会执行被截断的工具调用

- 严重度：P1
- 状态：open
- 首次记录：2026-11-23
- 来源：讲义 5.4；子会话 7.1
- 审计结论（2026-11-26）：部分成立（严重度 → P1）
- 处置：`fix-now` — 严格模式已有 PaidCallStopped 拦截；暴露面是非 strict 配置（b0-v2 / cr2* / sprint* / baseline / hardened）
- 修复（2026-11-26）：只做了观测（见 I-13/I-17），**拦截逻辑未改**：`RetryPolicy` strict 检查与 loop 成功分支不变。下一步按「I-01 的兼容性」：先用新字段统计非 strict 线的 `length` 次数，再决定是否改拦截
- 涉及：`src/runtime/loop.py`（`_run_loop`）、`src/llm/client.py`（`_parse_response`）

**现象**

`_run_loop` 判断“没有 tool_calls”就进入成功分支；`_parse_response` 不读取 `refusal`，也不把 `finish_reason` 纳入成功判定。

**证据**

```python
# src/runtime/loop.py:911
# ---- 无 tool_calls：视为最终自然语言答案 ----
if not response.has_tool_calls:
    ...
    state.transition(LoopPhase.DONE)
    ...
    return self._result(task_id=task_id, success=True, final_answer=response.text, ...)
```

```python
# src/llm/client.py:665-670
text = message.get("content") or None
reasoning = message.get("reasoning_content")
reasoning = reasoning if isinstance(reasoning, str) else None
```

`LLMResponse` 没有 `refusal` 字段；`content` 如果是数组（text + refusal 混合），`text` 会被赋成 list。

**影响**

- `finish_reason="length"` 且无 tool_calls → `success=True`，答案实际被截断。
- `finish_reason="content_filter"` 且无 tool_calls → `success=True`，`final_answer` 可能为 `None`。
- OpenAI 的 `message.refusal` 或 content refusal part → 完全未读，被当成“空答案但成功”。
- `finish_reason="length"` 且 tool_calls 非空 → 继续执行。参数若是“合法 JSON 但语义被截短”（典型是 `write_file` 的 content），会写入半个文件。
- 所有依赖 `success` 的评测指标都会被污染。

**建议修法（未实施）**

在 `if not response.has_tool_calls` 之前加一个 gate，顺序必须是“先判断响应完整性，再决定执行”：

1. `LLMResponse` 增加 `refusal: str | None`，并在 `_parse_response` 读取 `message.refusal` 与 content 里的 refusal part。
2. `content` 为数组时提取 text parts，不要把 list 赋给 `text`。
3. `finish_reason in ("length", "content_filter")` → 失败终止，`termination_kind` 记录原值，**不执行任何 tool call**。
4. `refusal` 非空 → 失败终止，记录 category（如果有）。
5. `finish_reason == "tool_calls"` 但没有 tool_calls → 协议错误失败。
6. 可选：`length` 时允许“提高 max_tokens 重试一次”，前提是这次没有任何副作用。

**验证方式**

用 `httpx.MockTransport` 构造四类响应，断言 `success=False`、`total_tool_invocations==0`、`termination_kind` 正确：

- `finish_reason="length"`，无 tool_calls；
- `finish_reason="length"`，带一个 `write_file` call；
- `finish_reason="content_filter"`；
- assistant message 带 `refusal`。

**边界**

不同 OpenAI 兼容 provider 对 `refusal` 的支持不一致。gate 要对未知 `finish_reason` 保持宽容（未知值不当作失败），不能把 provider 的私有值一律判错。

---

## I-02 可选整型字段不接受 `null`，一个 `null` 会让整批调用失败

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：子会话 7.2
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — fix15 的 18,545 个参数里 0 个 null，前提无证据
- 涉及：`src/tools/files.py`（`ReadFileTool.parameters`）、`src/tools/validation.py`（`validate_against_schema`、`validate_tool_call_batch`）

**现象**

`read_file` 的 `offset` / `limit` 是 `"type": "integer"` 且不在 `required`。模型在“不填可选参数”时经常显式写 `"offset": null`，标准 JSON Schema 判定为非法。

**证据**

```python
# src/tools/files.py:50-69
"properties": {
    "path": {"type": "string", ...},
    "offset": {"type": "integer", ...},
    "limit": {"type": "integer", ...},
},
"required": ["path"],
"additionalProperties": False,
```

```python
# src/tools/validation.py:182
validator = Draft202012Validator(schema)
```

```python
# src/tools/validation.py:342-349
if failures:
    return BatchValidationResult(ok=False, validated=[], failures=failures, ...)
```

`BatchValidationResult.ok=False` 时，loop 不执行任何调用，兄弟调用全部标 `batch_blocked`。

**影响**

一条 `read_file("a.py", offset=null)` 会让同批所有合法调用全部失败。模型收到大量 `batch_blocked`，恢复路径变长，步数和费用上升；实验里表现为“工具失败率”升高，但根因是 schema 写法和模型习惯的冲突。

**建议修法（未实施）**

两条可以同时做：

1. schema 改成 strict 兼容形态：`"type": ["integer","null"]` + 放进 `required`。工具实现无需改：`read_file` 用 `isinstance(x, int)` 判断，`None` 与缺失同分支（`src/tools/files.py:119-130`）。
2. 在 `validate_against_schema` 之前做一次规范化：把值为 `null` 的可选字段删掉（或转成缺失），再校验。这样即使 schema 没改，也不会因为 `null` 整批失败。

注意 `enum` + `null` 的本地校验冲突：标准 JSON Schema 的 `enum` 是精确匹配，若字段同时有 `enum` 和可空，本地 schema 需要显式把 `null` 写进 `enum`。`read_file` 不涉及，未来加 enum 时要注意。

**验证方式**

- 单测：`arguments={"path":"a.py","offset":None}` → 校验通过，工具执行成功。
- 批次测试：两个 `read_file`，其中一个带 `offset=null` → 两个都执行（或至少各自返回自己的结果），**不出现** `batch_blocked`。

**边界**

如果选择“规范化 null→缺失”，必须在调用记录里保留原始参数，否则会掩盖模型的错误习惯，影响后续分析。

---

## I-03 未启用 strict，且多数 schema 不满足 strict 兼容条件

- 严重度：P2
- 状态：open
- 首次记录：2026-11-23
- 来源：子会话 7.1/7.2
- 审计结论（2026-11-26）：部分成立（严重度 → P2）
- 处置：`fix-scheduled` — DeepSeek 支持 strict 但需 /beta，且同一请求所有 function 都要开；收益上限约 0.38% 调用
- 涉及：`src/tools/base.py`（`Tool.to_schema`）、各工具 `parameters`、`src/llm/client.py`（`build_payload`）

**现象**

没有任何工具带 `strict: true`；配置里也没有开关。部分 schema 即使加 `strict: true` 也会被 OpenAI Chat Completions 拒绝，因为不满足“所有 properties 都在 required 里”。

**证据**

strict 不兼容的工具（按当前 schema）：

| 工具 | 问题 |
|---|---|
| `read_file` | `offset` / `limit` 可选（`src/tools/files.py:50-69`） |
| `search_code` | `path` / `glob` / `max_results` 可选（`src/tools/search.py:88-96`） |
| `run_command` | `command` / `argv` 都不可选，但都不在 required（`src/tools/command.py:32-46`） |

`to_schema()` 只输出 name/description/parameters，没有 `strict` 字段（`src/tools/base.py:129-138`）。

**影响**

- 参数类型与必填性完全依赖模型自觉 + 本地校验；类型错误（`"2"` 而非 `2`）、漏字段、多字段都会发生。
- 无法享受 strict 带来的“少写校验、少写提示词、refusal 可检测”等好处。
- 这是当前 `run_command` 双可选设计的直接后果：strict 无法表达“二选一”。

**建议修法（未实施）**

1. 增加配置 `llm.strict_tools: bool`，默认关闭，实验时按 provider 能力开启。
2. 开启前先做兼容性检查：遍历所有 enabled 工具，若 schema 不满足 strict 条件，启动时明确报错（而不是运行到一半被 API 拒绝）。
3. 对 `read_file` / `search_code` 按 I-02 的方式改造。
4. `run_command` 不建议强行 strict：`command` 与 `argv` 的二选一是业务约束，strict 表达不了；保持非 strict + `validate_run_command_constraint` 更清晰。
5. 如果接 Responses，注意它会尝试自动规范化；仍应在本地做同样的兼容性检查，避免“以为开了 strict，其实被降级”。

**验证方式**

- 加一个离线测试：对每个 enabled 工具，用“所有 properties 都 required + additionalProperties false”检查，列出不兼容项；开启 strict 时该列表必须为空，否则启动失败。
- 用 mock 返回 `strict: false`（如果 provider 提供）时，记录告警。

**边界**

DeepSeek 等兼容端点是否支持 `strict` 未知（见「待确认」）。在确认前，不要把“开启 strict”当成默认建议，也不要在报告里声称 strict 已生效。

---

## I-04 `edit_file` / `search_replace` 标成幂等写，实际不幂等

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：讲义 3.4、8.8
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — 没有任何消费方区分幂等/非幂等；改标注会动 runtime_fingerprint 破坏 resume
- 涉及：`src/tools/edit.py`、`src/tools/patch.py`、`src/runtime/session.py`（`prepare_tool`）、`src/runtime/recovery.py`（`reconcile_file`）

**现象**

两个工具都声明 `SideEffectClass.IDEMPOTENT_WRITE`，但重复执行结果不同。

**证据**

```python
# src/tools/edit.py:18
side_effect = SideEffectClass.IDEMPOTENT_WRITE
```

```python
# src/tools/patch.py:17
side_effect = SideEffectClass.IDEMPOTENT_WRITE
```

`edit_file` 替换第一个匹配；`search_replace` 要求唯一匹配。两者都没有 before/after 证明。

只有 `write_file` 有 `replacement_proof`（`src/runtime/session.py:302-323`），`reconcile_file` 也只认这种证明（`src/runtime/recovery.py:230-239`）。

**影响**

- 当前恢复逻辑对这些操作给 `outcome_unknown` 且不重放，**行为是安全的**。
- 但 `side_effect` 是给未来的重试、并行、熔断、幂等键策略看的。标错会让后续策略做出错误判断（例如“幂等写可以安全重试”）。
- 语义上也不准确，容易在文档和面试中讲错。
- 与 I-29 共同作用：`edit_file` 不仅不幂等，还会在多处匹配时静默改第一处；两个问题叠加，使它既不能安全重试，也不能保证改对位置。

**建议修法（未实施）**

二选一：

1. 改为 `SideEffectClass.NON_IDEMPOTENT`，让所有依赖该字段的策略保守处理。
2. 实现 compare-and-swap：执行前记录 before hash，执行时校验 hash 未变，执行后记录 after hash；恢复时用 before/after 对账。这套逻辑可以直接复用 `write_file` 的 `replacement_proof`。

短期建议先做 1，成本低且不会引入新的恢复分支。

**验证方式**

- 单测：连续两次调用 `edit_file` 同一参数，断言第二次结果与第一次不同（证明不幂等），并把该测试作为“为什么标 NON_IDEMPOTENT”的证据。
- 若做了方案 2：模拟崩溃窗口（intent 后、副作用后、result 前），断言恢复结果是 `succeeded` 或 `outcome_unknown`，且不会重复修改。

**边界**

`search_replace` 在 replace 不含 search 时，第二次会“找不到”，看起来像“无副作用”；但这是失败，不是幂等成功，仍不能当幂等。

---

## I-05 重试缺 `Retry-After`、jitter 与 402/billing 分类

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：讲义 5.3
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — 严格模式不重试；DeepSeek 未提 Retry-After；status_code 已记录
- 涉及：`src/runtime/retry.py`（`should_retry`、`execute`）、`src/llm/client.py`（`chat` / `stream_chat`）

**现象**

退避是固定 `1s * 2^n`，没有 jitter；不读取响应头 `Retry-After`；402 只因为“不是 429 且 <500”而被归为不重试，没有显式分类与告警。

**证据**

```python
# src/runtime/retry.py:96-118
if error.kind == LLMErrorKind.HTTP:
    if "http" not in self.config.retry_on:
        return False
    code = error.status_code
    if code is None:
        return True
    if code == 429 or code >= 500:
        return True
    return False
```

```python
# src/runtime/retry.py:267-270
delay = self.config.backoff_base_seconds * (
    self.config.backoff_factor ** attempt
)
```

全仓库没有 `retry-after` 的解析（已 grep 确认）。

**影响**

- 429 / 503 时可能与服务端建议的等待时间冲突：等太短会继续撞墙，等太长会浪费 deadline。
- 并发进程同时重试会同步化，形成 thundering herd。
- 402 / billing / quota 没有明确标记，事后无法区分“模型错误”和“账务停止”。

**建议修法（未实施）**

1. `LLMClient` 在捕获 `HTTPStatusError` 时解析 `Retry-After`（秒数或 HTTP-date），放进 `LLMError` 的可选字段。
2. `RetryPolicy` 计算 `delay = min(cap, base * factor**attempt)`，再用 full jitter：`delay = random.uniform(0, delay)`；若有 `retry_after`，取 `max(delay, retry_after)`；最后 `min(delay, deadline_remaining)`。
3. 显式分类：402 / `insufficient_quota` / `billing` 相关 429 → 不重试，记录 `billing_stop_reason` 或等价字段。
4. 409 → 先对账再决定，不直接重试。

**验证方式**

- mock 一个 429 带 `Retry-After: 7`，断言实际等待 ≥7s（可注入 fake sleep，不要真睡）。
- mock 一个 503 无 header，断言等待在 `[0, base*2^n]` 内且有随机性。
- mock 402，断言不重试且终止原因可区分。

**边界**

`Retry-After` 可能是 HTTP-date 而不是秒数；解析失败时要退化为指数退避，不能抛异常。某些代理会剥离该头，不能假设它一定存在。

---

## I-06 工具错误消息没有结构化 `code/retryable/hint`

- 严重度：P2
- 状态：fixed
- 首次记录：2026-11-23
- 来源：讲义 4.4
- 审计结论（2026-11-26）：成立（严重度 → P2）
- 处置：`fix-scheduled` — G1 的规范条目（结构化错误码）
- 修复（2026-11-26）：G1 同组已修（I-06 / I-15 / I-30 / I-33 一次完成）。新增 `src/tools/error_codes.py`：host 与 container 共用一套语义码 （`path_denied` / `not_found` / `not_a_directory` / `is_a_directory` / `file_too_large` / `dir_entry_limit` / `search_not_found` / `search_not_unique` / `decode_error` / `permission_denied` / `policy_block`）。`ToolResult.__post_init__` 对结构化码给 `error` 加一次稳定前缀 `code=<error_kind>; `，模型可见为 `Error: code=path_denied; Path denied by sandbox: ...`；原始 stdout/stderr 保留、顺序不变。`retryable` / `hint` 未做（建议修法里的可选字段）。host 与 container 的消息正文仍不同，只对齐了码与前缀。**口径：failure classification v2，与 fix15 断代**——`error_kind` 取值集合与 `policy_blocks` 计数都变了，失败分布不可跨批直接比较
- 涉及：`src/tools/base.py`（`ToolResult.to_message`）、各工具的错误构造

**现象**

失败结果只有 `Error: <自由文本>`。模型无法稳定判断“这是可重试的瞬时错误，还是应该换方案”；日志也无法按错误码聚合。

**证据**

```python
# src/tools/base.py:83-105
if self.error:
    parts.append(f"Error: {self.error}")
elif self.status is not None:
    parts.append(f"Error: status={self.status.value}")
```

各工具的错误文本是自由字符串，例如 `"Search string not found in ..."`、`"Path denied by sandbox: ..."`、`"Command blocked by policy: ..."`。

Docker 模式下的具体表现见 I-30：容器内的语义错误全部塌陷成 `nonzero_exit`，连原有的 `ToolStatus` 区分都丢失了。修本条时应以 I-30 为前提。

**影响**

- 模型对同类错误的处理不一致，容易原样重试。
- 事后统计“文件不存在 / 权限拒绝 / 搜索串不唯一 / 超时”只能做字符串匹配，脆弱且不可移植。
- `policy_blocks` 的统计也依赖字符串包含 `"policy"`（见 I-15）。

**建议修法（未实施）**

在 `ToolResult` 增加可选字段：`error_code`、`retryable`、`hint`。`to_message()` 输出稳定前缀：

```text
Error: code=file_not_found; retryable=false; hint=use list_dir to verify the path; path=src/main.py
```

保持“先输出部分 stdout/stderr，再输出错误行”的顺序；总长度仍受 `tool_output_max_chars` 限制。`hint` 不得包含凭证或绝对宿主路径。

**验证方式**

- 为每个工具的主要失败分支写表驱动测试：断言 `error_code` 稳定、`retryable` 合理、消息中不含绝对路径和密钥。
- 统计脚本改为按 `error_code` 聚合，验证与旧字符串匹配的计数差异。

**边界**

OpenAI 协议没有 `is_error` 字段，所以结构化信息只能编码进文本。不要为了结构化而丢掉原始 stderr；模型需要原文来判断具体原因。

---

## I-07 批次全有或全无，一个坏调用拖累只读兄弟

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：讲义 3.3
- 审计结论（2026-11-26）：设计取舍（严重度 → P3）
- 处置：`accept` — 多调用回合 11.6%；batch_blocked 仅 2 次，被拦的都是写操作
- 涉及：`src/runtime/loop.py`（`_run_loop` 的 batch 分支）、`src/tools/validation.py`（`validate_tool_call_batch`）

**现象**

任何一个 call 校验失败，整批都不执行；兄弟调用被标 `batch_blocked`，错误信息指向同一个 `batch.failures[0]`。

**证据**

```python
# src/tools/validation.py:342-349
if failures:
    return BatchValidationResult(
        ok=False, validated=[], failures=failures,
        offending_ids=[f.call_id for f in failures if f.call_id],
    )
```

```python
# src/runtime/loop.py:999-1032
if not batch.ok:
    ...
    failure = failure_by_id.get(tc.id)
    if failure is None:
        # Sibling call blocked because another call in the batch failed.
        failure = batch.failures[0]
        tr = ToolResult(..., error="kind=batch_blocked; blocked because sibling call ...")
```

**影响**

- 只读批次里一个坏参数，会让本来合法的搜索/读取全部作废，模型被迫再花一轮。
- 一批里有多个不同失败时，模型收到重复的同一个原因，难以定位。
- “先校验再执行”的优点（副作用前完整校验）在**含写操作**的批次里很重要，但在**纯只读**批次里收益有限。

**建议修法（未实施）**

按副作用分派：

- 纯只读批次：逐调用返回各自结果；合法的执行，非法的返回自己的错误（不要用 `batch_blocked` 覆盖）。
- 含写操作批次：保持全有或全无，保证副作用前完成校验。
- 混合批次：按“含写”处理。
- 无论哪种，每个 `call_id` 都必须有结果。

**验证方式**

- 两个 `read_file`，其中一个 schema 非法 → 合法的那个执行成功，非法的那个返回自己的 `kind`，且 `tool_failures` 只加 1。
- 两个 `write_file`，其中一个非法 → 两个都不执行，且第二个标 `batch_blocked`（保持现有行为）。

**边界**

“只读”判断依赖 `Tool.side_effect` 标注正确。I-04 修好之前，不能完全信任这个字段（`edit_file`/`search_replace` 被误标为幂等写，不是只读，所以不会被误并行；但未来新增工具可能标错）。

---

## I-08 提示要求只读并行，运行时实际串行

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：讲义 3.3
- 审计结论（2026-11-26）：成立（严重度 → P3）
- 处置：`accept` — 88% 的回合只有一个调用，延迟影响很小
- 涉及：`prompts/swe_b0.md`、`src/runtime/loop.py`（`_run_loop`）

**现象**

system prompt 要求“独立读取和搜索放在同一轮、并行发出”，但 loop 逐个执行。

**证据**

```text
# prompts/swe_b0.md:4
1. Locate the relevant code. Independent reads and searches go in the same turn, in parallel.
```

```python
# src/runtime/loop.py:1062
for tool_index, validated in enumerate(batch.validated):
```

**影响**

- 延迟上损失并行收益（每个工具的命令/IO 时间相加）。
- 模型可能假设同批调用互相可见或有确定顺序；实际顺序是模型给出的顺序，串行执行。
- 与 I-07 叠加：同批调用越多，撞上 `batch_blocked` 的概率越高。

**建议修法（未实施）**

二选一，并让提示与运行时一致：

1. 实现“纯只读批次有界并行”（见讲义 3.4），保留提示。
2. 短期改提示，去掉 `in parallel`，改成“同一轮发出多个独立读取”，不承诺并行语义。

长期建议做 1，但必须先修 I-04（副作用标注）和 I-07（批次分派），否则并行会把错误放大。

**验证方式**

- 若做 1：用一个 sleep 工具模拟两个 1s 只读调用，断言总耗时约 1s 而不是 2s；同时断言结果按 `call_id` 正确回填。
- 若做 2：对比改提示前后的 `llm_complete` 中 `tool_count` 分布与总耗时，确认行为变化可解释。

**边界**

并行会改变工具副作用的发生顺序。即使只读，也可能与同批写入产生竞态；必须先完成按副作用分派。

---

## I-09 `tool_choice` 硬编码 `auto`，无法强制/禁用工具

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：子会话 7.4
- 审计结论（2026-11-26）：设计取舍（严重度 → P3）
- 处置：`accept` — 功能缺口，属实验变量
- 涉及：`src/llm/client.py`（`build_payload`）

**现象**

只要请求带 tools，就固定发送 `tool_choice: "auto"`，没有配置项。

**证据**

```python
# src/llm/client.py:251-253
if tools:
    payload["tools"] = tools
    payload["tool_choice"] = "auto"
```

**影响**

- 无法做“必须先调用某个工具”的实验（例如强制先 `search_code` 再回答）。
- 无法在收尾轮禁用工具（`tool_choice: "none"`），只能靠提示。
- 无法做 `tool_choice` 的消融实验。
- 与并行相关：也无法设置 `parallel_tool_calls`，无法在“串行执行”的现状下减少同批调用。

**建议修法（未实施）**

增加配置/参数：`tool_choice`（auto/none/required/specific）与 `parallel_tool_calls`。默认值保持 `auto`，不改变现有运行。只对 Chat Completions 生效；如果未来接 Responses/Anthropic，适配器各自映射。

**验证方式**

- mock 请求体，断言配置为 `none` 时不发送 `tools` 或发送 `tool_choice: "none"`，且响应按纯文本处理。
- 配置为 `required` 时，如果模型仍返回纯文本，断言得到明确失败或重试，而不是静默结束。

**边界**

强制工具会改变模型行为，不能用于正式对比实验而不记录配置。实验报告里必须列出 `tool_choice` 和 `parallel_tool_calls`。

---

## I-10 `run_command` 不受 `Sandbox` 约束，命令策略只是字符串匹配

- 严重度：P2
- 状态：open
- 首次记录：2026-11-23
- 来源：子会话 7.7
- 审计结论（2026-11-26）：部分成立（严重度 → P2）
- 处置：`accept` — 付费实验 100% 走 docker_linux；只需文档与启动告警
- 涉及：`src/tools/command.py`（`RunCommandTool.execute`）、`src/policy/sandbox.py`、`src/policy/rules.py`

**现象**

`run_command` 只设置 `cwd`，从不调用 `Sandbox.resolve`；唯一的约束是 `CommandPolicy` 对命令行字符串做匹配。

**证据**

```python
# src/tools/command.py:198
cwd=ctx.workspace_root,
```

`Sandbox.resolve` 的调用点只有：

- `src/tools/files.py`（read/write/list）
- `src/tools/patch.py`
- `src/tools/edit.py`
- `src/runtime/session.py`（恢复校验）

`CommandPolicy` 是前缀白名单 / 黑名单正则（`src/policy/rules.py`），不是路径或系统调用隔离。

**影响**

在 `legacy_host` profile（baseline / hardened / 本地评测）下，只要解释器在允许列表里，就可以读工作区外的文件：

```powershell
python -c "print(open('C:/Users/Administrator/.ssh/id_rsa').read())"
```

命令字符串不含危险模式、`cwd` 在 workspace 内、`python` 在白名单内——三层检查全过。

**建议修法（未实施）**

1. 明确文档和配置：`legacy_host` **不是隔离**，只适合可信模型/可信任务的本地实验。生产/不可信模型必须用 `docker_linux`。
2. 在 `legacy_host` 下，如果启用 `run_command`，启动时打印/记录显式警告。
3. 若确实需要 host 模式隔离，必须上 OS 级机制（容器、低权限用户、seccomp、只读挂载），不能靠路径函数。
4. 不要声称“路径沙箱 + 命令白名单”提供了强隔离；它们只是降低误操作概率。

**验证方式**

- 写一个测试：在临时 workspace 外放一个标记文件，用 `run_command` 的 `argv` 形式执行读取命令，断言**当前**能读到（记录事实），并在修复后断言读不到或启动被拒绝。
- 文档测试：断言 `docker_linux` 是唯一被标记为“隔离”的 profile。

**边界**

这不是 MCP 引入的问题，是进程内守卫的固有限制。Docker profile 下 `run_command` 在容器内执行，风险模型不同（见 I-11）。

---

## I-11 `docker_linux` 下 `Sandbox` 与 `policy.sandbox` 配置静默失效

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：子会话 7.7
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — FILE_CODE 已统一检查 5 个工具；所有配置 sandbox 都是默认 true/true
- 涉及：`src/harness/factory.py`（`build_agent`）、`src/tools/container_files.py`（`ContainerFileTool.execute`）

**现象**

`docker_linux` 模式下，文件工具被 `ContainerFileTool` 替换；它不读 `ctx.sandbox`，路径校验换成容器内代码。`Sandbox` 对象仍然被构造并传给 loop，但文件工具不再使用它。

**证据**

```python
# src/harness/factory.py:211-213
def file_tool(tool):
    return ContainerFileTool(tool, docker_backend, preserve_mode=workspace_controller is not None,
                             observation_bytes_kept=observation_bytes_kept) if docker_backend else tool
```

```python
# src/tools/container_files.py:92-100
async def execute(self, params, ctx):
    deadline = ctx.extra.get("deadline")
    ...
    request = ExecutionRequest(argv=["/usr/local/bin/python", "-I", "-S", "-c", FILE_CODE], ...)
```

`policy.sandbox.deny_absolute_paths` / `deny_parent_traversal` 仍然从配置读入（`src/harness/factory.py:148-152`），但在该模式下不产生效果。

**影响**

- 配置给人“路径沙箱已开启”的错误安全感；实际隔离来自容器（`--read-only`、tmpfs workspace 等）。
- 实验报告如果写“启用了路径沙箱”，在 Docker profile 下不准确。
- 两套隔离是**互斥**的，不是叠加的；排查安全问题时容易看错层。

**建议修法（未实施）**

1. `build_agent` 在 `docker_linux` 且 `policy.sandbox.*` 非默认值时，记录明确告警：这些配置在该 profile 下不生效。
2. 文档和配置注释标注：`docker_linux` 的隔离边界是容器；`legacy_host` 才使用 `Sandbox`。
3. 如果希望“配置即生效”，可以把容器内的路径检查也接到同一份配置（目前是 `FILE_CODE` 里的独立逻辑），但这会增加容器启动参数，需单独评估。
4. 不要把 `Sandbox` 说成“第二道防线”；在 Docker 模式下它是死代码。

**验证方式**

- 测试：`docker_linux` + `deny_absolute_paths: true`，构造一个绝对路径读取调用，断言拒绝来自容器内检查（错误信息/来源可区分），并断言启动日志有告警。
- 配置测试：非默认 sandbox 配置 + Docker profile → 断言产生告警或启动失败（取决于选择）。

**边界**

容器内的 `FILE_CODE` 确实做了 `rel.is_absolute() or '..' in rel.parts` 检查（`src/tools/container_files.py`），所以不是“没有检查”，而是“检查来源不同、配置不通用”。修复目标是消除误导，不是把容器检查删掉。

---

## I-12 MCP 接入前必须处理的九项检查

- 严重度：—
- 状态：not-an-issue
- 首次记录：2026-11-23
- 来源：子会话 7.5/7.6
- 审计结论（2026-11-26）：不成立（严重度 → —）
- 处置：`drop` — src 里没有 MCP 代码，属接入前设计清单，应移入设计文档
- 涉及：尚不存在（`src` 下无 MCP 代码，已 grep 确认）

**现象**

项目当前没有 MCP 客户端。若按“把 MCP 工具当普通 Tool 注册”的方式接入，有九个已知问题会直接落地。

**证据 / 检查项**

| # | 检查项 | 为什么 |
|---|---|---|
| 1 | `sampling/createMessage` 的模型调用必须走 `RetryPolicy` + 父账本 | 否则绕开 reserve/settle，硬预算失效 |
| 2 | 工具定义常驻成本 | `tools/list` 全量上报，无懒加载；`request_size` 每个工具固定 +128 token |
| 3 | 工具名 sanitize | OpenAI 只接受 `[a-zA-Z0-9_-]{1,64}`；远端名可能含 `.` 或超长 |
| 4 | `tools/list` 分页 | 只取第一页会漏工具 |
| 5 | `isError` 不要抛异常 | 抛了模型看不到错误，无法自救；应转 `ToolResult(success=False)` |
| 6 | schema 降级 | 模型对 `oneOf` / `$ref` / `anyOf` 支持差，落地前降级成扁平 object |
| 7 | stdout 污染 | server 里 `print()` 会破坏 JSON-RPC；日志必须走 stderr |
| 8 | 超时接入 deadline | MCP 调用要包超时，并接现有 `deadline_mono` / `cancel_event` |
| 9 | 会话/任务作用域 | 在错误的 task 里关闭会话会触发 `cancel scope in a different task`；用 `AsyncExitStack` 在同一 task 开闭 |

**影响**

- 成本：sampling 可能产生不可见费用；工具 schema 可能让每轮输入暴涨。
- 正确性：分页、命名、schema 降级、`isError` 处理不当会导致“工具存在但调不到/调错/错误不可见”。
- 可运维性：stdout 污染和跨 task 关闭会让问题表现为“随机崩溃”，难以定位。

**建议修法（未实施）**

按上表逐项设计，先做“网关模式”最小实现：

- 只暴露 `mcp_list_tools(server)` + `mcp_call(server, tool, args)` 两个元工具，避免 schema 常驻。
- sampling 复用 `RetryPolicy.execute`，`cny_component = "mcp_sampling:<server>:<tool>"`。
- 所有 MCP 调用统一经过一个 adapter，负责命名、分页、超时、错误映射。

**验证方式**

- mock MCP server：返回多页工具、超长名、`oneOf` schema、`isError: true`、stdout 先打印一行垃圾。
- 断言：工具注册成功且名字合法；分页全部取到；错误变成 `ToolResult` 而不是异常；stdout 不影响解析。
- sampling 测试：注入 fake `RetryPolicy`，断言 reserve/settle 被调用，归因字段正确。

**边界**

MCP 规范仍在演进（当前参考 2025-11-25）；实现前重新核对 `tools/list`、`tools/call`、`outputSchema`、`structuredContent` 的当前形态。

---

## I-13 可观测性缺 `finish_reason` / `request_id` / `error_code`

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：讲义 5.5
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`fix-scheduled` — 严格模式已把 provider_metadata 写入 model.settled；与 I-01/I-17 同组
- 修复（2026-11-26）：部分完成：`llm_complete` 事件新增 `finish_reason` / `finish_reason_observed`，`StepRecord` 新增 `finish_reason`（未观察到时为 None）。`request_id` / `error_code` / `refusal_category` / `retry_count` 未做。测试：`tests/test_i13_finish_reason_observed.py`
- 涉及：`src/tracing/models.py`（`StepRecord`）、`src/runtime/loop.py`（`llm_complete` 事件）

**现象**

`StepRecord` 只有 step/phase/messages_snapshot/llm_text/tool_calls/tool_results/elapsed_ms；`llm_complete` 事件带 usage、capability，但不带 `finish_reason`。

**证据**

```python
# src/tracing/models.py:11-33
@dataclass
class StepRecord:
    step: int
    phase: str
    messages_snapshot: int
    llm_text: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_results: list[dict[str, Any]] = field(default_factory=list)
    elapsed_ms: float = 0.0
```

```python
# src/runtime/loop.py:897
self.event_bus.emit("llm_complete", step=..., has_tool_calls=..., tool_count=...,
                    elapsed_ms=..., model=..., usage=..., usage_provenance=..., capability=...)
```

**影响**

- 事后无法从 trace 直接回答“这一步是不是被截断/拒绝/内容过滤”。
- 无法把 provider 的 `request_id` 与本地 `call_id` 对上，排障要靠翻原始请求。
- `provider_metadata` 存在，但是 opt-in（`audit_metadata`），且不是每步都进 trace。

**建议修法（未实施）**

1. `StepRecord` 增加 `finish_reason`、`refusal_category`、`provider_request_id`、`retry_count`。
2. `llm_complete` 事件同步增加 `finish_reason`。
3. 工具结果摘要增加 `error_code`（依赖 I-06）。
4. 保持向后兼容：新字段可选，旧 trace 仍可读。

**验证方式**

- 一次 mock 运行，分别产生 `stop` / `length` / `tool_calls` / refusal，断言 trace 中四个值可区分。
- 回放旧 trace，断言解析不报错。

**边界**

`request_id` 属于 provider 元数据，不是所有兼容端点都提供；缺失时写 `null`，不要伪造。

---

## I-14 重复干预只有提醒，没有硬停止与无进展检测

- 严重度：P2
- 状态：open（已测量）
- 首次记录：2026-11-23
- 来源：讲义 5.5
- 审计结论（2026-11-26）：部分成立（严重度 → P2）
- 处置：`needs-evidence` — 撞 max_model_calls 的 51 个运行与重复调用的关系未测量
- 测量（2026-11-26，只测不改）：`docs/analysis/I14-REPEAT-CALLS.zh-CN.md`（脚本 `scripts/analysis/i14_repeat_calls.py`，数据 `docs/analysis/i14-repeat-calls.json`）。fix15 中 51 个撞 `max_model_calls` 的运行（U-new 31 / N 14 / E-new 6）里，**37 个（72%）有同一 call_key 的长连续段**，最短 25 次、中位 71 次；这 37 个无一解出。另 8 个是非连续重复，6 个无重复。正常完成的 125 个运行最长连续段最大为 4。撞上限运行中 58.5% 的工具调用是重复调用（完成运行 0.8%）。N=3 硬停止的反事实上界可省 48.5% 的调用。**结论边界：37 个长 streak 运行 0 个解出，硬停止只能省调用与费用，不能指望提升解出率**。fix15 三组都没启用 `repeat_reminder`，检测器触发数是离线回放。抽查 `taipy-2797/N/r1` 独立复算 streak=75，与脚本一致。结论：重复调用能解释约七成撞上限；是否加硬停止仍是设计决定，本次未改 harness
- 涉及：`src/runtime/tool_intervention.py`（`RepeatCallDetector`、`ConfiguredInterventionPolicy`）

**现象**

`repeat_reminder` 只在“连续 3 个单工具轮、工具名 + 参数完全相同”时追加一条 user 提示，且每次运行最多一次；没有硬停止、没有整次运行的重复计数、没有“无进展”检测。

**证据**

```python
# src/runtime/tool_intervention.py:23-27
REPEAT_REMINDER = (
    "The same tool call has occurred in the last three single-tool turns. "
    "If it is no longer adding useful information, consider a different next action. "
    "Repeating it is allowed when you have a concrete reason."
)
```

```python
# src/runtime/tool_intervention.py:282-307
def observe(self, calls, *, request: int) -> dict | None:
    if self.triggered is not None:
        return None
    if len(calls) != 1 or calls[0].parse_error or not isinstance(calls[0].arguments, dict):
        self._reset()
        return None
    ...
    if self.streak == 3:
        self.triggered = dict(request=request, call_key=key)
        return dict(self.triggered)
```

**影响**

- 只覆盖“连续 3 个单工具轮 + 参数完全相同”，漏掉交替调用、多工具轮、参数微小变化。
- 触发一次后不再提醒，模型可以继续无限重复直到步数/token 上限。
- 项目历史实验里已经观察到 `found_idle` 和高重复；仅靠提醒不能保证收敛。

**建议修法（未实施）**

增加分层策略，阈值可配置：

1. 每个工具的连续失败计数；
2. 同一 `call_key` 在整次运行中的总次数；
3. “最近 N 轮没有新文件 / 没有编辑 / 没有新观察”的无进展检测；
4. 达到阈值后：先提醒，再降级（例如禁用该工具一段时间），最后硬终止并记录 `termination_kind`。

**验证方式**

- 构造交替调用 `A,B,A,B...` 和参数微变的调用，断言检测能触发（当前不能）。
- 构造“只读不写”的轨迹，断言无进展检测在 N 轮后触发，且终止原因可区分于普通工具失败。

**边界**

“无进展”不是“没解出”。合理的重复读取、重测、重试不应被误判；阈值和人工复核规则要在实验设计里预先写清。

---

## I-15 `policy_blocks` 双计与漏计

- 严重度：P2
- 状态：fixed
- 首次记录：2026-11-23
- 来源：本次读码（对照 `PROJECT-OVERVIEW` 的指标说明）
- 审计结论（2026-11-26）：成立（严重度 → P2）
- 处置：`fix-scheduled` — G1 成员
- 修复（2026-11-26）：G1 同组已修（I-06 / I-15 / I-30 / I-33 一次完成）。新增 `src/tools/error_codes.py`：host 与 container 共用一套语义码 （`path_denied` / `not_found` / `not_a_directory` / `is_a_directory` / `file_too_large` / `dir_entry_limit` / `search_not_found` / `search_not_unique` / `decode_error` / `permission_denied` / `policy_block`）。`_run_loop` 删除 `"policy" in error` 字符串匹配，只按结构化码计数，命令策略拦截不再双计（单测：一次命令拦截 → `policy_blocks == 1`，旧口径为 2；一次路径越界 → 1；not_found → 0）。fix15 没有命令策略拦截，双计修正对该批数据无影响。**口径：failure classification v2，与 fix15 断代**——`error_kind` 取值集合与 `policy_blocks` 计数都变了，失败分布不可跨批直接比较
- 涉及：`src/runtime/loop.py`（`_run_loop` 的工具结果统计）、`src/tools/files.py` 等

**现象**

命令策略拒绝会同时命中两个条件，`policy_blocks` 加 2；路径沙箱拒绝只返回文本 `Path denied by sandbox`，没有 `error_kind="policy_block"`，`policy_blocks` 加 0。

**证据**

```python
# src/runtime/loop.py:1177-1181
if not tr.success:
    tool_failures += 1
    if tr.error and "policy" in tr.error.lower():
        policy_blocks += 1
    if tr.error_kind == "policy_block":
        policy_blocks += 1
```

命令策略拒绝时：

- `error = "Command blocked by policy: ..."` → 命中字符串条件；
- `error_kind = "policy_block"` → 命中第二条件。

路径沙箱拒绝时（`src/tools/files.py:77-85`）：

- `error = "Path denied by sandbox: ..."` → 不含 `"policy"`；
- 没有设置 `error_kind`。

**影响**

- `policy_blocks` 对命令拒绝偏高（×2），对路径拒绝偏低（0）。
- 依赖该指标的实验结论（“收紧策略增加了多少拦截”）会被系统性扭曲。
- 字符串匹配 `"policy"` 还可能误伤普通错误文本。

还有一侧没算进本条：Docker 模式下路径拒绝**完全漏计**，不是"偏低"而是"恒为 0"。原因在 I-30（错误塌陷成 `nonzero_exit`），指标后果单独记在 I-33。修本条时必须和 I-30 / I-33 一起改，否则只修了 host 模式。

**建议修法（未实施）**

1. 只按 `error_kind` 统计，不再用字符串匹配；删除第一个条件。
2. 给路径拒绝设置 `error_kind="policy_block"`（或更细的 `"sandbox_path_denied"`），并决定是否计入 `policy_blocks`。
3. 如果指标要区分“命令策略”和“沙箱策略”，增加两个子计数，而不是一个总数字。
4. 修完后重算历史报告，或在报告里标注“旧口径双计”。

**验证方式**

- 单测：一次命令策略拒绝 → `policy_blocks == 1`。
- 单测：一次路径越界 → `policy_blocks == 1`（如果决定计入）且 `tool_failures == 1`。
- 对比修复前后的同一批 trace，断言差异只来自这两类。

**边界**

修改指标口径会影响历史对比。修复时必须同时说明：旧数据是否重算、报告是否标注口径变化。

---

## I-16 `tool_failures` 与 `total_tool_invocations` 口径不一致

- 严重度：P2
- 状态：fixed
- 首次记录：2026-11-23
- 来源：本次读码
- 审计结论（2026-11-26）：成立（严重度 → P2）
- 处置：`fix-now` — 只加计数，不改旧口径
- 修复（2026-11-26）：新增 `tool_validation_failures`（batch 校验失败、从未执行的调用），旧计数口径不变；贯通 `AgentRunResult` / `TraceRun` / `TaskResult` / run_summary / `report.py`（CSV 列追加在末尾），写入 loop snapshot，旧 snapshot/结果可加载。测试：`tests/test_agent_loop.py` 两条新用例。未覆盖：`scripts/run_swe_task.py`、`scripts/run_single.py`、聚合 `EvalMetrics` 仍只列旧计数
- 涉及：`src/runtime/loop.py`（`_run_loop`）

**现象**

批次校验失败时，`tool_failures` 对每个调用加 1，但 `total_tool_invocations` 不增加（它只在真正执行前增加）。因此 `tool_failures / total_tool_invocations` 可能超过 100%。

**证据**

```python
# src/runtime/loop.py:1029（校验失败分支）
for tc in response.tool_calls:
    ...
    tool_failures += 1
    tool_results.append(tr)
    messages.append(tr.to_message())
```

```python
# src/runtime/loop.py:1088（真正执行前）
total_tool_invocations += 1
```

**影响**

- 文档里“`tool_failure_rate` 分母为真实 `total_tool_invocations`”的表述在存在校验失败时不成立。
- 策略收紧会同时增加校验失败和 `tool_failures`，导致失败率虚高，影响 A/B 解释。
- 与 I-15 叠加，`policy_blocks` 和 `tool_failures` 都不可直接横向比较。

**建议修法（未实施）**

二选一，并写进指标定义：

1. 把校验失败也算作一次 invocation（因为模型确实“发起了一次调用”），`total_tool_invocations` 在进入批次处理时统一 +1。
2. 保持 invocation 只统计“真正执行”的调用，另设 `tool_rejections` / `blocked_calls` 计数，`tool_failure_rate` 只用执行失败数。

无论哪种，报告里要同时给出 `invocations`、`executed`、`blocked`、`failed` 四个数，避免单一比率误导。

**验证方式**

- 构造“1 个合法 + 1 个 schema 非法”的批次，断言修复后比率 ≤ 100%，且四个计数自洽。
- 用历史批次重算，标注口径变化。

**边界**

这是指标定义问题，不是运行时正确性问题。不要为了“让数字好看”而改口径；改口径必须同时改历史报告说明。

---

## I-17 流式聚合在缺 `finish_reason` 时伪造 `"stop"`

- 严重度：P3
- 状态：fixed
- 首次记录：2026-11-23
- 来源：本次读码
- 审计结论（2026-11-26）：成立（严重度 → P3）
- 处置：`fix-scheduled` — 严格模式读 provider_metadata，不受伪造影响；与 I-01/I-13 同组
- 修复（2026-11-26）：观测层修复：`AggregatedStreamResult` / `LLMResponse` 新增 `finish_reason_defaulted`，trace 中缺失的 finish_reason 记为 None 而非 "stop"。控制流字段 `finish_reason` 仍默认 "stop"（有意保留，避免改变 `summary.py` 与 I-01 的判定）。测试：`tests/test_i13_finish_reason_observed.py`
- 涉及：`src/llm/stream.py`（`OpenAIStreamAggregator.finish`）、`src/runtime/loop.py`（`_stream_collect`）

**现象**

如果 provider 只发了 `[DONE]` 而没有 `finish_reason`，聚合结果把 `finish_reason` 填成 `"stop"`；`_stream_collect` 在事件缺 `response` 时也用默认值 `"stop"`。

**证据**

```python
# src/llm/stream.py:267-270
return AggregatedStreamResult(
    text="".join(self._text_parts) or None,
    ...
    finish_reason=self._finish_reason or "stop",
```

```python
# src/runtime/loop.py:498
finish_reason=event.data.get("finish_reason", "stop"),
```

**影响**

- 无法区分“provider 明确说 stop”和“只是收到 DONE”。这与项目其他地方“缺失不伪造”（例如 usage 的 `provenance: unknown`）的原则不一致。
- 如果后续按 `finish_reason` 做成功判定（I-01 的修法），伪造的 `"stop"` 会让“未知”被当成“正常”。

**建议修法（未实施）**

保留 `None`，让上层把“缺失”当作未知处理：可以接受为正常结束，但必须记录 `finish_reason_observed: false`，不要写 `"stop"`。`_stream_collect` 同理。

**验证方式**

- 构造只含 `data: [DONE]` 的流，断言 `finish_reason is None`，且上层记录“未观察到”。
- 构造明确 `finish_reason: "stop"` 的流，断言仍为 `"stop"`。

**边界**

有些兼容端点确实不发 `finish_reason`；把“缺失”判为失败会误伤。正确做法是“不伪造、不当作失败、单独记录”，而不是二选一。

---

## I-18 `subagent_task` 标 `READ_ONLY`，但会消耗模型预算与延迟

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：本次读码 / 子会话 7.4
- 审计结论（2026-11-26）：设计取舍（严重度 → P3）
- 处置：`accept` — Docker profile 下直接拒绝 subagent
- 涉及：`src/tools/subagent.py`（`SubagentTaskTool`）、`src/harness/factory.py`（子 agent 预算）

**现象**

`subagent_task` 声明 `SideEffectClass.READ_ONLY`，语义上指的是“子 agent 只读文件”。但它会启动一个完整的子 `AgentLoop`，消耗父账本的模型预算、时间和步数。

**证据**

```python
# src/tools/subagent.py:42
side_effect = SideEffectClass.READ_ONLY
```

```python
# src/harness/factory.py:269-279
if subagent_cfg.get("enabled"):
    # Without share_parent_budget, refuse enablement (no separate child ledger yet).
    if not subagent_cfg.get("share_parent_budget"):
        raise ValueError(...)
```

预算共享是正确的（不会漏账），但 `side_effect` 这个名字不表达“成本”。

**影响**

- 如果未来按 `READ_ONLY` 做“便宜、可并行”的分派，`subagent_task` 会被误判为低成本工具；实际上它可能比一次 `run_command` 贵几个数量级。
- 项目文档里“`side_effect` 用于重试/恢复策略”的表述在这里不够精确。

**建议修法（未实施）**

1. 文档/注释明确：`side_effect` 只描述**文件/外部状态**的副作用，不描述成本、延迟、预算。
2. 如果未来要做“按成本分派”，另设 `cost_class` 或 `parallel_safe` 字段，不要复用 `side_effect`。
3. 不需要改当前行为。

**验证方式**

- 不需要运行时测试；用一个断言/注释检查：所有 `READ_ONLY` 工具中，只有 `subagent_task` 会发起模型调用，作为“不要用 side_effect 判断成本”的例子。

**边界**

这是语义与文档问题，不是运行时 bug。列出来是为了防止未来引入“按 side_effect 并行”时踩坑。

---

## I-19 同名 `masking` 在两套钩子下语义不同（`read_file` 是否保留）

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：上下文讲义 3.4
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — G2 规范条目；仅 2 个 legacy_host 配置可达
- 涉及：`src/runtime/compact.py`（`DEFAULT_PRESERVE_TOOLS`、`micro_compact_openai_messages_with_stats`）、`src/runtime/window.py`（`WindowPolicyHooks.before_llm`）、`src/runtime/context.py`（`build_context_hooks`）

**现象**

配置里同样写 `strategy: masking`，最终由哪个钩子类执行取决于是否"显式"配置。两条路径对 `read_file` 的处理不同：

- `MicroCompactHooks`（只配 `micro_compact: true`）：`preserve_tools=None` → 使用 `DEFAULT_PRESERVE_TOOLS = {"read_file"}`，所有 `read_file` 结果永不遮蔽；
- `WindowPolicyHooks`（显式 `strategy` 或 `max_tokens` 等）：显式传 `preserve_tools=set()`，`read_file` 结果按普通规则遮蔽。

**证据**

```python
# src/runtime/compact.py:28
DEFAULT_PRESERVE_TOOLS = {"read_file"}
```

```python
# src/runtime/compact.py:230-231
if preserve_tools is None:
    preserve_tools = DEFAULT_PRESERVE_TOOLS
```

```python
# src/runtime/window.py:251-253
view, mask = micro_compact_openai_messages_with_stats(view, keep_recent=self.policy.keep_recent,
                                                      preserve_tools=set(),
                                                      protection_rules=self.protection_rules)
```

```python
# src/runtime/context.py:125-131
if config.micro_compact and config.strategy == "masking" and not config.explicit_window and config.plugin == 'noop':
    return MicroCompactHooks(...)
```

**影响**

- 同一个配置名产生不同的视图，重复读比例、输入 token、缓存命中率和费用都可能不同。实测（6 条 tool 结果交替 `read_file`/`run_command`，`keep_recent=2`）：legacy 保 4 条原文、只遮蔽 2 条；统一路径保 2 条、遮蔽 4 条。
- 与 `docs/analysis/CONTEXT-SIM.zh-CN.md` 的规则 A 定义（`keep_recent=4`、`preserve_tools` 为空）只在 `WindowPolicyHooks` 路径下成立。
- 两条路径还有**第二处差异**（窗口上限与准入口径），单独记在 I-27。它比 `preserve_tools` 更隐蔽，后果也不止"视图不同"，还包括"配置静默无效"。

**影响范围（2026-11-24 核实后修正）**

原先本条写"事后无法区分是哪条路径"，这个措辞过强，实测可区分：

1. `context.prepared` 事件里 `stats.strategy` 能区分——legacy 被填成 `"legacy-hook"`（`src/runtime/loop.py:425-426`），统一路径为 `"masking"`；
2. `runtime_fingerprint()` 记录了 `hook.type = type(loop.hooks).__qualname__`（`src/runtime/session.py:68-71`）；
3. 用 `build_context_hooks` 遍历 `configs/**` 实测：只有 `configs/context_compact.yaml` 与 `configs/context_compact_threshold.yaml` 走 legacy，所有 `configs/rebench/*`、`configs/retrieval/*`、`configs/sprint/*`、`configs/workspace/*` 均走统一路径。

因此真实结论是：**没有已完成的付费实验受此影响**；问题在于"`masking` 这个词不足以描述行为"——在报告表格、README 或口头描述里只写 `masking` 时，读者无法知道 `read_file` 是否被保护、窗口上限取的是哪个值。如果将来复用 `context_compact.yaml` 与 rebench 配置对比，会把这两处差异混进"策略对比"。

**建议修法（未实施）**

三选一，并写进指纹：

1. 让 `WindowPolicyHooks` 也接受 `preserve_tools` 配置，默认 `{"read_file"}`，与旧路径对齐；
2. 或把 `DEFAULT_PRESERVE_TOOLS` 改成空集合，明确"遮蔽优先"，同时更新历史分析口径；
3. 或彻底删除 `MicroCompactHooks` 兼容路径，只保留统一钩子。

无论选哪个，`runtime_fingerprint()` 必须能区分两条路径（目前区分的是 `type(loop.hooks).__qualname__`，这点已经具备），并且 `to_trace_metadata()` 要写出 `preserve_tools`。

**验证方式**

- 同一个配置分别走两条装配路径，断言 `context.prepared` 的 `view_hash` 相同（如果选择对齐）；
- 或断言差异是显式记录的（如果选择保留差异）。
- 新增：断言 `limit` 与 `admission` 与实际钩子类一致；legacy 路径下配置了 `context.max_tokens` 时必须产生告警，而不是静默使用 131072。
- 回归：`tests/test_fix12_compact_trigger.py` 与 `tests/test_agent_loop.py` 不得因对齐而失败。

**边界**

如果历史实验数据是用旧路径跑的，改默认值会让"重放同一配置"得到不同视图。改之前必须确认哪些实验会受影响，或在报告里标注口径变化。

**修订记录**

- 2026-11-24：修正"无法区分"的措辞（`stats.strategy` 与 `runtime_fingerprint` 均可区分）；补充第二处差异（`limit` / `admission` 的来源不同）；补充实测的配置归属清单与遮蔽结果对比。

---

## I-20 摘要失败/预算耗尽的终止语义不一致，失败会消耗唯一额度

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：上下文讲义 5.3
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — 没有任何配置启用 LLM 摘要
- 涉及：`src/runtime/summary.py`（`generate_summary`）、`src/runtime/window.py`（`before_llm` 的摘要分支）

**现象**

两件事叠在一起：

1. `state['summary_calls'] += 1` 在调用**之前**发生，而 `max_summary_calls` 默认是 1。任何一次失败（`provider_error`、`invalid_output`、`not_compressed`）都会永久消耗这次运行的摘要额度，后续只能走遮蔽。
2. `BudgetLedgerError` 分支先 `reject('run_budget_exhausted')` 再 `raise`，而 `before_llm` 没有捕获它，于是它一路传到 loop，被当作 `BUDGET_EXHAUSTED` 终止整次运行——**绕过了 `summary_failure='masking'` 的降级路径**。

**证据**

```python
# src/runtime/summary.py:149-151
state['summary_calls'] += 1
record.update(model_calls=1, tokens_committed=reservation.reserved_tokens, ...)
```

```python
# src/runtime/summary.py:144-146
except BudgetLedgerError:
    reject('run_budget_exhausted')
    raise
```

```python
# src/runtime/window.py:264-265
elif self.state['summary_calls'] >= self.policy.max_summary_calls:
    stats['summary_skip_reason'] = 'summary_max_calls'
```

```python
# src/runtime/window.py:276-285
record = previous or await generate_summary(self, original, start, end, ctx)
if record['status'] != 'llm_success':
    ...
    if self.policy.summary_failure == 'reject' or record['status'] == 'summary_budget_exhausted':
        raise ContextWindowError(...)
    # Explicit fail-open only to masking
```

（`raise` 发生在 `generate_summary` 内部，`before_llm` 的 `if record['status'] != ...` 根本没有机会执行。）

**影响**

- 一次网络抖动或一次"摘要没变小"，就让这次运行彻底失去摘要能力，只能依赖遮蔽；如果遮蔽也放不下，运行以 `context_overflow` 结束。
- 预算耗尽时，明明可以退化成遮蔽继续跑，却直接终止。对"摘要只是可选优化"的定位来说，这个终止太强。
- 失败也计费（reserve 已经发生），但 `summary_totals()` 里 `model_calls` 只统计 `model_calls` 为真的记录，语义上容易误读为"没调用"。

**建议修法（未实施）**

1. 区分"尝试次数"和"成功次数"：`summary_attempts` 计数用于幂等/审计，`max_summary_calls` 改为限制**成功**次数或总尝试次数，并在文档里写清。
2. 把 `BudgetLedgerError` 纳入降级路径：捕获后返回 `record(status='run_budget_exhausted')`，由 `before_llm` 决定是 `reject` 还是 `masking`；只有在 `summary_failure='reject'` 时才终止。
3. `summary_totals()` 明确区分 `attempts` / `model_calls` / `successful`。

**验证方式**

- 构造 `summary_provider` 返回非法 JSON，断言：运行继续、`actually_injected='masking'`、`summary_attempts` 记录失败、第二次触发不再尝试（或按新语义尝试）。
- 构造 `reserve` 抛 `BudgetLedgerError`，断言在 `summary_failure='masking'` 下运行继续；在 `'reject'` 下终止且 `termination_kind='summary_run_budget_exhausted'`。

**边界**

如果预算真的接近上限，"继续跑"可能在下一轮就撞上硬上限。降级前必须用 `admit()` 重新检查视图是否放得下；放不下仍然应该终止，只是终止原因要写清楚。

---

## I-21 `remaining model calls` 注入不计入准入估算与 `view_hash`

- 严重度：P3
- 状态：open
- 首次记录：2026-11-23
- 来源：上下文讲义 6.5
- 审计结论（2026-11-26）：成立（严重度 → P3）
- 处置：`accept` — rebench 全部 hide_remaining_calls: true，不会注入
- 涉及：`src/runtime/loop.py`（`_model_view`、`_with_remaining_calls`）

**现象**

`_model_view` 先做 `admit(view, tools, max_output, limit, ...)` 和 `view_hash(view)`，最后才 `return self._with_remaining_calls(view)` 追加一条 user 消息。这条消息既不在准入估算里，也不在 `view_hash` 里。

**证据**

```python
# src/runtime/loop.py:424-430
stats.update(admit(view,tool_schemas,max_output,limit,admission=admission),
             step=step,raw_message_hash=raw_hash,view_hash=view_hash(view))
...
if self.session:
    self.session.append('context.prepared', dict(step=step,raw_message_hash=raw_hash,view=view,stats=stats))
```

```python
# src/runtime/loop.py:438-445
return self._with_remaining_calls(view)

def _with_remaining_calls(self, view):
    ...
    left = max(int(ledger.max_model_calls) - int(ledger.calls_started), 0)
    return list(view) + [{"role": "user", "content": f"remaining model calls: {left}/{ledger.max_model_calls}"}]
```

**影响**

- 准入估算少算一条消息（约 10–20 token），在极限窗口下可能"估算通过、实际超窗"。
- `context.prepared.stats['view_hash']` 描述的不是**实际发送**的视图；用它做缓存/一致性校验时会有偏差（resume 时两边都不含这条消息，所以目前不会误判）。
- 这条消息是 user 角色且每轮变化，模型可能把它当作用户指令；它的存在也没有出现在任何 trace 字段里（只能从请求日志反推）。

**建议修法（未实施）**

1. 先追加，再 `admit` 和 `view_hash`；
2. 或者把它放进 `stats` 的 `injected_messages` 字段，并单独做一次准入检查；
3. 长期考虑改为固定位置的系统提示（但要评估缓存前缀影响），或直接不注入。

**验证方式**

- 断言 `context.prepared.view` 与 `_call_llm` 实际收到的 `messages` 逐条相等（当前不相等）。
- 构造一个刚好卡在 `max_tokens` 边界的视图，断言开启注入时不会超窗。

**边界**

改顺序会让所有历史 `view_hash` 失效，影响依赖 hash 的恢复测试。要么接受一次口径变更，要么只加 `injected_messages` 字段而不改 hash。

---

## I-22 会话日志 append 为 O(n²)：每次全量读事件并展开 artifact

- 严重度：P1
- 状态：fixed
- 首次记录：2026-11-23
- 来源：上下文讲义 7.1（也是"为什么越跑越慢"的一个直接原因）
- 审计结论（2026-11-26）：成立（严重度 → P1）
- 处置：`fix-now` — 审计升级；实测占 agent 墙钟合计 56%，单跑中位 36%
- 修复（2026-11-26）：`RunSession.append` 改为只对新事件增量 reduce（`_advance`），全量 `refresh` 只在打开/resume/replay 时做；`reduce_events` 只加了可选 `state` 参数（3 行 diff）；fold 失败时回滚到 append 前状态。实测 1000 次 append：第 1000 次 32.4 ms → 3.3 ms，总耗时 18.4 s → 3.1 s。测试：`tests/test_i22_incremental_append.py`（增量结果 == 全量 refresh、失败回滚、耗时不随日志增长）
- 口径变化（2026-11-26）：**session 记录耗时口径自 2026-11-26 起变化，不与 fix15 可比**。`run_swe_task.py` 的 `summary.json` 新增 `session_timing_basis: "incremental-append"` 标明新口径
- 涉及：`src/runtime/session.py`（`append`、`refresh`）、`src/tracing/store.py`（`read_events`）

**现象**

每次 `append()` 都调用 `refresh()`；`refresh()` 调用 `EventStore.read_events()`，后者 `SELECT` 全表、逐行 `json.loads`、重新计算 SHA-256 并校验，然后 `refresh()` 还要把每个 `artifact_ref` 从磁盘读出来展开。

**证据**

```python
# src/runtime/session.py:197-211
def append(self, kind, payload, **metadata):
    ...
    event = self.store.append(kind, payload, **metadata)
    self.refresh()
    return event
```

```python
# src/runtime/session.py:189-195
for event in events:
    payload = event["payload"]
    if set(payload) == {"artifact_ref"}:
        event["payload"] = json.loads(self.artifacts.read(payload["artifact_ref"]))
    for ref in event["payload"].get("_artifacts", []):
        self.artifacts.read(ref)
self.state = reduce_events(events)
```

```python
# src/tracing/store.py:132-148
def read_events(self):
    for seq, event_id, body, checksum in self.db.execute("SELECT seq,event_id,body,hash FROM events ORDER BY seq"):
        ...
        if digest(body.encode()) != checksum:
            raise StoreError("event integrity/identity/sequence conflict")
```

**影响**

- 第 n 次 append 的成本与"已有事件数 × 事件大小"成正比，整次运行是 O(n²)。
- 每个 step 至少写两次 `state.saved`（模型调用前后），每次含完整 `messages`；消息越长、步数越多，开销越大。
- 表现是"越往后越慢"，并且 `append_seconds` 会累积，但不进入任何预算或告警。
- 大 payload 会转 artifact（`src/runtime/session.py:204-206`），于是又增加一次磁盘写 + 每次 refresh 一次磁盘读。

**建议修法（未实施）**

1. `append` 只做增量更新：`self.state` 用 `reduce_events([event])` 单条应用，不再全量重读；
2. 完整性校验放在 `resume` / `replay`，不在热路径；
3. `refresh()` 改为只在打开会话、导出、恢复时调用；
4. artifact 展开延迟到真正需要时（只对 `state.saved` 等必要事件）；
5. 把 `append_seconds` 记入 trace 和预算报告，作为性能指标。

**验证方式**

- 基准测试：构造 1,000 个事件的会话，测量第 1,000 次 `append` 的耗时，断言与第 10 次同量级（修复后）而不是线性增长。
- 回归：所有 recovery 测试（`tests/test_recovery*`、`tests/test_session*`）必须通过；`resume` 仍能检测损坏事件。

**边界**

增量更新必须保证与全量 `reduce_events` 的结果完全一致，包括"事件顺序错误"、"terminal 之后再写"这类非法序列。建议保留一个"全量校验"开关，用于对账而不是热路径。

---

## I-23 默认 compact 触发口径（messages-only bytes/4）与准入口径不一致

- 严重度：P3
- 状态：accepted-risk
- 首次记录：2026-11-23
- 来源：上下文讲义 2.4；FIX-12 已有记录
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — 配置清单需修正；真正既设阈值又用 bytes_div_4 的只有 2 个
- 涉及：`src/runtime/window.py`（`compact_size`、`request_size`）、`src/runtime/context.py`（`compact_trigger_estimate`）

**现象**

`compact_size()` 默认返回 `request_size(view)['estimated_input_tokens']`，即**只含 messages、不含 tools、不含协议余量**的 bytes/4；而 `admit()` 用的是 `admission_input_tokens`（含 tools + 协议余量，calibrated_v1 约 2.1 bytes/token）。两者不是同一个单位。

**证据**

```python
# src/runtime/window.py:176-178
def compact_size(self, view, tools):
    if self.compact_trigger == 'admission':
        return request_size(view, tools, 0, self.admission)['admission_input_tokens']
    return request_size(view)['estimated_input_tokens']
```

```python
# src/runtime/window.py:40-57
def request_size(messages, tools=(), output_tokens=0, admission='utf8_bytes'):
    data = encoded({'messages': messages, 'tools': tools})
    ...
    return dict(serialized_bytes=size, estimated_input_tokens=(size+3)//4, ...)
```

**影响**

- 以 `compact_token_threshold: 880000`、`max_tokens: 1100000`、`calibrated_v1` 为例：触发线对应 messages ≈ 3.52 MB，而准入线对应 messages+tools ≈ 2.31 MB。**遮蔽会在窗口已经放不下之后才触发**，于是运行以 `context_overflow` 结束，而不是先压缩。
- 反过来，如果用户按 bytes/4 的直觉设一个小阈值，又会遮蔽得过早，白白损失缓存和细节。
- 这不是随机误差，是两套单位混用。

**现状**

FIX-12 已经加了 opt-in 开关 `compact_trigger_estimate: admission`，并有测试证明两个估计值不同（`tests/test_fix12_compact_trigger.py`）。所有 `configs/rebench/*` 的付费配置都显式设成了 `admission`；仍用默认值的只有 `configs/context_compact_threshold.yaml` 和 `configs/workspace/p4-sphinx-deepseek-delayed-mask.yaml`。

**为什么标 accepted-risk 而不是 open**

默认值是为了兼容旧运行与旧报告，改默认会让历史配置的行为变化。当前所有付费实验都显式 opt-in，风险已被隔离；因此记录为"已知取舍"，而不是"待修 bug"。

**建议（未实施）**

1. 新配置默认 `admission`，旧配置通过显式 `bytes_div_4` 保留行为；
2. 启动时如果 `compact_token_threshold` 与 `max_tokens` 的比值明显大于 1（比如 > 0.9）且用的是 `bytes_div_4`，打一条告警；
3. 在 `to_trace_metadata()` 里始终写出 `compact_trigger_estimate`（目前只在非默认时写）。

**验证方式**

- 用一个接近窗口上限的长轨迹，分别用两种 trigger 跑，断言 `bytes_div_4` 会 `context_overflow`，`admission` 会先压缩并完成。
- 配置测试：新配置不带显式 trigger 时，断言默认值与文档一致。

---

## I-24 遮蔽边界逐轮移动，导致前缀缓存持续失效 [设计取舍]

- 严重度：P3
- 状态：accepted-risk
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-01`）
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`needs-evidence` — G3 规范条目；rebench 阈值 880k、峰值 550k，遮蔽从未触发
- 涉及：`src/runtime/window.py`（`WindowPolicyHooks.before_llm`、`compact_size`）、`src/runtime/compact.py`（`micro_compact_openai_messages_with_stats`、`_protected_tool_indices`）

**现象**

遮蔽规则是"保留最近 `keep_recent` 条 tool 结果原文，其余换成占位符"。每来一条新结果，保留集合整体后移一格，于是**上一步边界点那条消息从原文变成占位符**。每轮都产生一个新差异点，位置在保留块之前。

**证据**

```python
# src/runtime/compact.py:258-260
safe_indices = set(tool_indices[-keep_recent:]) if keep_recent > 0 else set()
protected_indices = _protected_tool_indices(messages, tool_indices, rules=protection_rules)
```

```python
# src/runtime/window.py:250-253
if self.policy.compact_token_threshold is None or self.compact_size(view, tools) > self.policy.compact_token_threshold:
    view, mask = micro_compact_openai_messages_with_stats(view, keep_recent=self.policy.keep_recent,
                                                          preserve_tools=set(),
                                                          protection_rules=self.protection_rules)
```

量化证据（`docs/analysis/CONTEXT-SIM.zh-CN.md`，1,872 个运行、53,976 步离线重放）：

| 规则 | 定义 | 输入 token 中位变化 | 前缀缓存估计费用中位变化 | 估算命中占比 |
|---|---|---|---|---|
| A | 现行：`keep_recent=4` | 基准 | 基准 | 69.5% |
| B | `keep_recent=8` | +18.1% | **+58.2%** | 55.4% |
| C | A + 读到文件在被写之前不遮蔽 | +36.9% | **−5%** | 84.8% |
| N | 完全不遮蔽 | 更多 | 更高 | 95.2% |

同一份文档对机制的解释（原文）："按窗口滑动的遮蔽，每一步都会把刚滑出窗口的那条结果换成占位符，从那条消息往后的内容都缓存不命中。窗口越宽，每步不命中的部分越长。"

价格不对称（`scripts/cr2_cost.py`，DeepSeek 峰价）：命中输入 0.04 元/百万 token，未命中 2.00 元/百万 token，**对 `deepseek-flash` 是 50 倍**。审计修正：这个倍数**只适用于 deepseek-flash**，`v4-pro` 是 30 倍。

**影响**

- **成本**：同一批工具调用，只因边界逐轮前移，miss 区每轮全价重算。这是当前上下文模块最大的可优化成本项。
- **指标解释**：命中率下降容易被误读成"模型更啰嗦"或"工具输出变大"，掩盖真正原因。
- **实验可比性**：两组 `keep_recent` 不同，费用差里混入缓存效应，不能归因为"策略优劣"。
- **不影响正确性**：视图结构、配对校验、恢复语义都不受影响，是纯成本问题。

**建议修法（未实施）**

把"连续滑动"改成"跳变水位线"：

```text
维护只增不减的水位线 W（已遮蔽到第 W 条 tool 结果）
第 1..N 轮：W 不动 → 视图前缀完全稳定 → 缓存全中
触发时：遮蔽 [W, W+K_step)，W += K_step → 一次付清重建成本
之后：继续稳定，直到下次触发
```

要点：

1. 触发条件沿用 `compact_token_threshold`，但**比较对象改为"自上次水位线移动以来的增量"**，而不是整个视图大小；
2. `K_step` 取 `keep_recent` 的若干倍（比如 4×），保证"一次清够"；
3. 保护规则（最新失败、最近写操作）优先级不变，水位线只能停在保护索引之前；
4. 跳变前必须用 `admit()` 确认仍放得下；放不下就提前跳变，但仍然不允许回退。

这与 Anthropic 的 `clear_at_least` 同一思路：清理会破坏缓存前缀，所以要一次清够。

**验证方式**

离线即可，不需要付费：

1. 在 `scripts/analysis/context_sim/` 新增规则 `W`（`K_step=16`）与 `W8`（`K_step=32`），其余与 A 相同；
2. 复用现有模拟器，断言"未跳变轮次"的模拟视图与真实视图逐条相同；
3. 对比 A / W / W8 的输入 token 中位、估算命中占比、估算费用中位；
4. 预注册阈值建议：费用中位相对 A 下降 ≥20%，输入 token 中位增幅 ≤10%，且不出现新的 `context_overflow`。

运行时回归：

- 构造长轨迹，断言水位线单调不减（记入 `context.prepared.stats.watermark`）；
- 跳变前后各崩溃一次，断言 resume 后水位线与视图 hash 一致。

**边界**

1. **这是设计取舍，不是缺陷**。每轮重建视图是为了保证原始历史不可变、可回溯、可 A/B（见讲义 1.1、11.6）。水位线不改变这个性质，因为仍然是"视图里贴遮蔽"，`messages` 依旧只追加。
2. **省的是缓存钱，不是首字节延迟**。跳变那一轮仍要重建整段前缀，长尾延迟会集中出现；对 p99 敏感时需要评估。
3. **窗口占用是阶梯式的**。跳变前会接近上限，必须靠 `admit()` 兜底。
4. **依赖 provider 缓存语义**。DeepSeek 是 0.04/2.00；OpenAI 约 0.1×，其中只有 `GPT-6.2 Astra`、`GPT-6.2 Sol`、`GPT-6.1 Sol`、`GPT-6.1 Terra` 这四个具体型号是 0.05×（不是整个 "GPT-6.x 系列"）；Anthropic/Google 各有议价。方向一致，倍数不同，收益要按目标 provider 重算。
5. **规则 C 可能是更划算的一步**。它输入 +37%、费用 −5%，因为它让"跨轮不变的内容"留在前缀里。若只做一件事，C 的性价比可能高于水位线；两者不冲突，但要分开评估。

---

## I-25 每轮 `deepcopy` 整个历史，成本随步数线性增长 [设计取舍]

- 严重度：P3
- 状态：not-an-issue
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-02`，"复制以后要加这步的内容吗"）
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — 1.6 MB 历史做一次 deepcopy 约 0.96 ms
- 涉及：`src/runtime/loop.py`（`_model_view`）

**现象**

每轮请求前都 `copy.deepcopy(messages)`，复制完整历史（含所有 tool 结果原文）。第 s 步的复制成本与该步历史总字节数成正比，整次运行近似 O(n²)，但系数远小于 I-22 的日志问题。

**证据**

```python
# src/runtime/loop.py:401
view = copy.deepcopy(messages)
```

```python
# src/runtime/loop.py:391
view = copy.deepcopy(saved['view'])
```

**影响**

- 步数多、单步输出大的运行里，纯 CPU 时间上升；
- 内存峰值约为历史的 2 倍（`messages` + `view`）；
- 目前**没有测量**，量级未知；在 100 步、单步上万 token 的配置里可能可感知，也可能相对模型延迟可忽略。

**建议修法（未实施）**

先测量，再决定是否优化：

1. 在 `_model_view` 里记录 `deepcopy` 耗时，写入 `context.prepared.stats.deepcopy_ms`；
2. 跑一次现有 100 步配置，统计其占 `total_elapsed_ms` 的比例；
3. 若占比 >5%，再考虑只复制将被修改的消息（copy-on-write）或不可变结构。

**验证方式**

- 单元测试：`deepcopy_ms` 随历史长度单调上升；
- 端到端：同一任务在优化前后，视图 `view_hash` 必须完全相同（证明不改变语义）。

**边界**

如果 I-22（日志 O(n²)）占主导，先修日志；两者叠加时，`deepcopy` 的占比会被高估。

---

## I-26 保护规则是散点集合，遮蔽不构成连续前缀 [设计取舍]

- 严重度：P3
- 状态：open
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-03`，推导 I-24 时发现）
- 审计结论（2026-11-26）：设计取舍（严重度 → P3）
- 处置：`accept` — 并入 I-24（G3）
- 涉及：`src/runtime/compact.py`（`_protected_tool_indices`）

**现象**

I-24 的推理假设"遮蔽集合是一个前缀"。实际上保护规则产生的是**散点集合**：最新失败、最近 2 条写操作结果，都可能落在很早的位置。因此被遮蔽的索引不是连续区间，视图里的"变化点"可能不止一个。

**证据**

```python
# src/runtime/compact.py:148-154
for idx in reversed(tool_indices):
    content = str(messages[idx].get("content", "") or "")
    if failed(content):
        protected.add(idx)
        break
```

```python
# src/runtime/compact.py:156-169
modified = tool_name in MODIFICATION_TOOLS or (
    rules == "v2" and tool_name == "run_command" and _command_writes_files(_command_text(messages, call_id)))
if not modified:
    continue
protected.add(idx)
```

`DEFAULT_PRESERVE_TOOLS = {"read_file"}` 在旧路径下还会额外保护所有 `read_file`（见 I-19）。

**影响**

- 缓存断点由"最早的那个变化点"决定，通常仍落在窗口边缘附近，所以 I-24 的方向性结论不变；
- 但在"旧失败被长期保护"的运行里，断点可能很早，miss 区比预期大；
- 跳变水位线（I-24 的修法）必须处理"水位线不能跨过散点保护索引"，否则会把仍需原文的内容遮掉。

**建议修法（未实施）**

1. 在 `context.prepared.stats` 里记录 `first_changed_index`（相对上一次请求），把断点变成可观测指标；
2. 水位线实现时，`W` 只能停在第一个保护索引之前，并记录 `watermark_limited_by`；
3. 评估是否把"最新失败"改成"最近 3 条里的任一条失败"，避免单条旧失败长期钉住水位线。

**验证方式**

- 离线：在 CONTEXT-SIM 模拟器里输出每步 `first_changed_index`，与命中率估算交叉验证；
- 单测：构造"很早的失败 + 大量后续成功"，断言水位线停在该失败之前，且 `watermark_limited_by="protected"`。

**边界**

这是 I-24 的实现细节约束，不是独立缺陷。如果最终不采用水位线，本条可降级为 `not-an-issue`。

---

## I-27 旧装配路径的窗口上限与准入口径退化，且与 I-19 联动 [设计取舍]

- 严重度：P3
- 状态：accepted-risk
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-04`，解释 I-19 时顺带发现）
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — G2 成员；走旧路径的两个配置都没设 max_tokens
- 涉及：`src/runtime/loop.py`（`_model_view`）、`src/runtime/window.py`（`compact_size`）、`src/runtime/context.py`（`build_context_hooks`）

**现象**

I-19 记的是 `preserve_tools` 差异。同一个 `isinstance(self.hooks, WindowPolicyHooks)` 分支还控制**另外两个参数**：窗口上限和准入估算方法。旧装配路径下这两者也退化。

**证据**

```python
# src/runtime/loop.py:422-423
limit = self.hooks.policy.max_tokens if isinstance(self.hooks, WindowPolicyHooks) else DEFAULT_WINDOW
admission = self.hooks.admission if isinstance(self.hooks, WindowPolicyHooks) else 'utf8_bytes'
```

```python
# src/runtime/window.py:19
DEFAULT_WINDOW = 131072
```

`compact_size` 也依赖同一个 `admission`，所以旧路径下 `compact_token_threshold` 的比较口径同样是 bytes/4：

```python
# src/runtime/window.py:176-178
def compact_size(self, view, tools):
    if self.compact_trigger == 'admission':
        return request_size(view, tools, 0, self.admission)['admission_input_tokens']
    return request_size(view)['estimated_input_tokens']
```

（`MicroCompactHooks` 没有 `compact_trigger` 属性，`token_threshold` 比较用的是 `estimate_tokens()`，又是一种口径，见 `compact.py:18-26`。）

**影响**

三条路径、三套口径：

| 路径 | 窗口上限 | 准入口径 | 遮蔽触发口径 |
|---|---|---|---|
| `micro_compact: true`（旧） | 固定 131072，**忽略配置** | `utf8_bytes` | `estimate_tokens()` = 内容字符/4 |
| `strategy: masking` + `max_tokens` | 配置值 | 可配 `calibrated_v1` | `request_size()` bytes/4 或 admission |
| `strategy: none`（无钩子） | `DEFAULT_WINDOW` | `utf8_bytes` | 不遮蔽 |

具体后果：

- 旧配置里写 `context.max_tokens: 200000` 是**静默无效**的——不报错，也不生效，窗口仍按 131072 判定；
- 想启用 `calibrated_v1` 或 `compact_trigger_estimate: admission` 时，会顺带把 `explicit_window` 置为真，于是钩子类也换了，**两个变量一起动**；
- "只改准入估算"这个意图在当前配置结构下无法单独实现。

**建议修法（未实施）**

1. 让旧路径也读取 `context.max_tokens`（哪怕只用于准入检查），配置与行为对齐；
2. 更彻底：删除 `MicroCompactHooks` 兼容路径，统一走 `WindowPolicyHooks`，把 `preserve_tools` 变成显式配置项；
3. 短期保留双路径的话，至少在 `build_context_hooks` 里对"配置了 `max_tokens` 却走旧路径"打告警。

**验证方式**

- 单测：`micro_compact: true` + `max_tokens: 999` → 断言要么被拒绝、要么生效，而不是静默使用 131072；
- 单测：只改 `admission_estimate` 时，断言 `preserve_tools` 的取值变化被显式记录；
- 配置扫描：遍历 `configs/**`，输出每个配置的 (钩子类, limit 来源, admission) 三元组，与上表逐行对照。

**边界**

1. 这不是"错误"，是一个**未文档化的耦合**。当前所有付费实验都走统一路径，没有历史数据受损。
2. 删除旧路径会影响 `tests/fixtures/fix1_config_hashes.json` 里的配置哈希，需要同步更新。
3. 如果保留双路径并让旧路径支持 `max_tokens`，要注意 `compact_size` 在旧路径下没有 `policy` 对象可读，需要单独传参。

---

## I-28 采集只保留头部，大输出的失败详情全丢

- 严重度：P3
- 状态：open
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-05`，"2 MB 的 pytest 输出"）
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`needs-evidence` — G4 规范条目；修法范围需扩到 command.py
- 涉及：`src/execution/collector.py`（`collect_stream`）、`src/execution/base.py`（`OutputQuotas`、`StreamCapture`）、`src/tools/command.py`（`RunCommandTool.execute` 的字符截断）

**现象**

采集层（`collect_stream`）的 `memory_buf` 只累积**前** `memory_per_stream_bytes`（64 KiB）。超出部分被丢弃，`truncated=True`。artifact 文件（`stdout.bin` / `stderr.bin`）同样只写**前** `artifact_per_tool_bytes`（1 MiB，stdout+stderr 共享）。后续的 `observation_text` 和第二层字符截断都只处理已有的 `text_preview`，不会补回尾部。

因此对超过 64 KiB 的命令输出，**尾部内容在采集阶段就已永久消失**，任何后续层都无法恢复。

**证据**

```python
# src/execution/collector.py:62-68
room_mem = quotas.memory_per_stream_bytes - len(memory_buf)
if room_mem > 0:
    take = min(room_mem, len(chunk))
    memory_buf.extend(chunk[:take])
    cap.bytes_kept_memory += take
    if take < len(chunk):
        cap.truncated = True
else:
    cap.truncated = True
```

```python
# src/execution/collector.py:106
cap.text_preview = bytes(memory_buf).decode("utf-8", errors="replace")
```

```python
# src/tools/command.py:240-241
keep = max(0, ctx.tool_output_max_chars - len(marker) - 40)
observation = body[:keep] + "\n... (output truncated)" + marker
```

关键数字：`memory_per_stream_bytes = 64 KiB`（`src/execution/base.py:11`），`tool_output_max_chars = 16,000`（`configs/rebench/*`）。**64 KiB > 16,000 字符**，所以采集层上限对"模型可见内容"从不生效——真正决定模型看到多少的是第二层的 16,000 字符截断。采集层的唯一作用是保护宿主内存与磁盘。

**影响**

1. **失败详情丢失**。pytest 的 `=== FAILURES ===`、`E   assert ...`、`FAILED tests/...` 都在输出**末尾**。超过 64 KiB 的日志，模型只能看到开头（收集/通过的部分）和 trailer 里的 `exit_code=1 status=failed`，不知道哪个测试失败、为什么失败。模型因此可能重跑更窄的命令，多一轮、多花钱。
2. **离线失败分类偏差**。读 `tool.result` 的 `output` 做归因的分析脚本同样只看到头部，失败原因标签会系统性偏差。
3. **`v2` 保护规则失效**。`_SUBSTANTIVE_FAILURE` 的六个模式（`Traceback`、`AssertionError`、`^E {3,}\S`、`FAILURES/ERRORS` 分隔线、`FAILED`、`N failed`）几乎全在尾部；头部被截断后判不出失败，于是这条结果**不会被保护**，进而被遮蔽。`v1` 不受影响，因为 trailer 里有 `status=failed`。

**建议修法（未实施）**

把"只留头部"改成"头 + 尾"双端缓冲：

```text
<前 32 KiB>

... 1,966,080 bytes omitted ...

<后 32 KiB>

[exit_code=1 status=failed truncated=true bytes_seen=2097152 bytes_kept=1048640 ...]
```

要点：

1. `collect_stream` 的 `memory_buf` 换成双端结构（参考 Codex 的 `HeadTailBuffer` 思路：保留首尾各约一半，丢弃中间），`bytes_kept_memory` 仍按实际保留量计；
2. 切尾时**按行边界对齐**，避免切在多字节 UTF-8 序列或行中间（现有 `decode(errors="replace")` 会产生替换字符）；
3. 省略标记必须写清"省略了多少字节"，否则模型无法判断该不该重跑更窄的命令；
4. trailer 位置不变（永远在最后），保证 `exit_code` / `truncated` 不丢；
5. artifact 侧可选：仍只留 1 MiB，但改成首尾各 512 KiB，使证据也覆盖失败摘要。

改动要落在**两处**，缺一不可：

1. `src/execution/collector.py` + `src/execution/base.py`（`StreamCapture` 增加 `tail_preview`）——解决 64 KiB 采集上限；
2. `src/tools/command.py` 的 `body[:keep]` ——**这一处审计指出台账漏了**：即使采集层保留了尾部，16,000 字符截断仍会把尾部切掉，模型可见门槛是 16,000 字符而不是 64 KiB。

`loop.py` / `window.py` 不需要动。

**验证方式**

1. 单测（离线）：构造 2 MiB 输出流，断言 `bytes_kept_memory <= memory_per_stream_bytes`、`text_preview` 同时包含第一行和最后一行标记、中间有省略标记且省略字节数 = `bytes_seen - bytes_kept_memory`；
2. 端到端：跑 `python -c "print('x'*100000); print('FAILED tests/test_a.py::test_b')"`，断言模型可见 observation 里同时有大量输出证据和 `FAILED` 行；
3. 回归：`tests/test_docker_execution.py`、`tests/test_tool_errors.py` 中依赖 `text_preview` 前缀的断言需要确认；
4. 指标：改前/改后在同一批轨迹上统计"tool 结果里是否出现失败关键词"，作为"失败可见率"的代理指标。

**边界**

1. **只改采集层不改变上下文花费上限**：`tool_output_max_chars=16,000` 仍是模型可见字符的天花板。这条修的是**信息质量**，不是信息量。
2. head+tail 会让"开头很长、结尾很短"的正常输出略增 token（多保留几 KiB 尾巴），但仍在 16,000 字符以内。
3. **不能简单提高上限**（64 KiB → 1 MiB）：会直接增加每轮输入 token，且与 I-24 的缓存结论冲突。正确方向是"同样预算内选更好的片段"。
4. Codex 的 `HeadTailBuffer` 是第三方对仓库的分析结论，不是官方文档承诺；引用时需标注来源性质。

---

## I-29 `edit_file` 与 `search_replace` 对多处匹配处理相反，前者静默改第一处

- 严重度：P2
- 状态：open
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-06`，对照 Claude Code 三道编辑检查）
- 审计结论（2026-11-26）：成立（严重度 → P2）
- 处置：`fix-scheduled` — G6 规范条目；35 次 schema 失败全是参数名混用
- 涉及：`src/tools/edit.py`（`EditFileTool.execute`）、`src/tools/patch.py`（`SearchReplaceTool.execute`）、`src/tools/container_files.py`（`FILE_CODE`）

**现象**

两个写工具接受几乎相同的参数，但对"旧串出现多次"给出**相反**处理：

| 工具 | 0 次 | 1 次 | N≥2 次 |
|---|---|---|---|
| `search_replace` | 失败 | 成功 | **失败**，要求唯一 |
| `edit_file` | 失败 | 成功 | **静默替换第一处** |

两套实现（host 与 container）都是这个行为，且两个工具在所有付费配置里同时启用。

**证据**

```python
# src/tools/edit.py:85
new_content = content.replace(old_str, new_str, 1)     # ← 不检查 count
```

```python
# src/tools/patch.py:68-81
count = content.count(search)
if count == 0:
    return ToolResult(..., error=f"Search string not found in {raw_path}")
if count > 1:
    return ToolResult(..., error=f"Search string found {count} times — must be unique. Use more context.")
```

```python
# src/tools/container_files.py:66-69
if name in ('edit_file','search_replace'):
    old=p['old_string'] if name=='edit_file' else p['search']
    new=p['new_string'] if name=='edit_file' else p['replace']
    if old not in content: raise ValueError('search string not found')
    if name=='search_replace' and content.count(old)!=1: raise ValueError('search must be unique')
    content=content.replace(old,new,1)
```

**实测频率（fix15，180 个已完成运行，全部 Docker 模式）**

| 工具 | 调用数 | 失败数 | 失败率 |
|---|---|---|---|
| `run_command` | 6,739 | 393 | 5.8% |
| `read_file` | 1,180 | 2 | 0.2% |
| `search_replace` | 488 | 11 | 2.3% |
| `search_code` | 430 | 0 | 0.0% |
| `list_dir` | 206 | 1 | 0.5% |
| `edit_file` | 165 | 0 | 0.0% |
| `write_file` | 46 | 4 | 8.7% |
| 合计 | 9,254 | 411 | 4.4% |

`search_replace` 的 11 次失败**全部是 `search string not found`，唯一性冲突 0 次**。所以这条不是"高频事故"，而是"低频但静默"。

同时有一个测量盲区：`edit_file` 不做唯一性检查，因此**它的 165 次调用里有多少次是多义的，无法从事件日志观测**。要回答这个问题需要文件快照，而 `runs/fix15/*/workspace/` 在运行结束后已被清空，无法回溯。

**影响**

1. **静默改错位置**。`edit_file` 在多义时不报错，模型得到 `Replaced 1 occurrence in <path>`，会认为修改成功。这类错误不进 `tool_failures`，也不出现在任何"失败分析"里，只能靠最终测试偶然发现。
2. **两个工具语义不一致，模型无法预期**。同一模型在不同轮次可能选不同工具，行为差异不来自任务，而来自工具选择，污染 A/B 归因。
3. **与 I-04 共同作用**。两个工具都标 `IDEMPOTENT_WRITE`，若未来按 `side_effect` 做重试/并行，这两个都不可靠。

**建议修法（未实施）**

三选一，按侵入性排序：

1. **删掉 `edit_file`，只保留 `search_replace`**（最彻底）。代价：少一个"改第一处"的便利，换取语义单一。
2. **给 `edit_file` 加唯一性检查**，与 `search_replace` 对齐。代价：`edit_file` 变成别名，可进一步合并。
3. **给两个工具都加 `replace_all` 布尔参数**（对齐 Claude Code 的显式出口）：默认要求唯一，`replace_all=true` 时显式全替换。这同时解决"批量重命名要改 20 次"的痛点。

无论选哪个，`FILE_CODE` 里的对应分支要同步改，否则 host 与 container 行为再次分叉。

**验证方式**

1. 单测（host）：同一行出现 3 次，`edit_file` 必须失败（修法 2/3）或工具不存在（修法 1）；
2. 单测（container）：同一用例走 `docker_linux` 路径，断言错误码与 host 一致（当前措辞不同，见 I-30）；
3. 回归：`tests/test_tools.py` 中若有断言 `edit_file` 成功替换第一处的用例，需要随修法更新。

**边界**

1. 这条**不是"改错了代码"的既有证据**。fix15 里 `edit_file` 0 失败，最终解出率也没有可用归因把失败连到它。它是一条**潜在**的正确性缺口。
2. 修法会改变模型可用工具集，属于**实验变量变更**，必须单独成组测试，不能混进正在进行的对比。
3. 若决定保留 `edit_file`，至少应在工具描述里强调"存在多处时会改第一处，请用 `search_replace` 保证唯一"——目前描述只说 "Does NOT require the match to be unique"，没说后果。

---

## I-30 Docker 下文件工具的语义错误全部塌陷成 `nonzero_exit`

- 严重度：P2
- 状态：fixed
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-07`，统计 fix15 工具错误分布时发现）
- 审计结论（2026-11-26）：部分成立（严重度 → P2）
- 处置：`fix-scheduled` — G1 成员；数据有 2 处需修正
- 修复（2026-11-26）：G1 同组已修（I-06 / I-15 / I-30 / I-33 一次完成）。新增 `src/tools/error_codes.py`：host 与 container 共用一套语义码 （`path_denied` / `not_found` / `not_a_directory` / `is_a_directory` / `file_too_large` / `dir_entry_limit` / `search_not_found` / `search_not_unique` / `decode_error` / `permission_denied` / `policy_block`）。`ContainerFileTool` 与容器版 `search_code` 在结果为 `nonzero_exit` 时，用 `classify_rpc_failure` 读 RPC 程序 stderr 的最后一行异常，映射回语义码并替换 `error_message`；容器程序 `FILE_CODE` 本身未改（避免影响 py3.6 镜像）。验证：`tests/test_g1_error_codes.py`（55 条，含真实 Docker 29.8.2 下 10 个用例 host/container `error_kind` 逐一相同，以及用真实容器 stderr 做 fixture 的无 Docker 版本）；fix15 离线重放 `scripts/analysis/g1_fix15_replay.py` → `docs/analysis/g1-fix15-replay.json`：180 个 session、18 个文件工具失败由 `nonzero_exit` 全部映射为 `search_not_found` 11 / `path_denied` 5 / `not_found` 2，残留 0；`policy_blocks` 旧 0 → 新 5（即 5 次 path denied）。**口径：failure classification v2，与 fix15 断代**——`error_kind` 取值集合与 `policy_blocks` 计数都变了，失败分布不可跨批直接比较
- 涉及：`src/tools/container_files.py`（`ContainerFileTool.execute`、`FILE_CODE`）、`src/execution/base.py`（`ExecutionResult.error_message`）

**现象**

`docker_linux` 下所有文件工具都被 `ContainerFileTool` 包装，实际执行容器内一段 Python（`FILE_CODE`）。`FILE_CODE` 用 `raise ValueError(...)` 表达业务错误，于是进程非零退出，`ExecutionResult` 把它归类为 `error_kind="nonzero_exit"`、`error_message="exit_code=1"`。

结果是：`not found` / `search must be unique` / `file size limit` / `path denied` / `directory entry limit` 全部变成同一个错误类型，真正的信息只剩 `output` 里的一段 Python traceback。

**证据**

统计 fix15 全部 180 个会话的 `tool.result` 失败事件（已还原 101 条 artifact 事件）：

| 工具 | `error_kind` | 次数 |
|---|---|---|
| `run_command` | `nonzero_exit` | 382 |
| `run_command` | `tool_timeout` | 11 |
| `search_replace` | `nonzero_exit` | **11** |
| `write_file` | `nonzero_exit` | **4** |
| `read_file` | `nonzero_exit` | **2** |
| `list_dir` | `nonzero_exit` | **1** |

**在 `tool.result` 事件里没有** `invalid_json`、`schema`、`unknown_tool`、`batch_blocked`、`policy_block`、`context_overflow`，18 次文件工具失败全部被归成 `nonzero_exit`。

**但审计纠正了这一点**：fix15 实际有 **35 次 `schema` 和 2 次 `batch_blocked`**。它们不产生 `tool.result` 事件，只出现在 `state.saved` 的逐步记录里，所以按 `tool.result` 聚合看不到。

而这 18 次的真实原因（从 `output` 里的 Python 异常还原）是四类完全不同的问题：

| 真实原因 | 次数 | 本应是 |
|---|---|---|
| `ValueError: search string not found` | 11 | `not_found`（可让模型改参数） |
| `ValueError: path denied` | 5（`write_file` 4 + `read_file` 1） | `policy_block`（不可重试） |
| `FileNotFoundError: ...` | 2（`list_dir` 1 + `read_file` 1） | `not_found` |

单条失败事件的实际形态：

```text
status: failed   error_kind: nonzero_exit   error: 'nonzero_exit'
output: "[stderr]\nTraceback (most recent call last):\n  File \"<string>\", line 57, in <module>\nValueError: search string not found\n..."
```

```python
# src/tools/container_files.py:105-111
result = await self.backend.execute(request)
output = result.observation_text(self.observation_bytes_kept)
...
return ToolResult(ctx.call_id, self.name, result.status.value=="succeeded", output,
    error=result.error_message, status=RunCommandTool._map_status(result.status),
    error_kind=result.error_kind, ...)
```

`error_kind` 直接来自执行后端，没有做"容器内业务错误 → 工具语义错误"的翻译。

**影响**

1. **指标失真**。任何按 `error_kind` 聚合的分析（失败类型分布、`policy_blocks`、错误码统计）在 Docker 模式下都只剩 `nonzero_exit` 一类，无法区分"文本没找到"和"唯一性冲突"和"路径被拒"。而这些恰是编辑类失败的主要形态。
2. **模型看到的是 traceback**。`ValueError: search string not found` 出现在 `[stderr]` 里，前面有 Python 栈帧，后面还有 `[exit_code=1 ...]` 与 `Error: nonzero_exit`。信息虽在，但噪音大，且**实现细节（`FILE_CODE` 的行号）泄漏进上下文**。
3. **host 与 container 行为分叉**。同一个 `search_replace`，host 回 `Search string found 3 times — must be unique. Use more context.`，container 回 `ValueError: search must be unique`。措辞、结构、是否有 hint 都不同，跨模式对比会出现"工具质量差异"的假象。
4. **重试/熔断策略失去依据**。判断"这个错误可重试吗"需要错误码；`nonzero_exit` 既可能是瞬时问题也可能是永久问题。

**建议修法（未实施）**

在容器与宿主之间建立**结构化返回**，而不是靠退出码：

1. `FILE_CODE` 改为始终输出一行机器可读结果（如 `print(json.dumps({"ok": false, "code": "search_not_found", "message": ...}))`）并正常退出，或输出带固定前缀的一行；
2. `ContainerFileTool.execute` 解析该结果，映射成 `ToolResult(error_kind=<语义码>, error=<可操作消息>)`；
3. 语义码集合固定（建议：`path_denied` / `file_too_large` / `dir_entry_limit` / `not_found` / `search_not_found` / `search_not_unique` / `decode_error`），与 host 实现共用一份常量；
4. 失败时不要把 traceback 原文放进模型可见输出；改为 `code=...; message=...`，必要时附一行"容器内错误，勿重试相同参数"。

**验证方式**

1. 表驱动单测：对 7 个语义码各构造一个用例，走 `docker_linux` 路径，断言 `error_kind` 等于预期码，且 `output` 不含 `Traceback`；
2. 一致性测试：同一用例分别走 host 与 container，断言 `error_kind` 相同（消息文本可有差异）；
3. 指标回归：重跑一小批后，断言失败分布的 `error_kind` 至少出现 3 种不同取值（而非只有 `nonzero_exit`）。

**边界**

1. 这条**不改变模型的可见内容量**，只改变其结构与可归因性。
2. 若 `FILE_CODE` 改成总是退出码 0，要注意 `ExecutionStatus` 的判定依赖退出码（`src/execution/local.py` 里的 `exit_code not in (0, None)`）。需要同时引入"结构化失败"通道，不能只改退出码。
3. 与 I-06（结构化错误码）是同一族问题，但这条更具体：**它指出在 Docker 模式下连原有的 `ToolStatus` 区分都丢失了**。修 I-06 时应把这条当作前提。

---

## I-31 `ContainerFileTool` 用前缀切片截断，丢掉 observation 的尾部 meta

- 严重度：P3
- 状态：open
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-08`，读 `container_files.py` 时发现）
- 审计结论（2026-11-26）：成立（严重度 → P3）
- 处置：`fix-scheduled` — G4 成员
- 涉及：`src/tools/container_files.py`（`ContainerFileTool.execute`）、对照 `src/tools/command.py`（`RunCommandTool.execute`）

**现象**

`RunCommandTool` 的字符截断会**保留尾部 trailer**（`exit_code` / `truncated` / `bytes_seen`），但 `ContainerFileTool` 是裸的前缀切片，trailer 位于末尾，因此会被切掉。

**证据**

```python
# src/tools/container_files.py:107-108
if ctx.tool_output_max_chars is not None and self.name != "read_file":
    output = output[:ctx.tool_output_max_chars]
```

对照 `command.py` 的做法（保留最后一个方括号行）：

```python
# src/tools/command.py:229-241
marker = ""
if "\n[" in observation:
    parts = observation.rsplit("\n[", 1)
    if len(parts) == 2:
        marker = "\n[" + parts[1]
        body = parts[0]
...
keep = max(0, ctx.tool_output_max_chars - len(marker) - 40)
observation = body[:keep] + "\n... (output truncated)" + marker
```

**影响**

- 当前实际影响很小：`write_file` / `edit_file` / `search_replace` / `list_dir` 的输出都很短（`file updated`、`Replaced 1 occurrence...`），远小于 16,000 字符，不会触发截断。
- 但它是一条**不一致**：一旦这些工具将来返回长输出（比如 `list_dir` 列 2048 个文件已接近上限、或新增 diff 类工具），模型会丢失 `exit_code` / `truncated` 元信息，而 `run_command` 不会。
- `read_file` 被排除在这条路径外（它用 `FILE_CODE` 内的 `char_limit` 自处理，trailer 由 `observation_text` 追加在末尾）。

**建议修法（未实施）**

把 `command.py` 的"保留尾部方括号行"逻辑抽成共用函数（如 `truncate_preserving_trailer(text, limit)`），`ContainerFileTool` 与 `RunCommandTool` 都调用它。这是纯重构，对短输出无行为变化。

**验证方式**

- 单测：构造 20,000 字符的 `list_dir` 输出，断言截断后仍包含 `[exit_code=...` 行；
- 一致性：同一构造分别走 host 与 container，断言截断后的尾部标记相同。

**边界**

如果 `tool_output_max_chars` 小于 trailer 本身长度（约 120 字符），任何方案都无法同时保留内容与 trailer。此时应优先保留 trailer 并只留极少量内容，或直接报"输出过长"。

---

## I-32 截断后没有把原件位置告诉模型，且 artifact 在两种模式下都不可达

- 严重度：P3
- 状态：open
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-09`，Codex / Claude Code 输出处理对照）
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`needs-evidence` — fix15 只截断 33 次，需求小
- 涉及：`src/tools/base.py`（`ToolResult.to_message`）、`src/runtime/session.py`（`record_result`）、`src/tracing/artifacts.py`（`publish`）

**现象**

超限输出会被存成 artifact（`session/artifacts/<sha256>`，事件里带 ref），但**模型可见的 `tool` 消息里没有任何指向它的信息**。`ToolResult.to_message()` 只拼接 `output` 和 `Error:`。

对照 Claude Code（二手资料）：它把完整输出写到会话目录的 `tool-results/<tool_use_id>.txt`，并在结果里返回该路径，模型可用 Read 工具自行取回。

**证据**

```python
# src/tools/base.py:83-105
if self.status == ToolStatus.SUCCEEDED and self.success:
    content = self.output
else:
    parts = [self.output, f"Error: {self.error}"]
    content = "\n".join(parts)
return {"role": "tool", "tool_call_id": self.call_id, "content": content}
```

`_artifacts` 只存在于事件 payload：

```python
# src/runtime/session.py:265-270
ref = self.artifacts.publish(path.read_bytes())
payload.setdefault("_artifacts", []).append(ref)
...
self.append("tool.result", payload, ...)
```

而且两种执行模式下，模型都读不到它：

- host 模式：artifact 在 `session/artifacts/`，不在 `workspace_root` 内，`Sandbox.resolve` 会拒绝；
- Docker 模式：artifact 在宿主，容器内 `/workspace` 看不到。

**影响**

- 模型在"输出被截断"时**无法主动取回完整内容**，只能重跑更窄的命令（可能重复计费）或放弃。
- 这削弱了 I-28 的严重性判断：如果模型能取回原件，head-only 的代价会小很多；反之，head-only + 不可取回，两个缺陷叠加。
- 也说明 §4.2 里的"外部化"目前只对宿主成立，不是模型可用的通道。

**建议修法（未实施）**

在截断/超限时追加一行，给出**模型可达**的位置：

```text
[full output omitted: 2,097,152 bytes; artifact=<id>]
```

前提与约束：

1. **先定义"模型可见的 artifact 通道"**：只读工具、挂载进容器、或复制进 workspace，三选一；
2. 如果选"只读工具"，要处理权限（只能读本次会话的 artifact，不能读任意路径）；
3. 如果选"挂载"，要评估容器启动参数与配额；
4. 在通道存在之前，不要只把路径塞进上下文——那只是装饰性字符串。

**验证方式**

- 若实现"只读 artifact 工具"：单测断言模型能用标识取回完整输出，且该读取不进入上下文（除非模型主动请求）；
- 若实现"挂载进容器"：在容器内跑 `ls /artifacts` 断言可见；
- 无论哪种：断言截断提示里给出的标识**确实可解析**。

**边界**

1. 这条**目前标 needs-verification**：需要先确认"给模型取回能力"在 Docker + 沙箱约束下是否值得做。若答案是"不做"，则应反过来明确：模型只应看到摘要，取回不是设计目标——那就把 I-28 的头+尾双端保留作为唯一补偿。
2. 不要把它记成"和 Claude Code 的差距"就完事：Claude Code 是单机进程、文件系统即边界；本项目有容器边界与 `Sandbox` 路径限制，直接照搬会给出无效路径。

---

## I-33 Docker 下 `path denied` 变成 `nonzero_exit`，`policy_blocks` 完全漏计

- 严重度：P2
- 状态：fixed
- 首次记录：2026-11-24
- 来源：2026-11-24 子会话（原 `C-11`，从 I-30 的 18 次失败里分解出来）
- 审计结论（2026-11-26）：部分成立（严重度 → P2）
- 处置：`fix-scheduled` — G1 成员
- 修复（2026-11-26）：G1 同组已修（I-06 / I-15 / I-30 / I-33 一次完成）。新增 `src/tools/error_codes.py`：host 与 container 共用一套语义码 （`path_denied` / `not_found` / `not_a_directory` / `is_a_directory` / `file_too_large` / `dir_entry_limit` / `search_not_found` / `search_not_unique` / `decode_error` / `permission_denied` / `policy_block`）。容器内 `path denied` 现映射为 `error_kind=path_denied`，`policy_blocks` 只按 `error_kind ∈ {policy_block, path_denied}` 计数（host 与 Docker 一致）。fix15 重放：5 次 path denied（write_file 4、read_file 1）全部计入策略拦截，`policy_blocks` 0 → 5。**口径：failure classification v2，与 fix15 断代**——`error_kind` 取值集合与 `policy_blocks` 计数都变了，失败分布不可跨批直接比较
- 涉及：`src/tools/container_files.py`（`FILE_CODE`、`ContainerFileTool.execute`）、`src/runtime/loop.py`（`policy_blocks` 计数）

**现象**

I-30 指出文件工具错误全部塌陷成 `nonzero_exit`。这条是它在**指标侧**的具体后果：`policy_blocks` 在 Docker 模式下对路径拒绝**完全不可见**。

**证据**

计数逻辑（I-15 已记过双计/漏计，这里是新的一侧）：

```python
# src/runtime/loop.py:1177-1181
if not tr.success:
    tool_failures += 1
    if tr.error and "policy" in tr.error.lower():
        policy_blocks += 1
    if tr.error_kind == "policy_block":
        policy_blocks += 1
```

容器路径拒绝时：

- `error = "nonzero_exit"` → 不含 `"policy"`；
- `error_kind = "nonzero_exit"` → 不等于 `"policy_block"`；
- 真实原因 `ValueError: path denied` 只在 **`output`** 里。

所以两个条件都不命中，`policy_blocks` 加 0。

fix15 实测：**5 次真实的路径拒绝**（`write_file` 4 + `read_file` 1），全部被记为普通工具失败，`policy_blocks` 计为 0。

**影响**

1. **"策略拦截了多少次"这个指标在 Docker 模式下恒为 0**（至少对文件工具）。而 fix13/14/15、unleash、cr2、b0 全部是 `docker_linux`。
2. 任何"收紧策略的代价/收益"的分析都建立在这个计数上（`PROJECT-OVERVIEW` 明确把它列为可对比指标）。在 Docker 模式下它失效。
3. 与 I-15 叠加：host 模式下命令拒绝**双计**、路径拒绝**漏计**；Docker 模式下路径拒绝**全漏**，而命令拒绝走 `run_command` 仍是 `policy_block`（`RunCommandTool` 直接构造 `ToolResult(error_kind="policy_block")`，不经过容器错误传递）。所以同一个指标在两种模式下语义不同。

**建议修法（未实施）**

修法同 I-30（容器返回结构化 `code`），然后：

1. 把 `policy_blocks` 的计数改成只认结构化码（`error_kind in {"policy_block", "path_denied", ...}`），删掉字符串匹配；
2. 若希望保留历史可比性，同时输出两个计数：`policy_blocks`（旧口径，仅 host）与 `policy_blocks_v2`（新口径，含容器）；
3. 在报告里注明口径切换点。

**验证方式**

- 构造一次容器内 `read_file("../../etc/passwd")`，断言 `error_kind == "path_denied"` 且 `policy_blocks == 1`；
- 回归：fix15 的 5 次 path denied 在新口径下应计为 5 次策略拦截（可在重放/重新解析时验证，不需重跑模型）。

**边界**

1. 这条**不改变模型看到的内容**（`path denied` 仍在 output 里，模型能读到），只影响指标。
2. 修改 `error_kind` 会改变失败分类分布，任何跨版本对比都要标注。
3. 若 I-30 修成"容器错误结构化"，这条会自动解决一半（`error_kind` 正确），但 `policy_blocks` 的计数条件仍需单独改。

---

## I-34 `reap_on_timeout` 默认 False 且无配置开启：工具超时后进程不被回收

- 严重度：P1
- 状态：fixed
- 首次记录：2026-11-24
- 来源：沙箱讲义 7.2.8
- 审计结论（2026-11-26）：成立（严重度 → P1）
- 处置：`fix-now` — 已用 Docker 实测；只改配置
- 修复（2026-11-26）：不原地改历史配置（保持与 fix13/14/15 运行的 config_hash 逐字节一致），新增 `configs/rebench/fix15-{e-new,n,u-new}_reap.yaml`，与原文件只差 `docker_reap_on_timeout: true`；已确认 `scripts/run_swe_task.py` 把该值传给 `clean_backend`。这些变体改变 capabilities → `runtime_fingerprint`，不能 resume 原配置的 session；下一批用 `_reap` 变体跑时，报告需注明"本批起启用 reap"。默认值仍为 False
- 涉及：`src/execution/docker.py`（`DockerExecutionBackend.__init__`、`execute`、`_settle_exec`、`_reap_exec`）

**现象**

`reap_on_timeout` 默认 `False`；全仓库 `configs/**` 没有任何一处设置 `docker_reap_on_timeout`（已 grep 确认）。

后果链：

1. `execute()` 里 `exec_id = uuid.uuid4().hex if self.reap_on_timeout else None` → 为 `None`；
2. 工具超时 → `kind="tool_timeout"`；
3. `_settle_exec` 对 `tool_timeout` **故意不关容器**（模型还要看超时结果、loop 还要导出工作区）；
4. `_reap_exec` 的前置条件是 `if exec_id and kind in (...)` → 不成立，**不 reap**；
5. 那条超时命令的进程继续在容器里跑，继续吃 CPU / 内存 / pids / 输出配额。

**证据**

```python
# src/execution/docker.py:402-404
exec_id = uuid.uuid4().hex if self.reap_on_timeout else None
if exec_id:
    env["HARNESS_EXEC_ID"] = exec_id
```

```python
# src/execution/docker.py:366-367
if exec_id and kind in ("tool_timeout", "user_cancelled") and self.active and not self.closed:
    await self._reap_exec(exec_id, kind)
```

```python
# src/execution/docker.py:368-372
if kind and kind not in ("tool_timeout", "user_cancelled"):
    await self.close()
```

**影响**

- 一条超时的 `pytest`、`sleep`、`yes`、编译任务会在容器里持续运行，后续步骤的**计时、输出配额、pids 余量**都被污染。
- 在 100 步上限的配置下，这种污染会累积：第 10 步超时的进程可能影响第 90 步的测量。
- 失败归因变难：后面的超时可能是"前面遗留进程抢资源"造成的，但 trace 里看不出来。
- 更隐蔽的一种：超时命令仍在往 stdout 写，而对应 pipe 的 collector 已经停了，写入方可能阻塞在写满的管道上，永久占着 pids。

**建议修法（未实施）**

二选一：

1. 默认值改成 `True`（在 `configs/docker.yaml` 显式写明），让超时命令的进程按 `HARNESS_EXEC_ID` 被 SIGKILL；
2. 或者在 `tool_timeout` 时**无条件**执行 `_reap_exec`，不再依赖开关——因为"超时"本身就意味着"这条命令不该继续跑"。

推荐 2 作为默认行为，1 作为可关闭的逃生门。另外建议在 `context.prepared` 或 `lifecycle` 里记录 `reaped_count`，让"这一步杀掉了几个遗留进程"成为可观测指标。

**验证方式**

- 单测（不需要真 Docker）：注入假的 `_ok`/`_reap_exec`，断言 `kind="tool_timeout"` 时 `_reap_exec` 被调用一次。
- 集成（有 Docker）：跑 `sh -c 'sleep 600 & sleep 600'` 设 1s 超时，断言容器内 `ps` 看不到残留进程；再断言容器仍然 active。
- 回归：`tests/test_docker_execution.py` 中依赖"超时后容器仍在"的用例。

**边界**

1. 并不是所有场景都该杀：模型可能故意跑后台任务（`nohup ... &`）然后继续工作。但当前项目里没有"后台任务"工具，`run_command` 的语义是"同步执行并返回"，所以超时即终止是自洽的。
2. `REAP_CODE` 只能找到继承了 `HARNESS_EXEC_ID` 的进程；`env -i` 之后 fork 的查不到。这条能力的边界要写进文档。

---

## I-35 判分 receipt 路径在容器 `/tmp` 可写，候选代码可覆盖伪造

- 严重度：P1
- 状态：open
- 首次记录：2026-11-24
- 来源：沙箱讲义 8.3
- 审计结论（2026-11-26）：部分成立（严重度 → P1）
- 处置：`fix-scheduled` — G5 成员；仅作评测时 P2，作为 RL 奖励才是 P1
- 涉及：`src/eval/image_grader.py`（`ImageGrader._run`）、`scripts/preflight_a5_repo_baseline.py`（`PYTEST_OBSERVER` 写入 receipt）

**现象**

判分流程是：

1. 容器内跑 `/tmp/a5-runner.py`（宿主上传的 runner）；
2. runner 把 JSON receipt 写到 `/tmp/a5-pytest-receipt.json`；
3. `execute()` 结束；
4. 宿主用 `docker exec ... read_bytes()` 把 receipt 读回来并 `json.loads`。

而 `/tmp` 是 tmpfs、`mode=1777`、**可写**，候选代码也是在**同一个容器**里、**同一个 pytest 进程内**被 import 的。所以候选代码可以在 import 时或 teardown 时把 receipt 覆盖成"全部通过"。

**证据**

```python
# src/eval/image_grader.py:252-258
execution = await backend.execute(request)
result["execution_status"] = execution.status.value
raw = await backend._ok(
    "exec", backend.name, python_bin, "-I", "-S", "-c",
    "from pathlib import Path; import sys; p=Path('/tmp/a5-pytest-receipt.json'); sys.stdout.buffer.write(p.read_bytes())",
    limit=16 * 1024**2,
)
result["receipt"] = json.loads(raw)
```

现有防护只有 `score_receipt` 的"必须完整"（`missing` 检查）。一份伪造的**完整** receipt（所有 F2P/P2P 都写 passed）可以通过。

**影响**

- 这是最直接的一类奖励欺骗：不需要改测试，只需要在 teardown 写一个文件。
- 因为它发生在容器内、判分容器里，除非 receipt 通道本身不可被候选写，否则无法靠"事后检查"发现。
- 目前**没有证据**表明已经发生过（fix15 的通过率分布不支持"大量伪造"），所以标 `needs-verification`，而不是"已发生"。

**建议修法（未实施）**

按成本从低到高：

1. **换通道**：runner 把 receipt 写到 stdout（用一段带随机前缀的标记包起来），宿主只解析标记段。仍然难防"候选也打印一段标记"，但至少不是可写的确定路径；
2. **换位置**：宿主创建一个**只读挂载**的目录（`--mount type=bind,src=<host tmp>,dst=/receipt,readonly`）给 runner 写，候选没有写权限。这是最直接有效的，代价是多一个挂载点；
3. **双通道交叉验证**：receipt 走文件，同时把每个 node 的 outcome 逐行打到 stdout，宿主比对两者一致才采信。伪造者要同时改两处，成本上升但不为零；
4. **不可信声明**：如果都不做，就在报告里明确"判分假定候选代码不主动伪造 receipt"，并把它列为已知边界。

注意：签名/HMAC 这类方案在**同容器**里通常无效——候选能读环境变量、能读密钥文件。真正的隔离必须来自挂载权限或进程边界。

**验证方式**

- **修正**：审计指出原来的负面测试会得出**假阴性**——runner 在 `pytest.main` 返回之后才写 receipt，`pytest_sessionfinish` 里的覆盖会被冲掉。真正可行的两条路径：

1. 进程内改 `sys.modules['__main__'].receipt['reports']`；
2. 留后台进程，等 runner 退出后再写文件（与 I-34 叠加：判分容器同样不回收进程）。

断言**当前实现会采信**这份伪造结果，以此记录事实。
- 修法 2 之后：同一用例必须失败（写 `PermissionError`），且判分回落到真实结果。
- 修法 3 之后：同一用例必须因"两通道不一致"被判 `invalid`。

**边界**

1. 这不是"必然被利用"的漏洞，而是一条**结构上可行**的路径。是否投入修，取决于你把"内部模型不会故意作弊"当成假设还是风险。
2. 如果你把候选代码当成"可能被污染"的（比如来自不可信第三方 patch），这条就必须修；如果候选只是自己模型的输出，优先级可以降。

---

## I-36 rebench 判分路径只“标记”配置改动（如新增 `conftest.py`），不拒绝

- 严重度：P2
- 状态：open
- 首次记录：2026-11-24
- 来源：沙箱讲义 8.3
- 审计结论（2026-11-26）：成立（严重度 → P2）
- 处置：`fix-scheduled` — G5 规范条目
- 涉及：`src/eval/image_grader.py`（`CONFIG_NAMES`、`touched_kinds`）、`src/workspace/policy.py`（`CapturePolicy.frozen_names`）

**现象**

workspace-v1 有 `frozen_names = {"conftest.py","sitecustomize.py","usercustomize.py","setup.py"}`，改了就判失败。但 rebench 的 `image_grader` 路径没有等价约束：`CONFIG_NAMES` 只用于 `touched_kinds()` 做**分类统计**，不参与 `solved` 判定。

**证据**

```python
# src/eval/image_grader.py:60
CONFIG_NAMES = {"conftest.py", "setup.cfg", "setup.py", "pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg"}
```

```python
# src/eval/image_grader.py:118-125（touched_kinds：只分类）
def touched_kinds(paths: list[str]) -> dict:
    tests, configs = [], []
    for name in paths:
        base = Path(name).name
        if base in CONFIG_NAMES or base == "conftest.py":
```

```python
# src/eval/image_grader.py:205-208（结果里只是附加字段）
changed = list(((delta or {}).get("changed") or {}).keys()) + list((delta or {}).get("deleted") or [])
result.update(touched_kinds(changed))
```

**影响**

- 候选新增/修改 `conftest.py`，可以 `pytest.skip`、改 fixture、改断言、甚至 monkeypatch `pytest` 的收集逻辑。结果是"被记录的配置改动"，但 `solved` 仍然按 receipt 判。
- 同样适用于 `pytest.ini` / `tox.ini` / `setup.cfg`：可以改 `addopts`、`testpaths`、`filterwarnings`。
- 与 I-35 叠加时更严重：改配置造成的假通过，不会在 `error_kind` 或 `solved` 上留下痕迹。

**建议修法（未实施）**

1. **判失败**：若 `changed`/`deleted` 含 `CONFIG_NAMES`，直接 `solved=False`（与 workspace-v1 对齐）。最简单，也最符合"只改源码"的评测语义。
2. **或者白名单**：只允许候选改 `editable_root` 下的 `.py`；其余任何改动都记 `unsupported_change` 并判失败。
3. 若某些任务确实需要改配置（例如依赖变更），把它做成**显式的任务元数据**（`allowed_config_changes`），而不是默认放开。

**验证方式**

- 单测：delta 里含 `conftest.py` 改动 → 断言 `solved=False` 且 `touched_kinds["configs"]` 非空（保留诊断信息）。
- 回归：确认现有 rebench 结果里没有任务的 gold patch 需要改 `conftest.py`（有的话要单独放行）。

**边界**

SWE-bench 的某些真实修复确实会改 `setup.py` / `pyproject.toml`（加依赖、改打包）。所以"一刀切拒绝"会误伤。建议先统计历史 gold patch 里有多少改这些文件，再决定是"拒绝"还是"要求声明"。

---

## I-37 `docker_network: bridge` 无域名策略，但 capability 仍声明 `network_control=true`

- 严重度：P3
- 状态：accepted-risk
- 首次记录：2026-11-24
- 来源：沙箱讲义 5.4
- 审计结论（2026-11-26）：设计取舍（严重度 → P3）
- 处置：`accept` — 所有配置都是 docker_network: none
- 涉及：`src/execution/docker.py`（`__init__` 的 `network` 校验、`capabilities`）

**现象**

`network` 只接受 `none` 或 `bridge`。`bridge` 模式下没有代理、没有域名 allowlist、没有 DNS 分类，等于**完全放开出网**。而 `capabilities` 里仍写 `network_control=True`。

**证据**

```python
# src/execution/docker.py:162-163
if network not in ("none", "bridge"):
    raise ValueError("network must be none or bridge; no domain allowlist is implied")
```

```python
# src/execution/docker.py:186-188
caps = dict(profile=self.profile, platform=self.platform, image=self.image,
    context=self.context, cancel=True, filesystem_isolation=True, network_control=True,
    network_default=self.network, resource_limits=True, complete_isolation=False,
```

另外 `start()` 的 inspect 复核只检查挂载**类型**是 tmpfs，不检查 tmpfs 的 **size**；daemon 层面若改了 size，不会被发现。

**影响**

- `network_control=True` 会被读成"能按目标控制网络"，实际只是"能开关"。计划和报告里若据此写"网络受控"，不准确。
- 只要有人为了"跑一次 pip install"把配置改成 `bridge`，那次运行就是完全无遮挡的出网：可以外传仓库内容、可以打元数据端点（如果 VM 里可达）。
- 与 I-10/I-11 是同一族问题：**能力声明与真实边界不一致**。

**为什么标 accepted-risk**

当前所有 `configs/**` 的 `docker_network` 都是 `none`（含 rebench、workspace、retrieval），`bridge` 没有被任何正式实验使用。改它会影响配置哈希与历史可比性，所以先记录、不擅自改。

**建议修法（未实施）**

1. 短期：把 `capabilities` 里的 `network_control` 改成 `network_switch_only`（或加 `network_policy: none|allowlist`），并在文档里写清 `bridge` 的含义；
2. 中期：删除 `bridge`，只保留 `none`；确有联网需求的任务用单独 profile（`net-allowlist`），配代理 + 域名规则；
3. 顺带：`start()` 的 inspect 复核里补 tmpfs `size` 比对（daemon 可能改配额）。

**验证方式**

- 单测：`network="bridge"` 时 `capabilities["network_control"] is False`（或 `network_policy == "none"`）。
- 配置扫描：断言所有 `configs/**` 的 `docker_network` 都是 `none`；出现 `bridge` 时启动告警。
- inspect 测试：mock daemon 返回一个 size 被改小的 tmpfs mount，断言启动失败。

**边界**

`--network none` 只断容器，不断 Docker Desktop 的 WSL VM。所以"容器断网"成立，"整机断网"不成立；这一条要在文档里写明，否则会被误读成"这台机器不能上网"。

---

## I-38 `DockerExecutionBackend` 记录 `image_id` 但未与 pin 的 digest 断言

- 严重度：P3
- 状态：open
- 首次记录：2026-11-25
- 来源：2026-11-25 子会话（沙箱机制追问，顺带核查供应链）
- 审计结论（2026-11-26）：部分成立（严重度 → P3）
- 处置：`accept` — digest 引用本身内容寻址，retag 替换不成立
- 涉及：`src/execution/docker.py`（`start`、`capabilities`）、`src/workspace/docker_transport.py`（`start`，对照）

**现象**

两条 Docker 路径对"镜像身份"的处理不一致：

- `DockerWorkspace.start()` 先 `image inspect` 拿到 `image_id`，创建后再断言 `item["Image"] != self.image_id` 就报 `container_profile_mismatch`；
- `DockerExecutionBackend.start()` 也 `image inspect --format {{.Id}}`，但**丢弃了输出**，只用来证明"本地有这个镜像"；`inspect` 回读后仅把 `image_id` 写进 `lifecycle` 事件，**没有和 pin 的 digest 做任何断言**。

**证据**

```python
# src/execution/docker.py:288-292
# Fail before create if the digest is absent; users provision images explicitly.
await self._ok("image", "inspect", self.image, "--format", "{{.Id}}", limit=4096)
self._owned = True
await self._ok(*self.create_args())
```

```python
# src/execution/docker.py:305-307
if (...):  # 逐项复核 HostConfig，但 list 里没有镜像身份
    raise DockerUnavailable("daemon did not enforce requested container profile")
self.active = True
self.lifecycle.append(dict(event="created", container=self.name, image_id=inspect["Image"]))
```

对照 workspace-v1 会断言：

```python
# src/workspace/docker_transport.py:160-161
if (item["Config"].get("Labels", {}).get(OWNER_LABEL) != self.owner
        or item["Image"] != self.image_id or not host["ReadonlyRootfs"] ...
```

**影响**

- 事后无法证明"这次运行用的是 pin 的那个镜像层"：trace 里只有 pin 字符串（`image`）和 daemon 返回的 `Image`（image config 的 sha256），两者没有建立对应关系。
- 跨机器/跨时间复现时，"同一个 digest"是唯一可核对的锚点；现在缺这个断言，只能相信 daemon。
- 风险低于 tag 方案（用 digest 引用时 Docker 会解析 digest），但这属于**审计缺口**而不是"没事"：如果有人用 tag 或本地 retag 替换了镜像，代码不会发现。

**建议修法（未实施）**

1. `start()` 里把 `image inspect` 的 `.Id` 保存为 `pinned_image_id`；
2. `create` 之后 `inspect` 回读，断言 `inspect["Image"] == pinned_image_id`，不等就 `raise`（与 workspace-v1 对齐）；
3. 若要更强，断言 `inspect["RepoDigests"]` 包含请求里的 `name@sha256:...`；
4. 把 `pinned_image_id` 写进 `capabilities` 和 manifest，而不是只写进 `lifecycle`。

**验证方式**

- 单测（mock `_ok`）：让 `image inspect` 返回 id A、容器 `inspect` 返回 `Image=id B`，断言 `start()` 抛 `DockerUnavailable`。
- 集成（有 Docker）：正常路径断言 `capabilities["pinned_image_id"]` 与 `lifecycle[0]["image_id"]` 相同。
- 回归：`tests/test_docker_execution.py` 里依赖 `create`/`inspect` 调用次数的用例。

**边界**

不同 Docker 版本对 `RepoDigests` 的填充（是否保留 `@sha256:` 前缀、是否在本地 build 的镜像上为空）有差异；断言应以 `image_id` 为主，`RepoDigests` 作为补充证据。

---

## I-39 manifest 未记录容器内核版本与 Docker daemon 版本，跨宿主不可比

- 严重度：P3
- 状态：fixed
- 首次记录：2026-11-25
- 来源：2026-11-25 子会话（"共享内核"追问）
- 审计结论（2026-11-26）：成立（严重度 → P3）
- 处置：`fix-scheduled` — 单宿主实验，不影响结论；补上成本低
- 修复（2026-11-26）：`DockerExecutionBackend.start()` 从 `docker info` 白名单读取 `ServerVersion` / `KernelVersion` / `OperatingSystem` / `CgroupVersion`，并在容器内执行 `os.uname().release`（探测失败只记录、不让 start 失败），存为 `backend.environment`；写入 `AgentRunResult.execution.environment`、h3 `manifest.json` 的 `execution_environment`、`run_swe_task.py` 的 `summary.json`。**未纳入 `capabilities`，因此不改变 `runtime_fingerprint`，旧 session 仍可 resume**。验证：`tests/test_i39_execution_environment.py`（白名单、探测失败不抛、capabilities 不变）；真实容器实测得 daemon 29.8.2、容器内核 `6.18.40.1-microsoft-standard-WSL2`、cgroup v2，capabilities 前后相同
- 涉及：`src/eval/h3_runner.py`（manifest）、`src/execution/docker.py`（`capabilities`、`start`）、`src/runtime/session.py`（`run.started` manifest）

**现象**

容器与宿主共享内核，所以**容器里能用的 syscall、Landlock ABI、seccomp 行为、`/proc` 语义都由宿主内核决定**（`uname -r`）。但 manifest 记录的是宿主**平台**，不是运行容器的那个内核：

```python
# src/eval/h3_runner.py:49
python=sys.version, host_platform=platform.platform(), git_commit=commit,
```

在 Windows 上 `platform.platform()` 给出的是 `Windows-10-10.0.19045-SP0` 之类的字符串，而容器实际跑在 WSL2 的 Linux 内核上。Docker daemon 版本、容器内 `uname -r`、cgroup 版本（v1/v2）也都没有记录。

**证据**

- `capabilities` 记录 `profile/platform(image)/context/cpu/memory/pids/tmpfs/workspace/...`，不含内核或 daemon 版本（`src/execution/docker.py:185-197`）。
- `start()` 读了 `docker info` 的 `OSType` 与几个限额字段，但**不保存 `ServerVersion`、`KernelVersion`、`OperatingSystem`**（`:284-288`）。
- session 的 `run.started` manifest 来自 `compatibility(...)`，只含 `workspace/code_id/config_hash/backend/schema_version`（`src/runtime/session.py:35-38`）。

**影响**

- 题目依赖内核特性时（`io_uring`、`clone3`、Landlock 某档 ABI、seccomp 默认 profile 差异），换一台宿主可能得到不同结果，而 manifest 无法证明"环境变了"。
- 跨机器比较两组实验时，无法排除"宿主内核不同"这个混淆变量。
- 与 I-11（配置在 Docker 模式下静默失效）、I-23（口径不一致）属于同一类：**报告里写了环境，但写的不是真正起作用的那一层**。

**建议修法（未实施）**

低成本版本（推荐）：

1. `start()` 成功后执行一次 `docker version --format '{{json .Server}}'` 与容器内 `uname -r`，把 `daemon_version`、`kernel_version`、`cgroup_version` 写进 `capabilities`；
2. `h3_runner` 把 `backend.capabilities` 已经写进 manifest（`:48`），所以第 1 步做完就自动进入 manifest；
3. `run.started` 的 manifest 里增加 `backend.capabilities` 的 hash（现在只存了 `backend=plain(backend.capabilities)`，实际已包含全部字段——确认这一点后再决定是否要单独 hash）。

更强版本：把内核版本纳入 `runtime_fingerprint()`，跨内核 resume 直接拒绝。

**验证方式**

- 单测：mock `docker version` 与 `uname -r`，断言 `capabilities` 含这三个字段且进入 manifest。
- 跨机器检查：同一任务在两台宿主上跑，断言 manifest 的 `kernel_version` 不同时，报告里能标出这个差异。
- 回归：resume 测试不得因新增字段而失败（如果纳入指纹，要准备兼容旧 session）。

**边界**

1. 记录内核版本**不解决**可比性问题，只是让它可观测；真正的可比性需要固定宿主或换 L3。
2. 如果把内核版本纳入指纹，所有历史 session 都无法 resume（指纹变了）。这需要一次显式的 schema 升级，不能顺手改。

---

# 待确认（尚未证实）

| 事项 | 为什么未定 | 怎么确认 |
|---|---|---|
| ~~DeepSeek 是否支持 `strict`~~ **已确认（2026-11-26）** | 支持：需要 `base_url=.../beta`，且**同一请求里所有 function 都要开** strict；因为 `run_command` 没有 required 字段，整组工具会开不了 | 见 I-03 |
| 兼容端点是否总是返回 `finish_reason` | 流式实现差异大 | 抓一次真实 SSE，检查最后一个 chunk；用 I-17 的测试覆盖缺失情况 |
| 兼容端点是否返回 `refusal` 字段 | OpenAI 新字段，兼容端点未必实现 | 构造敏感请求或查 provider 文档；不要把“没有 refusal”当成“不可能拒绝” |
| ~~`FILE_CODE` 的路径检查是否覆盖所有工具~~ **已确认（2026-11-26）** | 覆盖：`FILE_CODE` 开头对 5 个工具名统一检查绝对路径、`..`、反斜杠、`relative_to` | — |
| ~~MCP `outputSchema` 是否强制~~ **已确认（2026-11-26）** | server 侧是 MUST（提供就必须符合），client 侧校验是 SHOULD | — |
| 跳变水位线（I-24）在真实 provider 上的收益幅度 | CONTEXT-SIM 的缓存模型比 provider 实际高 2–5.5 个百分点 | 用 1 条真实运行对比 `prompt_cache_hit_tokens` 与模拟值 |
| `deepcopy` 占端到端时间的比例（I-25） | 没有任何测量 | 按 I-25 加 `deepcopy_ms` 后跑一次 100 步配置 |
| DeepSeek 缓存的对齐粒度 | 官方未给出块大小，只说按「缓存前缀单元」完整匹配；审计没能推进这一条 | 构造两条仅末尾不同的请求，观察 `prompt_cache_hit_tokens` 差值 |
| `keep_recent` 的最佳取值是否随任务类型变化 | 只有 CR-2 n 一个决策组的证据 | 分任务类型统计命中率与解出率 |
| `edit_file` 在 fix15 的 165 次调用中有多少次是“多义匹配” | 不做唯一性检查，且运行后 `workspace/` 已清空，无法回溯 | 下一轮在 `tool.intent` 里记录 `occurrences`（执行时统计），即可直接观测 |
| 模型在输出被截断时是否需要“取回原件” | 未见模型曾请求取回（也没有通道） | 见 I-32；需要先有通道才能测量需求 |
| 判分 receipt 是否真的被伪造过（I-35） | 结构上可行，但没有证据表明发生过；且原负面测试方法会假阴性（见 I-35 修正） | 用 `sys.modules['__main__'].receipt` 篡改，或留后台进程后再写，做一次负面测试 |
| 候选是否曾改 `conftest.py` 等配置（I-36） | 只被标记，未统计 | 统计历史 rebench delta 里 `touched_kinds.configs` 的分布 |
| gold patch 中有多少任务需要改 `setup.py` / `pyproject.toml` | 决定 I-36 能否“一刀切拒绝” | 扫历史任务元数据 |
| `docker inspect` 返回的 tmpfs size 是否可能被 daemon 改动 | 未实测 | 手工 `docker create` 后用 `inspect` 对比请求值 |

# 已核实但不是问题

保留这些结论，避免下次重复排查。

| 结论 | 证据 |
|---|---|
| 流式 EOF 无 `[DONE]` / 无 `finish_reason` → `INCOMPLETE`，不会当完成 | `src/llm/stream.py:194-207` |
| `PARSE` / `INCOMPLETE` 不重试 | `src/runtime/retry.py:100-103` |
| 每次 attempt 独立 reserve/settle，重试不会漏账 | `src/runtime/retry.py:154-180`、`:300-320` |
| 未知结果不自动重放，只有 `write_file` 有内容哈希对账 | `src/runtime/session.py:279-323`、`src/runtime/recovery.py:230-239` |
| usage 缺失时 `provenance: unknown`，不伪造 0 | `src/llm/client.py:113-150` |
| 工具输出截断保留尾部状态/截断标记 | `src/tools/command.py:226-242` |
| 工具参数超限（`max_tool_argument_bytes`）在解析和流式聚合两处都拦截 | `src/tools/validation.py:107-120`、`src/llm/stream.py:237-250` |
| 缺失 `id` / `function.name` 的响应整体判 `PARSE`，不会静默执行 | `src/llm/client.py:679-704` |
| tool call / tool result 配对在每次请求前校验，孤立、重复、穿插、未完成批次都拒绝 | `src/runtime/window.py:72-87` |
| 摘要源区间 hash 变化时拒绝复用，避免注入过期摘要 | `src/runtime/window.py:238-243` |
| 摘要比原文大时不注入，标 `not_compressed` | `src/runtime/summary.py:217-222` |
| 摘要调用先 reserve 后 settle，未知 usage 保持保守预留 | `src/runtime/summary.py:141-211` |
| 恢复时 `pending_model` → `outcome_unknown`，不伪造响应 | `src/runtime/loop.py:703-708` |

### 上下文模块的历史核对（2026-11-24）

这一组是从子会话的临时记录（原 `TMP-CONTEXT-FINDINGS.zh-CN.md`）合并来的，目的是避免重复排查。

| 结论 | 证据 |
|---|---|
| fix15 没有发生任何 `context_overflow` | 180 个运行的 `stop_reason`：`completed` 125、`max_model_calls` 51、`response_incomplete` 1、`insufficient_reserve` 1、`candidate_snapshot_failed` 1、`model_call_error` 1；`context_overflow` 0 |
| fix15 最高 `peak_context.admission_input_tokens` 为 550,021 / 1,100,000（50%） | 同一批会话的 `context.prepared` 统计 |
| “上下文溢出被误分类”记忆来自 A6-R，不是 fix15 | A6-R 4 次 `context_overflow` 已由 `docs/roadmap/FIX-2-RESULTS.zh-CN.md`「P2：A6-R `context_overflow` 勘误」确认为**字节估算假阳性**：估算 87,823–92,548，真实 prompt 17,843–35,329，估算为真实的 2.49–5.19 倍 |
| `context_overflow` 不可能变成 `nonzero_exit` | 前者在 `admit()` 抛、位于调用模型之前（`src/runtime/loop.py:779-789`）；后者来自 `ExecutionResult.error_kind`，只在工具执行内部产生。两者不共用通道 |
| fix15 里 `search_replace` 的唯一性冲突为 0 次（488 次调用） | 逐会话解析 `tool.result`，11 次失败全部是 `search string not found` |
| fix15 的 `tool.result` 里没有 `invalid_json` / `schema` / `unknown_tool` / `batch_blocked` | 同上。**修正（审计）**：这四项在 `state.saved` 里有 35 次 `schema` + 2 次 `batch_blocked`，只是不产生 `tool.result` 事件；“JSON 转义是主要失败源”仍无证据 |
| fix15 的 18 次文件工具失败 = 11 次 not-found + 5 次 path-denied + 2 次 FileNotFoundError | 从 `output` 里的 Python 异常还原（见 I-30）。**修正（审计）**：这个统计只看 `tool.result`，看漏了 `state.saved`；且 `run_command` 的 `nonzero_exit` 是 382 次不是 392 |
| 直接 `SELECT` `events.sqlite3` 会漏 101 条（约 1.1%）`tool.result` | 这些 payload 是 `{"artifact_ref"}` 形态，原文在 `session/artifacts/`；分析脚本必须先还原再统计（见下方“分析陷阱”） |
| 摘要不会每轮重算 | `src/runtime/window.py:238-245` 走 `state['summaries']` 缓存，命中后只做切片赋值 |
| 遮蔽只改视图，`messages` 一个字节不动 | `src/runtime/loop.py:401` 的 `deepcopy` + hooks 只接收 `view` |
| 视图重建失败（超窗）时不产生任何模型费用 | `admit()` 在 `_call_llm` 之前抛 `ContextOverflowError` |
| 恢复时复用已保存视图，不重跑 hooks、不重复计摘要 | `src/runtime/loop.py:390-400` |

**分析陷阱**：`RunSession.append()` 会在 payload 超过 16 KiB 时替换成 `{"artifact_ref": ...}`（`src/runtime/session.py:204-206`）。裸 SQL 统计会把它们当成“没有 name 的行”跳过，导致数字偏小且偏差集中在“输出特别大的工具调用”上。这不是 harness 缺陷（行为是有意的），但分析脚本必须先还原 artifact，并在报告里写“已还原 N 条”。

# 变更记录

| 日期 | 变更 |
|---|---|
| 2026-11-23 | 建立台账；记录 I-01 至 I-18；基线 commit `9cba0b2` |
| 2026-11-23 | 上下文与会话工程学习：新增 I-19 至 I-23（同名 masking 语义不一致、摘要终止语义、remaining-calls 准入、日志 O(n²)、compact 触发口径） |
| 2026-11-24 | 合并子会话临时记录 `TMP-CONTEXT-FINDINGS.zh-CN.md`：新增 I-24 至 I-33。映射：`C-01→I-24`、`C-02→I-25`、`C-03→I-26`、`C-04→I-27`、`C-05→I-28`、`C-06→I-29`、`C-07→I-30`、`C-08→I-31`、`C-09→I-32`、`C-10→“已核实/分析陷阱”（不占编号）`、`C-11→I-33`。临时文件合并后删除，避免同一发现两个编号 |
| 2026-11-24 | 沙箱与执行隔离学习：新增 I-34 至 I-37（超时不 reap、receipt 可伪造、rebench 配置改动只标记、bridge 无策略） |
| 2026-11-25 | 沙箱机制追问（五层原理、tmpfs、共享内核）后核实：新增 I-38（`DockerExecutionBackend` 未断言镜像身份）、I-39（manifest 缺内核/daemon 版本）；同步补充沙箱讲义第 12 章「机制详解」 |
| 2026-11-26 | **回写独立审计结论**（`docs/AUDIT-AGENT-ISSUES.md`）：39 条全部更新严重度/状态，新增「审计结论」「处置」两个字段与「修复顺序与兼容性」一章；严重度升级 1 条（I-22）、降级 24 条、维持 14 条；I-12 判为不成立并移出、I-25 转 `not-an-issue`；修正 I-30（392→382、schema/batch_blocked 计数）、I-28（修法漏 `command.py`）、I-35（负面测试假阴性）、I-24（价差只适用 flash）四处数据错误 |
| 2026-11-26 | **实施第一批 fix-now**：I-22、I-16、I-17 → `fixed`；I-34 → `fixed`（新增 `fix15-*_reap.yaml`，历史配置不动）；I-01 仍 `open`（只加观测，拦截未改）；I-13 仍 `open`（只补了 `finish_reason`）。改动未提交；测试用 `.venv` 跑（基础 Python 缺 pytest-asyncio 会静默跳过 async 用例） |
| 2026-11-26 | **实施第二批**：I-39 → `fixed`（内核/daemon 版本进 manifest，不进 `runtime_fingerprint`）；I-14 测量完成，仍 `open`（51 个撞上限运行中 37 个由同一 call_key 长连续段解释）；G1 四条 I-06/I-15/I-30/I-33 → `fixed`（结构化错误码，failure classification v2，与 fix15 断代）；I-22 补记 session 耗时口径变化。G5、G6 暂缓 |
