# 台账独立审计

- 审计对象：`docs/AGENT-ISSUES.zh-CN.md`（I-01 ~ I-39）
- 审计日期：2026-11-26
- 基线 commit：`9cba0b2`（HEAD 即此 commit）。工作区有未提交改动：`src/llm/client.py`（记录 `cached_tokens`、`enable_thinking`）、`src/runtime/retry.py`（`billing_usage_unknown` 时 CNY 账本按未知结算）、`scripts/run_swe_task.py`。这些改动不涉及下文引用的判定逻辑，结论对已提交版本同样成立。
- Docker：可用（daemon 29.8.2，context `desktop-linux`）。I-34、I-35 做了一次容器实测，用的是与 `DockerExecutionBackend.create_args` 相同的参数；探针容器 `audit-reap-probe` 用完已删除。
- 数据可得性：`runs/fix15/` 的 180 个会话全部可读（`events.sqlite3` 只读打开，`session/artifacts/` 可还原，还原了 101 条 `{"artifact_ref"}` 事件）。`docs/upgrade/evidence/**/session/` 大量目录 Permission denied，**没有使用**。数据断言只用 fix15 复核（DeepSeek flash、`docker_linux`），其他实验目录没有复核。
- 外部依据：2026-11-26 抓取的官方文档，链接写在对应条目里。
- 约束遵守：只读，没有调用付费 API，没有修改任何源码、配置或台账。
- 定位方式：一律用"文件 + 符号"，行号只作辅助。

## 一、总览

| 结论 | 条数 | 编号 |
|---|---|---|
| 成立 | 12 | I-06, 08, 15, 16, 17, 21, 22, 29, 31, 34, 36, 39 |
| 部分成立 | 21 | I-01, 02, 03, 04, 05, 10, 11, 13, 14, 19, 20, 23, 24, 25, 27, 28, 30, 32, 33, 35, 38 |
| 不成立 | 1 | I-12（不是缺陷，是接入前的设计清单） |
| 设计取舍 | 5 | I-07, 09, 18, 26, 37 |
| 无法验证 | 0 | 有几条只验证了一部分，见第六节、第九节 |

严重度变化：
- **升级 1 条**：I-22（P2→P1）
- **降级 24 条**：I-01, 02, 03, 04, 05, 07, 08, 09, 10, 11, 12, 13, 14, 19, 20, 24, 27, 28, 30, 32, 33, 37, 38, 39
- **维持 14 条**：I-06, 15, 16, 17, 18, 21, 23, 25, 26, 29, 31, 34, 35, 36

降级的主要原因：
1. **付费实验全部走 `docker_linux` 加严格计费审计**（`retry.stop_on_unknown_usage: true`）。这套配置本身挡掉了 I-01、I-05 等条目假设的路径。
2. **fix15 数据不支持台账的前提**：
   - I-02：参数里 0 个 null。
   - I-07：`batch_blocked` 只有 2 次，被拦的都是写操作。
   - I-28：超过 64 KiB 的输出只有 1 次。
3. **rebench 配置把遮蔽设成了实际上不会触发**：阈值 880k，实测峰值 550k，真实缓存命中约 98%。I-24 的成本论据只适用于没有阈值的旧配置组。

## 二、建议现在改（按预期收益排序）

| # | ID | 一句话 | 为什么现在 | 最小修法 | 验证方式 |
|---|---|---|---|---|---|
| 1 | I-22 | 每次 `append` 都全量重读、重校验事件库 | fix15 实测：`timing.session_record_seconds` 占 agent 墙钟时间合计 56%（35,384/62,730 s），单个运行中位数 36%，事件越多占比越高。这是当前最大的时间成本，每次付费实验都会遇到 | `RunSession.append` 改为对新事件增量 `reduce`，全量 `refresh` 只在打开、恢复、导出时做 | 离线基准：1,000 个事件的单次 append 耗时与第 10 次同量级（现状 3.6 ms → 66 ms）；`tests/test_recovery*`、`tests/test_session*` 全绿；resume 仍能发现损坏事件 |
| 2 | I-34 | 工具超时后容器里的进程不被回收 | Docker 实测：杀掉 `docker exec` 客户端后，`sh -c 'sleep 300 & sleep 300'` 的进程都还在容器里。`_reap_cli` 只杀宿主侧的 CLI 进程。fix15 有 11 次超时 | 下一批 rebench 配置显式写 `docker_reap_on_timeout: true`。只改配置，`_reap_exec` 已有现成实现 | mock `_ok`，断言 `tool_timeout` 时 `_reap_exec` 被调用一次；有 Docker 时复跑本次的探针，断言 `ps` 里没有残留进程 |
| 3 | I-01 | 不开严格计费审计时，`finish_reason=length` 会被当成成功 | 修法只需几行；可复用 `tests/test_p4_paid_audit.py` 现有用例。b0-v2、cr2、sprint 这类配置没有这道拦截 | 把 `RetryPolicy.execute` 里 `finish_reason not in ('stop','tool_calls')` 这个检查从 `if strict` 中拆出来，非严格模式下也拦截（或者至少在 loop 里拒绝执行 tool call） | 非严格配置：`length` 带 `write_file` 时 `total_tool_invocations==0`、`success=False` |
| 4 | I-16 | 校验失败计入 `tool_failures`，却不计入 `total_tool_invocations` | fix15：`tool_failures` 合计 448 = 411 次执行失败 + 37 次校验失败（35 次 schema、2 次 batch_blocked），分母 9,254 只算真正执行的调用。只加一个计数，不改旧口径 | `RunResult` 增加 `tool_validation_failures`，报告同时列出 invocations、executed、blocked、failed | 构造"1 个合法 + 1 个 schema 非法"的批次，断言四个计数自洽 |

## 三、建议排期改

| ID | 一句话 | 前置设计 | 最小修法 | 验证方式 |
|---|---|---|---|---|
| I-30 + I-33 + I-15 + I-06 | 容器内的文件错误塌陷成 `nonzero_exit`；`policy_blocks` 一边双计、一边漏计 | 先定一套 host 与 container 共用的语义错误码 | `FILE_CODE` 输出一行结构化 JSON；`ContainerFileTool.execute` 把它映射为 `error_kind`；`policy_blocks` 只按 `error_kind` 计数 | fix15 重放：5 次 path denied 记为策略拦截；同一用例在两种后端下 `error_kind` 相同 |
| I-29 | 两个编辑工具语义相反，参数名还容易混用 | 改工具集属于实验变量，要单独成组 | 先统一参数名，或删掉其中一个工具。数据：35 次 schema 失败全部是参数名混用（34 次给 `search_replace` 传了 `old_string`/`new_string`），占两个工具 653 次调用的 5.4% | 重跑一小批，比较 schema 失败次数 |
| I-28 + I-31 | 截断只留头部 | 写一个共用的截断函数 | 在 `RunCommandTool.execute` 的 16,000 字符截断里改成头 + 尾，同时修 `ContainerFileTool` 的前缀切片。**只改 collector 不够**，见 I-28 | 单测：20,000 字符的输出截断后同时含首行、末行和 trailer |
| I-03 | 没有启用 strict | 需要重新设计 `run_command` 的 schema（DeepSeek strict 要求请求里所有函数都开 strict），并改用 `/beta` 端点 | 增加 `llm.strict_tools` 开关，启动时检查每个 schema 是否兼容 | 离线兼容性检查列表为空才允许开启 |
| I-36（+I-35） | 判分只记录配置改动、不拒绝；receipt 通道与候选代码在同一个进程里 | 先确认用途：如果判分结果要作为 RL 奖励，就必须做 | 配置改动判失败，或要求任务元数据显式声明允许改；receipt 改走只读挂载或进程外通道 | 负面测试：candidate 的 `conftest.py` 用 `pytest_runtest_makereport` 把 fail 改成 pass，断言判分结果是失败 |
| I-39 | manifest 不记录 daemon 和内核版本 | 无 | `start()` 之后记录 `docker version` 和容器内 `uname -r`，写进 `capabilities` | mock 单测 |
| I-13 / I-17 | trace 里没有 `finish_reason`；流式缺 `finish_reason` 时被填成 `"stop"` | 跟 I-01 一起做 | 在 `llm_complete` 事件里带上真实的 `finish_reason`（可以为 `None`） | 只发 `[DONE]` 的流，断言记录到 `None` |

## 四、建议不改 / 接受

| ID | 理由 |
|---|---|
| I-02 | fix15 共 18,545 个参数（`tool.intent` 加每步记录），没有一个 null；"模型经常写 null"这个前提没有证据 |
| I-04 | 代码里没有任何消费方区分 `IDEMPOTENT_WRITE` 和 `NON_IDEMPOTENT`：`is_write_side_effect` 把两者同等对待，恢复只看 `!= read_only`。现在改会改变 `runtime_fingerprint`，进而破坏已有会话的 resume。等出现第一个消费方时再改，现在加注释即可 |
| I-05 | 付费配置一律 `stop_on_unknown_usage: true`，任何异常都直接 `PaidCallStopped`，根本不重试，所以 jitter 和 Retry-After 都用不上。DeepSeek 文档也没提 Retry-After。402 的 `status_code` 已经写进 `AttemptRecord`，事后可以区分 |
| I-07 | 多调用回合占 11.6%（965/8,302）。`batch_blocked` 一共 2 次，两次被拦的兄弟调用都是 `search_replace`（写操作），全有或全无正是此时的正确行为。没有出现过只读兄弟被拦 |
| I-08、I-09 | 属于功能缺口，不是缺陷。改提示词或 `tool_choice` 都是实验变量，按实验需要再做 |
| I-10、I-11 | 代码描述成立，但付费实验 100% 走 `docker_linux`。所有配置的 `policy.sandbox` 都是默认值 true/true，和容器内 `FILE_CODE` 的检查等价，配置并没有误导人。给 `legacy_host` 加一条文档或启动告警就够了 |
| I-12 | `src/` 里没有 MCP 代码，这是一份接入前的设计清单。建议移到设计文档 |
| I-18、I-26、I-37、I-38 | 语义或审计层面的小问题，可达性为 0 或接近 0（理由见逐条判定） |
| I-19、I-27 | 只有 `configs/context_compact*.yaml` 两个配置会走到，都是 `legacy_host`，都没配 `max_tokens`，付费实验可达性为 0 |
| I-20 | 没有任何 `configs/**` 使用 `summary_provider: llm`，只有 `scripts/run_summary_pilot.py` 和 demo 用到 |
| I-21 | 所有 rebench 配置都设了 `hide_remaining_calls: true`，根本不会注入这条消息。量级约十几个 token，`request_size` 里的协议余量（512 + 32×消息数）足够覆盖 |
| I-23 | 接受台账的 accepted-risk 结论，但要修正它列出的配置清单（见逐条判定） |
| I-25 | 实测：1.6 MB 历史做一次 `deepcopy` 约 0.96 ms，比 I-22 小两到三个数量级 |

## 五、等证据

| ID | 缺什么证据 | 怎么低成本拿到 |
|---|---|---|
| I-14 | fix15 有 51/180 个运行是 `max_model_calls` 打满结束的，但不知道其中多少是重复调用造成的。fix15 的配置没有用 `repeat_reminder`，提醒 0 次触发是预期内的 | 离线脚本：在这 51 个运行里统计同一 `call_key` 的总出现次数和最长循环 |
| I-24 | 跳变水位线没有被模拟过。当前的 rebench 配置下遮蔽根本不触发 | 只有当下一轮实验要用无阈值配置时，再在 `scripts/analysis/context_sim/` 里加 W 规则做离线比较 |
| I-28、I-32 | fix15 里只有 33 次 16k 截断，其中 1 次是失败调用，而且失败标记仍然可见 | 等出现长日志的任务集（例如大型 pytest 输出）再统计 |
| I-36 | fix15 有 4/179 次判分记录到改了配置文件（都是 boxed__mutmut-403 的 `e2e_projects/**/mutants/pyproject.toml`），4 次都 `solved=False`。其他实验没有统计 | 同一脚本扫描 `runs/*/grader-result.json` |

## 六、无法验证（部分）

| ID | 缺什么 |
|---|---|
| I-01（refusal 分支） | DeepSeek 的 `refusal` 只用来标注被拦截的图片；Chat Completions 响应里 content 是否可能是数组，官方参考没有写明。需要真实请求才能确认 |
| I-02（其他实验） | 只扫描了 fix15（DeepSeek flash），其他模型、其他 runs 目录的 null 分布没有统计 |
| I-05（Retry-After） | 需要一次真实的 DeepSeek 429 响应头，本次审计没有付费请求 |
| I-34（实际影响） | fix15 事件里看不到容器内残留进程，只能用 Docker 实测证明机制成立 |
| I-39（是否重要） | 所有实验都在同一台宿主上跑，跨宿主的差异无法观测 |

## 七、逐条判定

格式：结论｜原判→本审｜证据｜最小验证。

### I-01 截断或拒绝被当作成功
- **结论**：部分成立。P0→P1。
- **证据**：
  - 无保护的路径确实存在：`AgentLoop._run_loop` 在 `not response.has_tool_calls` 时直接走成功分支；`_parse_response` 不读 `refusal`，`content` 为非空 list 时会原样赋给 `text`。
  - **台账漏看了一道拦截**：`RetryPolicy.execute` 在 `strict`（即 `stop_on_unknown_usage`）为真、`finish_reason` 不是 `stop`/`tool_calls` 时，抛出 `PaidCallStopped('response_incomplete')`。tool call 不会执行，`tests/test_p4_paid_audit.py::test_length_with_complete_usage_is_billed_but_never_returned_for_tool_execution` 和 `test_opt_in_stop_reaches_existing_workspace_finalizer_without_executing_tools` 锁定了这个行为。
  - fix13/14/15、unleash、p4 的配置全部开启了这道拦截。fix15 的 `finish_reason` 分布：tool_calls 8,302、stop 126、length 1。那 1 次 length 正好对应 1 个 `response_incomplete` 终止，说明拦截生效了。
  - 没有这道拦截的是 b0-v2（cr2-main、a5-main、a6-retry 用的就是它）、cr2*、sprint 这类配置。
  - DeepSeek 的 `refusal` 只标注被拦截的图片（[API reference](https://api-docs.deepseek.com/api/create-chat-completion)），对纯文本任务基本不会触发。
  - DeepSeek 有私有取值 `insufficient_system_resource`、`aborted`。严格拦截会把它们当作不完整，这是对的。台账"未知值宽容"的边界要求与此冲突，修法时要改掉。
- **最小验证**：在非严格配置下用 `MockTransport` 返回 `length` 加一个 `write_file` 调用，断言工具被执行（现状），以此记录事实。

### I-02 可选整型字段不接受 null
- **结论**：部分成立。P0→P3。
- **证据**：代码描述正确：`ReadFileTool.parameters` 用 `Draft202012Validator`，`validate_tool_call_batch` 是全有或全无。但前提没有证据：fix15 的 18,545 个参数里没有一个 null。
- **最小验证**：对其他 runs 目录跑同一个 null 扫描脚本。

### I-03 未启用 strict
- **结论**：部分成立。P1→P2。
- **证据**：
  - `Tool.to_schema` 没有 `strict` 字段。
  - DeepSeek **支持** strict：需要 `base_url=.../beta`，且同一请求里所有 function 都要开 strict（[tool_calls 指南](https://api-docs.deepseek.com/guides/tool_calls)）。台账写的"未知"已经过时。
  - 因为"所有 function 都要开"，`run_command`（没有 required 字段）会让整组工具都开不了 strict。
  - 收益有实测上限：fix15 的 35 次 schema 失败全部是"缺少必填字段"，strict 可以消除，约占全部调用的 0.38%。
- **最小验证**：对每个已启用工具做离线 strict 兼容性检查。

### I-04 编辑工具被标成幂等写
- **结论**：部分成立（语义上不准确，行为上没有影响）。P1→P3。
- **证据**：`side_effect` 只有三处消费：`is_write_side_effect`（把两种写同等对待）、`reduce_events` 的 `!= "read_only"`、`runtime_fingerprint`。`reconcile_file` 只认 `WriteFileTool` 的 `replacement`。没有任何策略依赖"幂等"这一属性。改标注会改变指纹。
- **最小验证**：`grep -rn "IDEMPOTENT_WRITE\|idempotent_write" src`，确认消费方只有上面几处。

### I-05 重试缺 Retry-After、jitter、402 分类
- **结论**：部分成立。P1→P3。
- **证据**：
  - 代码描述正确：`RetryPolicy.should_retry` 和固定退避里没有任何 `retry-after` 解析（已 grep `src`）。
  - 但严格模式在 `except Exception` 分支里会 `raise PaidCallStopped`，**付费配置根本不重试**。
  - [DeepSeek 错误码](https://api-docs.deepseek.com/quick_start/error_codes)没有提到 Retry-After，但确实有 402。
  - `AttemptRecord.status_code` 已经记录了状态码。
- **最小验证**：非严格模式下 mock 429，断言等待时间是确定值（无 jitter）。

### I-06 工具错误没有结构化 code
- 结论：成立。严重度维持 P2。
- 证据：`ToolResult.to_message` 只拼出 `Error: <文本>`。I-30 是它的具体表现。
- 处理：与 I-30 合并排期。

### I-07 批次全有或全无
- 结论：设计取舍。P1→P3。
- 证据：多调用回合占 11.6%。`batch_blocked` 共 2 次，两次被拦的都是写操作。
- 处理：维持现状，等出现"只读兄弟被拦"的样本后再议。

### I-08 提示词说并行，运行时实际串行
- 结论：成立。P2→P3。
- 证据：`prompts/swe_b0.md` 第 1 步写了 "in parallel"，而 `_run_loop` 逐个执行 `batch.validated`。由于 88% 的回合只有一个调用，延迟上的影响很小。

### I-09 `tool_choice` 写死为 `auto`
- 结论：设计取舍（属于功能缺口）。P2→P3。
- 证据：`OpenAICompatibleAdapter.build_payload` 中写死了 auto。

### I-10 `run_command` 不受 Sandbox 约束
- 结论：部分成立。P0→P2。
- 证据：`RunCommandTool.execute` 只设置了 `cwd`。但付费实验全部走 docker_linux，只有 baseline、hardened、plan_act、tutorial、subagent、context_compact* 这些本地配置走 legacy_host。
- 处理：加文档，并在启动时给出告警。

### I-11 docker 模式下 Sandbox 配置静默失效
- 结论：部分成立。P0→P3。
- 证据：`ContainerFileTool` 确实不读 `ctx.sandbox`。不过 `FILE_CODE` 一开头就对全部 5 个工具名统一做了检查：绝对路径、`..`、反斜杠、`relative_to`。这解决了台账"待确认"表第 4 行。另外，所有配置的 sandbox 都是默认的 true/true，实际行为没有偏差。

### I-12 MCP 九项检查
- 结论：不成立（不是缺陷）。P1→移出台账。
- 证据：`src` 里没有 MCP 代码。外部事实核对一致：工具名正则 `^[a-zA-Z0-9_-]{1,64}$`、`cursor` 分页、`isError` 为 SHOULD、stdio 下 stdout 为 MUST NOT（[MCP 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)）。"sampling 必须走 RetryPolicy"是本项目自己的要求，不是规范的要求。

### I-13 可观测性缺 finish_reason 等字段
- 结论：部分成立。P2→P3。
- 证据：`StepRecord` 和 `llm_complete` 事件里确实没有。但在严格模式下，`provider_metadata`（含 `finish_reason`、`response_id`、`provider_request_id`）每次都会写进 `model.settled`，付费会话里可以查到。

### I-14 重复干预只提醒一次
- 结论：部分成立。P1→P2，等证据。
- 证据：`RepeatCallDetector.observe` 的行为与台账描述一致。硬上限其实是 `max_model_calls=100`，fix15 有 51/180 个运行撞到这个上限，但它们与重复调用之间的关系没有测量过。

### I-15 `policy_blocks` 双计与漏计
- 结论：成立。严重度维持 P2。
- 证据：`_run_loop` 里字符串匹配和 `error_kind` 两个条件会同时成立，导致双计。付费配置没有配 `blocked_patterns`，`CommandPolicy` 采用默认的 `allow_all`，所以命令拦截永远不会发生。fix15 的 `policy_blocks` 合计为 0。
- 处理：与 I-30、I-33 合并修改。

### I-16 `tool_failures` 与 `total_tool_invocations` 口径不一致
- 结论：成立，并有实测数据。严重度维持 P2。
- 证据：fix15 中 448 次失败对应 9,254 次调用，其中 37 次失败从未执行过。

### I-17 流式响应伪造 `"stop"`
- 结论：成立。严重度维持 P3。
- 证据：`OpenAIStreamAggregator.finish` 和 `stream_chat` 都写了 `or "stop"`，`LLMResponse.finish_reason` 的默认值也是 `"stop"`。在严格模式下，拦截读的是 `provider_metadata['finish_reason']`，缺失时就是 `None`，会被判为 `response_incomplete`，所以不受伪造影响。只有非严格配置受影响。

### I-18 `subagent_task` 标为 READ_ONLY
- 结论：设计取舍。严重度维持 P3。
- 证据：`build_agent` 在 Docker profile 下直接拒绝 subagent，只有 `configs/subagent_readonly.yaml` 会启用它。

### I-19 两条 masking 路径的语义不同
- 结论：部分成立。P2→P3。
- 证据：代码与台账一致。实际装配 42 个配置后确认，只有 `context_compact.yaml` 和 `context_compact_threshold.yaml` 走 `MicroCompactHooks`，两者都是 legacy_host，付费实验到不了。

### I-20 摘要失败消耗唯一的额度
- 结论：部分成立。P2→P3。
- 证据：`generate_summary` 先执行 `summary_calls += 1` 再调用；遇到 `BudgetLedgerError` 时先 reject 再 raise，`_run_loop` 把它当作 `BUDGET_EXHAUSTED` 处理。代码属实，但没有任何配置启用 LLM 摘要。

### I-21 remaining-calls 消息不进入准入估算
- 结论：成立。严重度维持 P3。
- 证据：`_model_view` 先做 `admit` 和 `view_hash`，最后才调用 `_with_remaining_calls`。rebench 配置全部设了 `hide_remaining_calls: true`，所以不会触发。

### I-22 会话日志 append 为 O(n²)
- **结论**：成立，而且被低估了。P2→P1。
- **证据**：`RunSession.append` 每次都调用 `refresh`，`refresh` 调用 `EventStore.read_events`，会全表读取、逐条校验、逐条展开 artifact。
  - 离线基准（TEMP 目录下用真实的 `RunSession`）：单次 append 耗时随事件数增长，10 个事件时 3.6 ms，100 个 8.0 ms，500 个 33.9 ms，1000 个 66.1 ms。
  - fix15：会话记录耗时占 agent 墙钟时间总和的 56%，单个运行的中位数是 36%。

### I-23 compact 触发口径不一致
- **结论**：部分成立。严重度维持 P3（accepted-risk 合理）。
- **证据**：`WindowPolicyHooks.compact_size` 的描述正确。但台账说"仍用默认值的只有两个配置"，这个清单错了：cr2*、b0*、unleash-a、p4-sphinx-deepseek 等配置也用默认 trigger。它们不受影响，是因为都没有设置阈值。真正既设了阈值又用 bytes_div_4 的，只有 `context_compact_threshold`（6000）和 `p4-…-delayed-mask`（11000）。

### I-24 遮蔽边界逐轮移动导致缓存失效
- **结论**：部分成立。P2→P3。
- **对 CONTEXT-SIM 方法的复核**：
  1. 数据只来自 A5、A6-R、CR-2、P4，**不含 fix13–15 和 unleash**。
  2. 用的是同一份轨迹的反事实重放，假设模型行为不变（文档第 7 节已声明）。
  3. "+18.1% 输入、+58.2% 费用"是每个运行相对规则 A 增幅的中位数，不是总量；决策组只有 CR-2 n 的 275 个运行。
  4. 缓存模型按 64 token 取整，比 provider 实际命中高 2–5.5 个百分点。
  5. 在第 9 节的剪枝反事实下，B 的费用增幅降到 +9.6%。
  6. 价格比 50 倍只适用于 deepseek-flash，v4-pro 是 30 倍（[价格页](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)）。
- **当前实验线**：rebench 配置的阈值是 880k，而 fix15 的峰值只有 550k，所以遮蔽**从未触发**。抽查 546 个 `context.prepared` 事件，`actually_injected` 全部是 none。provider 实际缓存命中率为 98.0%。
- **结论**：机制成立，但"当前最大的可优化成本项"这个说法不成立。水位线方案的收益没有经过模拟。

### I-25 每轮 deepcopy
- **结论**：部分成立（量级可以忽略）。严重度维持 P3，建议转为 not-an-issue。
- **证据**：1.6 MB 的历史做一次 `deepcopy` 约 0.96 ms。

### I-26 保护集合是散点的
- **结论**：设计取舍。严重度维持 P3。
- **证据**：`_protected_tool_indices` 的描述属实。它只是 I-24 修法的一个实现约束，建议并入 I-24。

### I-27 旧路径的窗口上限退化
- **结论**：部分成立。P2→P3。
- **证据**：`_model_view` 里非 `WindowPolicyHooks` 时使用 `DEFAULT_WINDOW` 和 `utf8_bytes`，这点属实。但走旧路径的两个配置都没有设置 `max_tokens`，所以"静默无效"的情况在现有配置里一次都没出现。

### I-28 只保留头部
- **结论**：部分成立。P2→P3，等证据。
- **证据**：
  - 代码属实：`collect_stream` 只保留前 64 KiB。
  - **台账漏掉了一点**：`RunCommandTool.execute` 的 16,000 字符截断也是 `body[:keep]`，只留头部。所以模型实际丢失尾部的门槛是 16,000 字符，不是 64 KiB。台账说"改动局限在 collector/base"是错的：只把 collector 改成头加尾，尾部到了 command.py 还是会被切掉。
  - fix15：超过 64 KiB 的输出 1 次（0.015%）；触发 16k 截断 33 次（0.49%），其中失败的只有 1 次，而且失败标记仍然可见。
  - fix15 配置用的是默认 `protection_rules: v1`，所以台账说的"v2 保护失效"在这里不涉及。

### I-29 两个编辑工具对多处匹配的处理相反
- **结论**：成立。严重度维持 P2。
- **证据**：`EditFileTool.execute` 直接 `replace(...,1)`，`FILE_CODE` 中 `edit_file` 也不检查匹配次数，两处都属实。
- **新证据**：35 次 schema 失败全部是两个工具的参数名混用，占两工具 653 次调用的 5.4%。这比"静默改错第一处"更常见，也更能说明两个工具并存的代价。

### I-30 Docker 下文件错误塌陷
- **结论**：部分成立。P1→P2。
- **证据**：
  - `ContainerFileTool.execute` 直接透传 `result.error_kind`，属实。18 次文件工具失败全部是 `nonzero_exit`，真实原因是 11 次 not found、5 次 path denied、2 次 FileNotFoundError，与台账一致。
  - **台账数据有两处错误**：(1) run_command 的 nonzero_exit 是 382 次，不是 392（382+11=393，等于失败总数）；(2) "没有任何 schema/batch_blocked"不成立，实际有 35 次 schema 和 2 次 batch_blocked。它们不产生 `tool.result` 事件，只出现在 `state.saved` 的逐步记录里，台账的统计方法看不到。
  - 降级理由：模型能看到 `ValueError: ...` 原文，问题在于指标失真和噪音，不影响正确性。

### I-31 ContainerFileTool 用前缀切片
- **结论**：成立。严重度维持 P3。
- **证据**：`output[:ctx.tool_output_max_chars]`。`list_dir` 最多 2048 个条目，理论上可能超过 16k 字符，但目前没有观测到。

### I-32 截断后模型无法取回原件
- **结论**：部分成立。P2→P3，等证据。
- **证据**：`ToolResult.to_message` 不带 artifact 引用，属实。fix15 只截断了 33 次，需求很小。Claude Code 的做法仍然只有 GitHub issue 这种二手来源，而且它的预览只留前 2 KB，同样是只留头部。

### I-33 Docker 下 policy_blocks 完全漏计
- **结论**：部分成立。P1→P2。
- **证据**：fix15 有 5 次 path denied，`policy_blocks` 合计为 0，数据成立。降级理由：只影响指标，而且这个指标在所有付费实验里都是 0，没有任何实验结论依赖它。

### I-34 超时后进程不被回收
- **结论**：成立。维持 P1。
- **代码证据**：`DockerExecutionBackend.execute` 只在 `reap_on_timeout` 为真时才生成 `exec_id`。`_settle_exec` 的回收条件依赖 `exec_id`，而 `_reap_cli` 只 kill 宿主侧的 docker CLI 进程。`configs/**` 里没有任何配置打开 `docker_reap_on_timeout`；workspace transport 还会显式拒绝这个开关。
- **Docker 实测**（参数与 `create_args` 相同）：杀掉 exec 客户端后，`/bin/sh -c sleep 300 & sleep 300` 和两个 `sleep 300` 仍在容器内运行。
- **fix15 数据**：9 个运行共出现 11 次超时；其中 3 个运行在超时后还有后续失败，但无法确定是残留进程造成的。
- **最小验证**：重跑本次探针，然后执行 `ps`。

### I-35 receipt 可被伪造
- **结论**：部分成立。P1 维持条件性判断：仅作评测时为 P2，如果判分要作为 RL 奖励则是 P1。
- **证据**：实测 uid 1000 可以写 `/tmp/a5-pytest-receipt.json`，tmpfs 权限为 1777。候选代码与 `PYTEST_OBSERVER` 运行在同一个 Python 进程里。
- **台账写错的地方**：台账说"在 teardown 或 `pytest_sessionfinish` 里覆盖文件就能伪造"。实际上 runner 在 `pytest.main` 返回之后才写 receipt，会把前面的覆盖冲掉。所以台账给的负面测试方法会**得出假阴性**（看起来伪造不了）。
- **真正可行的路径有两条**：
  1. 在进程内修改 `sys.modules['__main__'].receipt`；
  2. 留下后台进程，等 runner 退出后再写文件。这条与 I-34 叠加：判分容器同样不会回收进程。
- **更简单的路径**：通过 I-36 新增 `conftest.py`，用 `pytest_runtest_makereport` 直接改 outcome，连 receipt 都不用碰。
- **利用证据**：fix15 没有。
- **最小验证**：在 fixture 仓库里放一个 `conftest.py`，在 `pytest_sessionfinish` 中修改 `sys.modules['__main__'].receipt['reports']`，断言当前实现会采信这份伪造结果。

### I-36 判分只标记配置改动
- **结论**：成立。维持 P2。
- **证据**：`ImageGrader.evaluate` 中 `touched_kinds` 只把结果附加到输出里，`solved` 只由 `score_receipt` 决定。fix15 有 4/179 次判分记录了配置文件改动（boxed__mutmut-403 下的 `mutants/pyproject.toml`），4 次都是 `solved=False`。

### I-37 bridge 网络仍声明 `network_control=True`
- **结论**：设计取舍。P2→P3。
- **证据**：所有配置都是 `docker_network: none`。

### I-38 未断言镜像身份
- **结论**：部分成立。P2→P3。
- **证据**：`start()` 确实丢弃了 `image inspect` 的输出。但 `image_is_pinned` 强制要求镜像写成 `repo@sha256:<64hex>`，配合 `--pull=never`。按 digest 引用是内容寻址的，台账说的"本地 retag 可替换"对 digest 引用不成立。实测 `DEFAULT_IMAGE` 的 inspect `.Id` 与引用里的 digest 相同。剩下的只是审计记录不完整。

### I-39 manifest 缺内核与 daemon 版本
- **结论**：成立。P2→P3。
- **证据**：`h3_runner` 只记录了 `host_platform=platform.platform()`；`DockerExecutionBackend.capabilities` 里没有内核或 daemon 版本。由于一直是单宿主实验，目前不影响结论；补上它的成本很低。

## 八、文档层面的问题

1. **索引与详情一致**：39 条索引对应 39 条详情，编号连续，没有重复，也没有孤立条目。
2. **格式小问题**：
   - I-33 末尾缺少分隔线 `---`。
   - 「怎么追加新条目」第 1 步还写着"编号顺延（I-19、I-20…）"，已过时。
3. **交叉引用**：I-06↔I-30、I-15↔I-33、I-19↔I-27、I-04↔I-29 都互相指向，方向正确。I-28 与 I-32 互相引用。I-35 没有引用 I-34，但两者实际上会叠加（后台进程可以在 runner 退出后再写 receipt）。
4. **重复条目**：
   - I-06、I-15、I-30、I-33 是同一个根因（没有结构化错误码），被拆成了四条。
   - I-19 和 I-27 是同一个分支。
   - I-26 只是 I-24 的实现细节。
   - 建议合并为三条。
5. **缺验证方式**：每条都写了验证方式。但 I-35 的验证方式写错了（见 I-35），I-28 的修法范围写错了（见 I-28）。
6. **「已核实但不是问题」表**：有两行与数据不符：
   - "fix15 里没有 invalid_json/schema/unknown_tool/batch_blocked"：实际有 35 次 schema 和 2 次 batch_blocked。
   - "18 次文件工具失败"的统计方法只看了 `tool.result`。
7. **「待确认」表**：可以关闭或更新以下几行：
   - DeepSeek 是否支持 strict：支持，走 `/beta`。
   - `FILE_CODE` 路径检查是否覆盖所有工具：覆盖。
   - MCP outputSchema：server 侧是 MUST，client 侧校验是 SHOULD。
   - DeepSeek 缓存是否按块对齐：按"缓存前缀单元"完整匹配，官方没有给出块大小。
8. **讲义中的事实问题**：
   - `TOOL-CALLING.zh-CN.md`「本项目差距」一节说"两家官方都明确要求 429/503 遵守 Retry-After"，说过了。OpenAI 只针对 429；Anthropic 的 429 只在带 header 时适用，而且花费上限触发的 429 不带这个 header。两家都没提 503。
   - 同一份讲义把 "content 数组里的 refusal part" 当作 Chat 响应的形态，官方响应参考里 `message.refusal` 是 string 或 null，这一点未证实。
   - 同一份讲义 7.1 节对 Responses 规范化 strict 给出的"动机"是推测，没有标注。
   - `CONTEXT-AND-SESSION.zh-CN.md` 对 Codex head+tail 写的是"第三方分析"，其实可以换成一手来源：openai/codex commit `6138909`。
   - Claude Code `tool-results/` 一栏没有标"二手"，而且没有说明预览只留前 2 KB。
   - 台账 I-24 写"GPT-6.x 系列 0.05×"，实际只有 4 个具体型号是这个价（见 [prompt-caching](https://developers.openai.com/api/docs/guides/prompt-caching)）。

## 九、我作为审计方的不确定之处

- 数据结论全部来自 fix15，也就是 DeepSeek flash、docker_linux、rebench 任务集。换模型或任务集后，null 参数、截断、多调用批次的频率都可能不同。
- I-22 的 56% 是 `session.append_seconds` 的总量，其中还包含 SQLite 提交和 artifact 写入，没有进一步拆出 `refresh` 单独占多少。改之前建议先做一次计时拆分。
- I-24 中"遮蔽从未触发"的判断依据是 546 个内联事件的抽查，加上峰值 550k 小于阈值 880k 的推理；全量扫描（含 artifact 还原）没有跑完。
- I-34 的实测是我直接杀掉 docker CLI 进程，没有通过 `_reap_cli` 的代码路径；两者的效果都是杀宿主侧的 CLI，没有直接验证过它们等价。
- I-35 的进程内篡改路径是读代码推出来的，没有实际构造伪造用例去跑。
- I-01 的 refusal 分支和 I-05 的 Retry-After 需要真实请求才能证实，本次没有发付费请求。
- 其他 runs 目录、`docs/upgrade/evidence/**`（权限受限）都没有复核。

## 附录：未落盘的修法要点

按照只读约束，本审计没有写任何 patch。以下是最小修法的位置提示：

- **I-01**：在 `RetryPolicy.execute` 中，`elif strict and (...finish_reason...)` 这一检查去掉对 `strict` 的依赖，或者在 `AgentLoop._run_loop` 进入 ACTING 之前加同样的判断。
- **I-22**：`RunSession.append` 中，`self.refresh()` 改为 `self.state = reduce_events([...已有状态..., event])` 这种增量方式（需要让 `reduce_events` 支持从已有状态继续）。
- **I-34**：rebench 配置增加 `policy.command.docker_reap_on_timeout: true`。
- **I-28**：`RunCommandTool.execute` 的截断改为 `body[:keep//2] + 省略标记 + body[-keep//2:] + marker`。

