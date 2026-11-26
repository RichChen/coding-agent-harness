# 两个项目，从这里开始

这组教程解决的是“知道项目在做什么，但不知道怎么启动、怎么看轨迹、怎么对应到代码”。先跑，再看数据，再读指定函数；第一遍不用研究实现细节。

| 顺序 | 教程 | 第一遍的目标 |
|---|---|---|
| 1 | [coding-harness 上手教程](HARNESS-START-HERE.zh-CN.md) | 跑修复任务，查看每轮输入输出，把 loop、工具、session 对上 |
| 2 | GRPO 上手教程（另一个项目 agentic-rl 的 `docs/tutorials/GRPO-START-HERE.zh-CN.md`，不在本仓库） | 跑 episode，查看隐藏判分，再接到 batch、更新和真实训练日志 |
| 3 | [Tool / Function Calling 协议与循环](TOOL-CALLING.zh-CN.md) | 分清模型意图与 harness 执行；能对照 Chat Completions / Responses / Anthropic / MCP 四套 schema，解释并行、错误回灌与重试 |
| 4 | [上下文与会话工程](CONTEXT-AND-SESSION.zh-CN.md) | 分清原始历史、模型视图、会话日志与外部状态；解释裁剪、压缩、摘要、缓存与多轮预算的取舍 |
| 5 | [沙箱与执行隔离](SANDBOX-AND-ISOLATION.zh-CN.md) | 分清五层隔离；说清容器、文件系统、网络、超时杀进程与防奖励/防泄题的边界 |
| 6 | [评测与轨迹分析](EVAL-AND-TRAJECTORY.zh-CN.md) | 分清四个评测问题；任务集冻结、对照实验统计、失败模式分类（卡住/空转/幻觉调用） |

第 1 份是“跑起来看”，第 3、4 份是“看协议与设计取舍”。可以并行读；读第 3、4 份时，配套的代码问题记录在 [AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md)，不要把它当成已修复清单。

**今天只做 harness 的第 1～3 节。** 跑通并能解释“读文件的结果如何进入下一轮输入”，已经完成第一轮目标。然后做失败对照，最后再碰恢复、训练、评测细节。

第一条启动命令，在 PowerShell 中：

```powershell
Set-Location D:\crq\src\coding-harness
.\.venv\Scripts\python.exe scripts/tutorial_walkthrough.py run --case fix
```

GRPO 的第一条启动命令，也可以直接从 PowerShell 执行：

```powershell
wsl -d Ubuntu -- bash -lc 'cd /home/crq/agentic-rl && .venv/bin/python scripts/tutorial_walkthrough.py run --case fix'
```

两份教程都提供 `show flow`、`turn N`、`show files`、`where`，不用自己搜运行目录。

教学运行使用固定模型回复/策略，核心循环和工具真实执行。GRPO 的环境判分使用真实 bwrap 和 grader；harness 的最终检查是简单的源文件比较。教程里明确分开教学实验和正式成绩，所有输出都写到新建的 `runs/tutorial-*` 目录。

后续学习顺序：

1. 跑通、读轨迹。
2. 把每一步输入输出指到代码块。
3. 先预测失败案例，再运行核对。
4. 理解恢复/判分/训练的边界。
5. 再深入参数校验、token 对齐、loss、沙箱等实现。

每一轮只给自己一个验收要求：能否拿着自己刚运行的文件，说明“这个值是谁产生、传给谁、失败时在哪儿看”。不要以背下所有模块名作为进度。
