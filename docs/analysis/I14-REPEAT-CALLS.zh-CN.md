# I-14：重复调用对 fix15 `max_model_calls` 的解释度

只做测量，不改任何 src/、configs/、tests/。脚本 `scripts/analysis/i14_repeat_calls.py`，完整输出 `docs/analysis/i14-repeat-calls.json`（含每个 run 一行）。

## 1. 口径

- **数据范围**：`runs/fix15/*/*/*/summary.json`，共 180 个 run（30 个任务 x 3 组 x 2 次重复 r1/r2）。
- **识别 max_model_calls**：`summary.json` 的 `stop_reason == "max_model_calls"`。结果 51 个，与预期一致。这 51 个 run 的 model call 数全部等于 100（`model.settled` 里 `max_model_calls: 100`）。
- **其他 stop_reason**：completed 125，max_model_calls 51，candidate_snapshot_failed 1，response_incomplete 1，insufficient_reserve 1，model_call_error 1。后四类共 4 个，不进入对比。
- **分组**（`summary.profile`）：fix15-e-new（result_explanation）、fix15-n（next_action）、fix15-u-new（none）。三组配置里都没有 `repeat_reminder`，所以 fix15 期间 `RepeatCallDetector` 从未真正运行。表中"检测器会触发"是离线把真实的 `RepeatCallDetector` 类按每轮回放得到的。
- **工具调用来源**：事件库里每个 model call 对应一个带 `response` 的 `state.saved` 事件，取 `response.tool_calls`（按 `step_number` 去重，取最后一个）。全程只用这一个来源。不用 `tool.intent` 做主数据，只用来核对（见第 5 节）。
- **读取方式**：`EventStore(dir, readonly=True)` + `ArtifactStore(readonly=True)`，逻辑与 `RunSession._expand` 相同。超过 16 KiB 被换成 `{"artifact_ref": ...}` 的事件已还原：全部 180 个 run 共还原 24381 条，其中 51 个 max_model_calls run 共 15092 条。
- **call_key**：与 `src/runtime/tool_intervention.py` 的 `RepeatCallDetector.observe` 完全同一表达式：
  `json.dumps([name, arguments], sort_keys=True, ensure_ascii=False, allow_nan=False)`。
  脚本里复制了这一行（没有直接 import，因为检测器里它是内联在 `observe` 里，不是独立函数）。`parse_error` 或 arguments 非 dict 的调用，检测器会忽略；本批数据里这类调用为 0。
- **连续 streak**：按调用顺序（跨 model call 展平）的相邻相同 key 的最长连续段。另算了检测器口径（只看单调用的轮次，多调用轮次重置）：51 个 run 里两种口径得到的 "streak>=3" 数量都是 37。
- **重复调用占比**：某调用的 key 在本 run 更早出现过，就算一次重复调用。
- **硬停止反事实**：在每个 streak 里，第 N 次之后的调用都算"可省"。N=3 或 5。

## 2. 结果

### 2.1 max_model_calls（51）与正常完成（125）

| 指标 | max_model_calls (n=51) | completed (n=125) |
|---|---|---|
| 工具调用总数，中位 / p75 / 最大 | 104 / 107.5 / 120 | 24 / 35 / 105 |
| 不同 call_key 数，中位 / p75 / 最大 | 36 / 53.5 / 111 | 24 / 34 / 104 |
| 单个 key 出现次数最大值，中位 / p75 / 最大 | 71 / 79.5 / 99 | 1 / 1 / 4 |
| 最长连续 streak，中位 / p75 / 最大 | 71 / 79.5 / 99 | 1 / 1 / 4 |
| streak >= 3 / 5 / 10 的 run 数 | 37 / 37 / 37 | 1 / 0 / 0 |
| 单个 key 总次数 >= 3 的 run 数 | 45 | 3 |
| 重复调用占全部工具调用（合并计） | 3146 / 5378 = 58.5% | 28 / 3627 = 0.8% |
| 重复占比，run 内中位 / p75 | 67% / 76% | 0% / 0% |
| 检测器会触发的 run 数 | 37 | 1 |

37 个有 streak 的 run 里，最短 streak 为 25，所以 >=3、>=5、>=10 三档数字相同：不存在"短暂重复后恢复"的中间态，要么没有、要么长到 25 次以上。
检测器首次触发（streak 达到 3）时已用的 model call 数：中位 28，最小 4，最大 77。

### 2.2 按组

| 组 | 总 run | 触顶 | 触顶中 streak>=3 | completed | solved |
|---|---|---|---|---|---|
| fix15-u-new（none） | 60 | 31 | 27 | 27 | 17 |
| fix15-n（next_action） | 60 | 14 | 6 | 44 | 23 |
| fix15-e-new（result_explanation） | 60 | 6 | 4 | 54 | 24 |

触顶 run 的合并重复占比：u-new 65.9%，n 44.1%，e-new 54.1%。

### 2.3 硬停止的反事实（上界）

| 假设 | 可省工具调用（51 个触顶 run 合计） | 占触顶 run 全部工具调用 | 有节省的 run 数 | 每个 run 可省 model call，中位 / p75 / 最大 |
|---|---|---|---|---|
| streak 达 3 即停（N=3） | 2608 | 48.5% | 37 | 68 / 76.5 / 95（全 51 个 run 口径） |
| streak 达 5 即停（N=5） | 2532 | 47.1% | 37 | 66 / 74.5 / 93（全 51 个 run 口径） |

只看 37 个有 streak 的 run：N=3 时可省 model call 中位 71，最小 22；N=5 时中位 69，最小 20。
这些 run 即使只扣掉可省部分，用到的 model call 也不超过 100 - 20 = 80，全部低于上限 100。这只是算术上的结论，见第 4 节。

对照：125 个正常完成的 run，N=3 合计只省 1 个调用（1 个 run），N=5 省 0 个。硬停止对正常 run 几乎没有副作用。

## 3. 结论

> **结论边界（必读）**：37 个含长 streak 的触顶 run **0 个被解出**（按各 run 的 `summary.json` `solved` 复核；51 个触顶 run 中唯一解出的 marimo-8387 e-new r2 没有 streak）。因此硬停止**只能省调用和费用，不能指望提升解出率**。下文"可省 48.5% 调用""能在 80 次内结束"都是对成本的反事实上界，不是对能力的估计；不要读成"加了硬停止 agent 就变强"。要回答解出率，需要另做干预实验（例如停下后换策略），本分析没有这类证据。

51 个触顶 run 里，37 个（72.5%）含有连续相同调用的 streak，最短 25 次，中位 71 次，最长 99 次。这 37 个 run 的 model call 大部分花在同一个调用上：占触顶 run 全部工具调用的 48.5%（N=3 口径）。其余 14 个触顶 run 里，8 个没有连续 streak，但同一个 key 在整个 run 里出现 3 到 41 次（其中 7 个 >=14 次，被别的调用隔开）；只有 6 个 run 的所有调用都互不相同（单个 key 最多 1 次，如 keras-22642 r2、vyper-4801 r1/r2），这 6 个是"在探索但没收敛"，重复调用解释不了。
所以：重复调用能解释大约七成触顶（37/51），再算上非连续重复约八成八（45/51 个 run 的单 key >=3 次）；约一成多（6/51）与重复无关。
分组差异大。u-new（无干预）60 个 run 里 31 个触顶、27 个有长 streak；n 组 14 个触顶、6 个有 streak；e-new 6 个触顶、4 个有 streak。streak 型触顶几乎集中在无干预组（27/37）。触顶数与 streak 数在三组间差别明显，但本分析没有做显著性检验，也不能据此判断干预的机制。
与基线对比：正常完成 run 的最长 streak 中位 1、最大 4，重复占比 0.8%；触顶 run 的重复占比 58.5%。两者差距很大，streak>=3 基本可以单独区分"会触顶"和"正常完成"（正常 run 中仅 1 个达到 3，即 taipy-2797 e-new r2，streak=4）。触顶 run 里只有 1 个解决（marimo-8387 e-new r2，streak<3）；37 个有 streak 的 run 全部未解决。
对 I-14 的含义：在 37 个 streak run 上，硬停止（N=3 或 5）在算术上都能让它们在 80 次 model call 以内结束，且对正常 run 的误伤极小（125 个中 0 到 1 个）。N=3 与 N=5 的差别很小（2608 对 2532），因为 streak 本身很长，阈值选 3 还是 5 基本不影响节省量。

## 4. 局限

- **反事实只是上界**：把可省调用直接扣除，等于假设模型被打断后不会再产生新的无效调用。实际上硬停止后模型会改行为：可能换一个调用、可能再次循环、也可能直接放弃。节省的 model call 数不等于这些 run 会通过，也不等于它们会提前正常结束。当前数据里 37 个 streak run 全部未解决。
- **相关不等于因果**：长 streak 可能是模型已经卡住的结果，而不是卡住的原因。被打断时模型不一定有更好的下一步。
- **检测器未实际运行**：fix15 三组都没有 `repeat_reminder`。"检测器会触发"来自离线回放，没有观察到触发后模型的反应。已有 fix 系列里使用 `repeat_reminder` 的数据没有在本次分析中使用。
- **call_key 是精确匹配**：参数里多一个空格、`max_results` 不同、`head -50` 与 `head -60` 都算不同 key。因此近似重复（如同一文件换 offset 反复读、同一命令微调）没有计入，重复数是下界。
- **streak 按调用顺序展平**：同一 model call 里多个调用相同也算 streak（并行相同调用）。检测器只看单调用的轮次。两种口径在 51 个触顶 run 上都得 37，所以对本结论无影响。
- **只测了 max_model_calls 一个上限**：上限均为 100，没有分析 `response_incomplete` 等其他终止原因。
- **run 数小**：触顶 run 只覆盖 20 个任务，其中 17 个任务含 streak run，同一任务的 r1/r2 并非独立样本。

## 5. 数据问题

- `summary.json` 的 `tool_calls` 与 `tool.intent` 事件数、与 `state.saved` 展开的调用数不一致：29 个 run 的 `tool.intent` 数与展开数不同（28 个 completed，1 个 max_model_calls，canopen-613 fix15-n r1：展开 102、intent 101、summary 101）。本分析的工具调用数来自 `response.tool_calls`，比 `tool.intent` 多 1 到数个（如 mutmut-403 e-new r2：32 对 29），原因未核实。
- `facelessuser__pymdown-extensions-2807/fix15-n/r1`（response_incomplete）：事件库展开得到 92 个 model call，`summary.model_calls` 为 93。该 run 不在触顶集合，不影响结论。
- `parse_error` 或非 dict 参数的调用为 0，没有被排除的调用。
- 脚本完整运行约 20 分钟（耗时来源未单独测量，每个 run 约 4.6 秒，含还原 artifact 引用）。脚本是确定性的、离线的，不需要 LLM_API_KEY。
