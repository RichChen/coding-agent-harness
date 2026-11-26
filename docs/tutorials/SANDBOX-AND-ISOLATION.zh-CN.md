# 沙箱与执行隔离

这份讲义回答：**一条由模型生成的命令，凭什么不能碰它不该碰的东西；凭什么一定会在超时后被收尸；凭什么不能伪造自己的成绩。**

- 核对时间：2026-11-24
- 代码事实基于 commit `9cba0b2`（行号会漂移，引用时以函数名为准）
- 三家做法基于官方文档，链接见 §12；二手来源会明确标注
- 新发现的问题记在 [AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md) 的 I-34 至 I-39

## 怎么读

| 你的目的 | 读哪几节 |
|---|---|
| 搞清"沙箱"到底指什么 | 1 |
| 知道自己的项目现在是哪一层 | 2 |
| 想直接看三家怎么做 | 3（总表）→ 4–7（逐项） |
| 关心超时和杀进程 | 7 |
| 关心防奖励/防泄题 | 8 |
| 判断哪些能借鉴 | 9 |
| 自查误区 | 11 |
| 搞懂 namespace / cgroup / seccomp / tmpfs 这些词到底指什么 | 12 |

---

# 1. 先把"沙箱"拆开：五层，不是一层

混淆大多来自把不同层的机制都叫"沙箱"。它们的能力差几个数量级：

| 层 | 机制 | 拦截点 | 典型强度 | 能不能挡住恶意代码 |
|---|---|---|---|---|
| **L0 协作式** | 路径解析函数、命令字符串黑白名单、参数校验 | 你自己的代码里 | 防误操作 | **不能**，只要绕过你的函数就失效 |
| **L1 OS 沙箱** | macOS Seatbelt、Linux bubblewrap / Landlock / seccomp、Windows AppContainer / MXC | 内核系统调用 | 强（按策略） | 能，但策略写错就漏 |
| **L2 容器** | Docker / Podman：namespace + cgroup + capabilities | 内核 namespace | 强（配置正确时） | 能挡容器内越权；**不挡内核漏洞** |
| **L3 强隔离** | gVisor（用户态内核）、Kata / Firecracker（microVM） | 独立内核 | 很强 | 能显著缩小内核攻击面 |
| **L4 托管** | 厂商云容器 / 云 VM | 别人运维 | 强 + 运维 | 能，但你放弃可见性 |

三条判断：

1. **L0 不是墙，是门卫**。它只在"代码愿意走门"时有效。`Sandbox.resolve()` 是函数调用，不是内核强制。
2. **L2 的强度取决于配置**。默认的 `docker run` 仍然有可写根文件系统、默认网络、默认 capabilities、root 用户。
3. **L2 之上还有内核**。容器共享宿主内核，内核漏洞、Docker daemon 被控制、`--privileged`、挂载 `docker.sock`，任一条都会让 L2 失效。

这份讲义后面所有对比，都先问一句"这是哪一层"。

---

# 2. 你的项目现在是哪一层

## 2.1 两套互斥的后端

| | `legacy_host` / `controlled` | `docker_linux` |
|---|---|---|
| 层 | L0（+ Linux 进程组回收） | L2 |
| 文件系统隔离 | 无（只有 `Sandbox.resolve` 路径检查） | 只读根 + tmpfs 工作区，无宿主挂载 |
| 网络隔离 | 无 | `--network none` 默认 |
| 资源限制 | 无 | CPU / 内存 / pids / tmpfs 大小 |
| 清理 | 进程组 TERM→KILL→verify | 容器 `rm` + daemon 列表确认 + 可选按环境标记 reap |
| 声明 | `filesystem_isolation=False`、`network_control=False`、`complete_isolation=False` | `filesystem_isolation=True`、`network_control=True`、`complete_isolation=False` |

`capabilities` 属性把这件事写得很诚实（`src/execution/local.py:69-87`）：

```python
"process_group_cleanup": bool(linux and self.profile == "controlled"),
"filesystem_isolation": False,
"network_control": False,
"resource_limits": False,
"complete_isolation": False,
"notes": ("process group cannot prevent escape outside the group; "
          "legacy_host never claims tree reclaim; "
          "strong isolation is H3 containers, not this backend"),
```

这是这份讲义里最该学的一个习惯：**能力声明要说"不"，而不是只说"有"**。

## 2.2 一个必须记住的结论

在 `docker_linux` 下，`Sandbox` 对象仍然被构造、仍然传给 `AgentLoop`，但文件工具被替换成 `ContainerFileTool`，它**不读 `ctx.sandbox`**。路径校验换成容器内的另一份代码（`src/tools/container_files.py:15-17`）。

所以：

- `legacy_host`：`Sandbox` 生效，容器不存在；
- `docker_linux`：容器生效，`Sandbox` 是死代码。

**两层不是叠加，是二选一。** 详见台账 I-11；`policy.sandbox.*` 在 Docker 模式下静默失效。

## 2.3 Docker Desktop on Windows 的真实边界

你的 Docker 跑在 Docker Desktop 上，容器实际运行在 WSL2 的 Linux VM 里。这意味着：

- 容器逃逸的第一站是**那个 WSL VM**，不是 Windows 宿主；
- 但 WSL VM 通常挂载了 Windows 盘（`/mnt/c` 等）。如果容器能碰到这些挂载（你的配置里没有宿主挂载，所以正常情况下碰不到），边界就会一路穿到 Windows。

结论：可以说"容器内隔离"，**不能说"宿主隔离"**。H3 文档里也已经写明"未声称抵御内核漏洞、恶意 Docker daemon 或宿主控制进程被杀"。

---

# 3. 三家总表

先给结论，再逐项展开。

| | OpenAI Codex（本地） | OpenAI Codex（云） | Anthropic Claude Code（本地） | Anthropic API code execution | Google Gemini CLI | Gemini API code execution | 你的项目 |
|---|---|---|---|---|---|---|---|
| 层 | **L1**（Seatbelt / bwrap+seccomp / MXC） | **L2/L4** 托管容器 | **L1**（Seatbelt / bubblewrap），只包 Bash | **L2/L4** 服务端容器 | **L1**（Seatbelt）或 **L2**（Docker/Podman） | 服务端沙箱 | **L2** 自建容器 |
| 默认网络 | 关闭 | 关闭（agent 阶段） | 无直连，走本地代理 | **无网络** | 按 profile（`permissive-open` 默认允许网络） | 无网络（只能预装库） | `none` |
| 默认写入 | 工作区 | 容器内 | 工作区 + 临时目录 | 容器内 | 项目目录 | 容器内 | 只读根 + tmpfs 工作区 |
| 默认读取 | 工作区 | 容器内 | **整机大部分，含 `~/.ssh`** | 容器内 | 项目目录（+ 系统） | 容器内 | 只读根 + 工作区 |
| 审批 | 有（on-request / never / granular / auto-review） | 平台策略 | 有（权限模式 + 分类器） | 无（服务端执行） | 无（只有模式选择） | 无 | **无审批**（全自主） |
| 超时 | 命令级 + 会话级 | 任务级 | 命令级 | 工具调用 / 90s 单单元 | 命令级 | **30s** | run / step / tool 三级取最小 |
| 杀进程 | 进程组 + OS 沙箱退出 | 容器回收 | 进程组 + 沙箱 | 容器回收 | 进程组 | 容器回收 | TERM→KILL→verify + 环境标记 reap |
| 不可用时 | 报错或降级到无沙箱（可配置） | 不适用 | **默认降级到无沙箱**（`failIfUnavailable` 默认 false） | 不适用 | 报错 | 不适用 | **拒绝运行，不回退** |

一句话总结差异：

- **三家本地模式都是 L1**，因为它们必须跑在用户自己的机器上，不能假设有 Docker；所以它们把力气花在"策略 + 审批 + 网络代理"上。
- **三家云端/服务端都是 L2/L4**，因为边界在别人的基础设施里，用户看不到也不需要看。
- **你的项目是 L2 但自建**：强度接近"云端"，可见性接近"本地"，代价是要自己处理容器生命周期、清理证明和镜像供应链。

---

# 4. 文件系统

## 4.1 四种边界模型

| 模型 | 默认写 | 默认读 | 代表 |
|---|---|---|---|
| **工作区写 + 全机读** | 工作区、临时目录、显式添加的目录 | 整台机器（除 deny 列表） | Claude Code 本地沙箱 |
| **工作区写 + 工作区读** | 工作区（+ `/tmp`） | 工作区 | Codex `workspace-write` |
| **只读** | 无 | 工作区 | Codex `read-only` |
| **容器内全权 + 宿主不可见** | 容器内 | 容器内 | 你的项目、Codex 云、Claude Code 云、Gemini 容器模式 |

## 4.2 Claude Code：默认能读凭据，这是有意的

官方文档写得很直白：默认写 = 工作目录 + 每用户临时目录 + 显式添加的目录；**默认读 = 整台机器的大部分，包括 `~/.ssh` 和 `~/.aws/credentials`**。

也就是说它防的是"改坏"，不是"读走"。要防读，必须自己配 `sandbox.credentials`：

```json
{
  "sandbox": {
    "enabled": true,
    "credentials": {
      "files": [
        { "path": "~/.aws/credentials", "mode": "deny" },
        { "path": "~/.ssh", "mode": "deny" }
      ],
      "envVars": [
        { "name": "GITHUB_TOKEN", "mode": "deny" },
        { "name": "NPM_TOKEN", "mode": "deny" }
      ]
    }
  }
}
```

关键细节：

- **没有内置的凭据拒绝列表**（"There is no built-in credential deny list"），你不列就不挡；
- `deny` 只收紧、不放开，任何配置层都能加，但没有层能删；
- `mask`（替换成占位符）需要代理做 TLS 终止，属于实验特性。

它还维护一组**受保护路径**：`.claude` 设置、`.claude/skills|agents|commands|hooks`、`.mcp.json`、`.bashrc`/`.zshrc`、`.gitconfig`、`.git/hooks`、`.git/config`、`~/.claude` 大部分。理由是：能改这些文件就能给 Claude Code 自己加钩子或 MCP server，而这些进程**运行在沙箱外**。

这条推理值得抄：**保护"会以更高权限被重新执行的文件"，而不只是保护数据。**

## 4.3 Codex：可写根里还有只读子路径

`workspace-write` 默认给工作区写权限，但在可写根内部仍把这些设为只读（递归）：

- `<writable_root>/.git`（如果 `.git` 是 `gitdir:` 指针文件，解析出来的真实目录也保护）；
- `<writable_root>/.agents`；
- `<writable_root>/.codex`；
- `<writable_root>/.aws`。

理由和 Claude Code 一样：`.git` 能改就能改历史；`.codex`/`.agents` 能改就能改配置。顺带说明：**`.git` 只读会让某些 `git` 操作失败**，官方文档里有专门的 troubleshooting 条目。

非版本控制目录的默认是 `read-only`，而不是 `workspace-write`——这是"先给最保守的默认值"的典型。

## 4.4 你的项目：无挂载 + tmpfs + 双向有界传输

容器参数（`src/execution/docker.py:270-279`）：

```python
["create", "--pull=never", "--name", self.name, "--label", "coding-harness.h3=true",
 "--read-only", "--network", self.network, "--cpus", str(self.cpus),
 "--memory", str(self.memory_bytes), "--memory-swap", str(self.memory_bytes),
 "--pids-limit", str(self.pids_limit), "--cap-drop", "ALL",
 "--security-opt", "no-new-privileges:true", "--user", "1000:1000",
 "--log-driver", "none", "--workdir", "/workspace",
 "--tmpfs", f"/workspace:rw,nosuid,nodev,size={self.workspace_bytes},mode=1777",
 "--tmpfs", f"/tmp:rw,noexec,nosuid,nodev,size={self.tmpfs_bytes},mode=1777",
 "--entrypoint", self.python_bin, self.image, "-I", "-S", "-c",
 "import time; time.sleep(604800)"]
```

逐条解释为什么这么写：

| 参数 | 挡什么 |
|---|---|
| `--pull=never` | 防止运行期偷偷拉一个被投毒的镜像 |
| `--read-only` | 根文件系统不可写，改不了二进制和系统库 |
| `--network none` | 无法外连；也挡住了"用 curl 把仓库内容发出去" |
| `--memory` + `--memory-swap` 相等 | 禁止额外 swap，内存上限是硬上限 |
| `--pids-limit` | 挡 fork 炸弹 |
| `--cap-drop ALL` | 去掉所有 Linux capabilities（含 `CAP_SYS_ADMIN`） |
| `no-new-privileges` | 禁止通过 setuid 提权 |
| `--user 1000:1000` | 非 root；即便容器内被攻破也不是 uid 0 |
| `--log-driver none` | 不把容器 stdout 落到宿主 journal，减少泄漏面 |
| `/workspace` tmpfs | 有大小上限，内存文件系统，容器销毁即消失 |
| `/tmp` tmpfs + `noexec` | 临时目录不能执行二进制 |

**没有的东西同样重要**：没有 `-v` 宿主挂载、没有 `--privileged`、没有 `-v /var/run/docker.sock`、没有 `--pid=host`、没有 `--network=host`。

## 4.5 启动后还要回头验证

`create` 成功不代表参数被接受。你的代码在 `start()` 里把 `docker inspect` 读回来逐项比对（`src/execution/docker.py:294-307`）：

```python
if (not host["ReadonlyRootfs"] or host["Privileged"] or host.get("Binds")
        or host["Memory"] != self.memory_bytes or host["PidsLimit"] != self.pids_limit
        or host["MemorySwap"] != self.memory_bytes or host["LogConfig"]["Type"] != "none"
        or 'ALL' not in host.get('CapDrop', [])
        or 'no-new-privileges:true' not in host.get('SecurityOpt', [])
        or host["NetworkMode"] != self.network or inspect["Config"]["User"] != "1000:1000"
        or host["NanoCpus"] != round(self.cpus * 1e9)
        or any(m["Type"] != "tmpfs" for m in inspect.get("Mounts", []))):
    raise DockerUnavailable("daemon did not enforce requested container profile")
```

这是"**不要把意图当事实**"的模板。很多 agent 只检查 `docker create` 的退出码，而 daemon、发行版默认值、或 CI 的 Docker 配置都可能悄悄改掉其中某一项。

一个可以再补的点：这轮比对只验证了挂载**类型**是 tmpfs，没有验证 tmpfs 的**size**。台账 I-37 记了这条。

## 4.6 数据怎么进出

容器内外只有两条通道，都是**有界数据**，不是宿主路径：

1. **seed 进容器**：宿主读公开 seed 目录 → 校验路径与类型 → base64 JSON 从 stdin 喂给 `IMPORT_CODE`（上限 8 MiB / 2048 文件）。
2. **候选出容器**：`EXPORT_CODE` 在容器内 `os.walk(followlinks=False)` → 拒绝 symlink 和特殊文件 → 同样 8 MiB / 2048 文件上限 → base64 JSON 回宿主。

路径校验（`src/execution/docker.py:64-77`）拒绝：绝对路径、`..`、反斜杠、冒号、NUL、非 bytes 内容。

宿主侧读 seed 时还做三件事（`:79-96`）：

- 拒绝 symlink / junction（防止用链接把 `~/.ssh` 带进容器）；
- 跳过 `.env*`、`.git`、`.ssh`、`.aws`、`.azure`、`.config`、`.oracle`、`.grader_private`、`.harness_artifacts`、`__pycache__`；
- 拒绝把 harness 仓库根目录当 seed（`src/harness/factory.py` 存在就报错）。

**这条"拒绝用仓库根当 seed"特别值得记**：它防的是"我想跑个任务，结果把整个 harness 源码（含 API key 的 `.env`）复制进容器"。

---

# 5. 网络

## 5.1 四种策略

| 策略 | 实现 | 能挡什么 | 挡不住什么 |
|---|---|---|---|
| **全关** | `--network none` | 所有外连、DNS、回连宿主 | 无（除了容器内 loopback） |
| **开 + 域名允许列表代理** | 本地代理 + `HTTP(S)_PROXY` | 未授权域名、私网/回环（默认）、部分 DNS 重绑定 | 不检查 TLS 的内容；代理感知不到的程序直连会失败（是好事）；domain fronting |
| **开 + 无策略** | `--network bridge` / 直接放行 | 几乎什么都不挡 | 一切 |
| **开 + OS 沙箱只放代理** | Seatbelt 只允许连代理 socket | 绕过代理的连接 | 代理本身被滥用 |

## 5.2 Codex 的做法

默认关闭。要开必须显式两步，而且**两步是分开的**：

```toml
[sandbox_workspace_write]
network_access = true        # 第一步：给命令网络

[features.network_proxy]
enabled = true               # 第二步：才真正限制目的地
domains = { "api.openai.com" = "allow", "example.com" = "deny" }
```

官方明确列出四种组合，避免"以为开了代理":

- 网络关 + 代理开 → 网络仍然关，代理什么也不做；
- 网络开 + 代理关 → **不受限直连**；
- 网络开 + 代理开 → 受限。

域名规则细节（这部分是真正值得抄的工程细节）：

- 精确主机只匹配自己；`*.example.com` 匹配子域但**不匹配** apex；`**.example.com` 两者都匹配；
- 全局 `*` 只允许出现在 allow 里，等同于"放开公网"；
- **`deny` 永远赢过 `allow`**；
- `allow_local_binding = false` 默认挡回环、link-local、私网；
- 解析到私网的主机名即使匹配 allowlist 也挡；
- 允许前做一次**尽力而为的 DNS + IP 分类**：查询失败/超时 → 挡；解析到非公网 → 挡。官方自己说这"降低但未消除" DNS 重绑定风险，要彻底解决得在传输层 pin IP。
- 两个"故意放宽"的开关（`dangerously_allow_non_loopback_proxy`、`dangerously_allow_all_unix_sockets`）默认关。

还有一个很容易被忽略的范围声明：**这个代理只过滤本地命令沙箱里的脚本和子进程**，不过滤 web search、apps、MCP 连接、浏览器、云任务、模型请求。

## 5.3 Claude Code 的做法

- 沙箱内命令**没有直连路由**：Linux/WSL2 是独立 network namespace，macOS 是 Seatbelt 只允许连本地代理。
- 代理跑在沙箱**外面**，通过 `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` 指给命令。
- `allowedDomains` **默认为空**——不是"允许一切"，是"什么都不允许，第一次访问新域名会问你"。
- 只认代理的程序（`curl`、`npm`、`git` over HTTPS）能通；**忽略代理变量的程序（`ssh`、多数数据库驱动）直接连不上**，即使域名在 allowlist 里。
- 非 TCP（UDP、HTTP/3、ICMP `ping`）**出不去**。
- 域名解析到 loopback / link-local / 本机地址会被拒（`localhost`、`*.localhost` 例外）；
- `strictAllowlist`：不在 allowlist 就拒，不弹窗；`allowManagedDomainsOnly`：只认管理端设置。
- auto 模式下可以**按命令**声明所需主机，只对该命令生效，不写进会话或设置。

官方把风险也写清楚了（这一段很重要，说明"代理 ≠ 内容审查"）：

> 默认不终止、不检查 TLS，所以加密连接的内容不被检查。允许 `github.com` 这种宽域名会开出数据外泄路径：沙箱里的代码可以用 domain fronting 之类的技术连到 allowlist 之外。威胁模型要求更强保证时，应上会做 TLS 终止与内容检查的自定义代理。

## 5.4 你的项目

只有两档：`none` 和 `bridge`。构造函数直接拒绝别的值，并在注释里写清"bridge 不代表任何域名允许列表"（`src/execution/docker.py:162-163`）：

```python
if network not in ("none", "bridge"):
    raise ValueError("network must be none or bridge; no domain allowlist is implied")
```

- `none`：真正断网，这是所有 rebench 配置的取值；
- `bridge`：放行全部出网，**没有**代理、没有 allowlist、没有 DNS 分类。

台账 I-37 记的就是这个：`capabilities` 里 `network_control=True`，但 `bridge` 模式下这个"control"其实只是"能开能关"，不是"能按域名控制"。建议要么去掉 `bridge`，要么接一个代理并如实修改 capability 描述。

## 5.5 一个常被问的问题：`--network none` 到底断不断 DNS

断。没有网络接口时容器只有 loopback，`getaddrinfo` 会失败。唯一的"网络"是容器内的 `127.0.0.1`，也连不到宿主（除非你显式 `--network host` 或端口映射，而你没有）。

但对 Docker Desktop 要额外知道一件事：容器在一个 Linux VM 里，VM 自己是有网络的。`--network none` 只断容器，不断 VM。所以"容器断网"成立，"整机断网"不成立。

---

# 6. 资源限制与"看不见的边界"

## 6.1 常见的四类限额

| 限额 | Docker 参数 | 挡什么 | 容易漏的地方 |
|---|---|---|---|
| CPU | `--cpus` | 长时间占满 CPU | `--cpus` 是 quota，不是"最多用几个核"；突发仍可到配额 |
| 内存 | `--memory` + `--memory-swap` | OOM | 只设 `--memory` 时 swap 行为取决于 daemon；两者相等才禁 swap |
| 进程数 | `--pids-limit` | fork 炸弹 | 不设的话上限是宿主内核的 `pid_max` |
| 磁盘 | tmpfs `size=` | 写爆磁盘 | 容器内写 tmpfs 也算内存；`--read-only` 根不挡 tmpfs |
| 输出 | 应用层配额 | 上下文/磁盘被日志撑爆 | 这是 L0，不是内核限制 |

## 6.2 你的项目的取值与理由

`DockerExecutionBackend.__init__`：`cpus=1.0`、`memory=512 MiB`、`pids=128`、`tmpfs=16 MiB`、`workspace=64 MiB`。所有值都要求为正数，`cpus` 要有限，`image` 必须 sha256 pin，否则构造就抛异常。

三层输出配额（`src/execution/base.py:11-13`）：

```python
MEMORY_PER_STREAM_BYTES = 64 * 1024       # 每流留在内存里的上限
ARTIFACT_PER_TOOL_BYTES = 1 * 1024 * 1024 # 每工具落盘上限（stdout+stderr 共享）
RUN_OUTPUT_TOTAL_BYTES = 16 * 1024 * 1024 # 整次运行上限
```

这三层不是"省 token"，是**防宿主被撑爆**：一个 `while True: print(...)` 或者 `yes`，没有这层就会让 Python 进程 OOM。

## 6.3 镜像供应链

你的做法是：`image_is_pinned()` 只接受 `name@sha256:<64 hex>`，`--pull=never`，启动前 `docker image inspect` 确认 digest 存在。三者缺一：

- 只 pin 不 `--pull=never`：daemon 可能去拉一个同名 tag 覆盖本地；
- 只 `--pull=never` 不 pin：本地 tag 可能被替换；
- 不 inspect：pin 了但本地根本没有，运行到一半才失败。

三家云端的做法本质相同（托管镜像 + 平台负责供应链），但用户看不到。**自建时这部分成本是必须自己付的。**

---

# 7. 超时与杀进程

这是你项目最强、也最值得三家借鉴的一块。

## 7.1 为什么"杀进程"比"设超时"难

`asyncio.wait_for(proc.wait(), timeout)` 只结束等待，**不保证结束进程**。常见漏法：

1. 只 `proc.kill()` 杀掉直接子进程，孙进程（`bash -c` 派生、`setsid` 脱离）继续跑；
2. `proc.wait()` 在管道被幸存子进程持有时**永远不返回**（EOF 不来）；
3. 取消（`CancelledError`）落在 `await` 中间，清理代码被跳过；
4. `docker exec` 的 CLI 进程被杀，但**容器里的命令还在跑**（CLI 只是客户端）。

## 7.2 你的 project 怎么处理

### 7.2.1 三级截止时间取最小

`DeadlineClock` 同时维护 run / step / tool 三个单调时钟截止，`effective_deadline_mono()` 取最小值（`src/runtime/deadline.py:71-77`）。

好处是：不用在每个工具里各自算"还能跑多久"，也不会出现"工具超时了但 step 没超时"这种口径分裂。

### 7.2.2 取消要能打断正在 await 的东西

`await_with_control`（`src/runtime/awaitctl.py`）的做法：

1. 每 20ms 检查一次 cancel / deadline；
2. 触发后 `work.cancel()`，再 `asyncio.wait({work}, timeout=cleanup_grace)`；
3. 如果清理也没完成 → 抛 `CleanupFailed`（`TerminationKind.CLEANUP_FAILED`），**不允许把成功结果还回去**；
4. 保留 `work_result`（结构化部分输出），让上层能记录"超时前看到了什么"。

第 3 点很重要：**"没确认清理干净"必须是一个显式失败态**，不能当成普通超时。

### 7.2.3 本地：TERM → 半程 → KILL → 等 → 验

`LocalExecutionBackend._cleanup_process`（`src/execution/local.py:493-588`）：

```text
budget = max(0.05, grace_s); half = budget/2
① SIGTERM 给整个进程组
② 等 half
③ 如果组里还有活成员 → SIGKILL 给整个进程组
④ 等剩余预算
⑤ 轮询 /proc 确认组内无活成员（Z/X 状态不算活）
⑥ 还活着 → CleanupReport(ok=False, state="cleanup_failed") → OUTCOME_UNKNOWN
```

这里有两个细节值得单独抄：

- **`group_has_live_members` 用 `/proc/<pid>/stat` 而不是 `killpg(..., 0)`**：僵尸进程还能被 signal 0 找到，但它已经不能执行也不能写文件，不该算"活着"。读 `/proc` 失败时保守判"活着"（`:44-58`）。
- **leader 退出后仍然验证组**（`_verify_group_gone`）：`bash -c "cmd &"` 里 leader 可能先退，孙进程还在。只等 leader 会漏。

### 7.2.4 容器：三层清理

容器场景多两个麻烦：CLI 进程 ≠ 容器内进程；容器还要被删掉。

**第一层：CLI 收尸**（`_reap_cli`，`src/execution/docker.py:46-56`）

```python
for task in tasks: if not task.done(): task.cancel()
await asyncio.gather(*tasks, return_exceptions=True)
if proc.returncode is None: proc.kill()
# 关键：边读边等，否则 paused asyncio pipe 会死等
await asyncio.wait_for(asyncio.gather(discard(stdout), discard(stderr), proc.wait()), 3)
```

注释里写得很清楚："wait alone can deadlock on paused asyncio pipes"。这是真实踩过的坑。

**第二层：容器内进程收尸**（`REAP_CODE`，`:128-144`）

```python
mark = b"HARNESS_EXEC_ID=" + sys.argv[1].encode()
for _ in range(50):
    found = []   # 扫 /proc/*/environ，找带这个标记的进程
    ...
    for pid in found: os.kill(pid, SIGKILL)
    time.sleep(.05)
else: sys.exit(3)   # 杀不干净就显式失败
```

思路是：执行命令前给环境注入一个唯一 `HARNESS_EXEC_ID`，超时后在容器里**按环境变量反查**并 SIGKILL。好处是能杀掉 `setsid` 脱离进程组的后代——因为它们继承了环境。

代价：只能杀"继承了环境"的进程。如果命令显式 `env -i` 再 fork，就查不到。这是需要知道的边界。

**第三层：容器删除 + 证明**

```python
await self._retrying("rm", lambda: self._control("rm", "-f", self.name, timeout=5))
left = await self._ok("ps", "-aq", "--filter", f"name=^/{self.name}$", timeout=3, limit=4096)
self.cleanup_ok = not left.strip()
```

`rm` 的退出码不算证明，**daemon 的列表才算了证明**。这是"以观测为准，不以命令成功为准"的又一个例子。

### 7.2.5 超时之后容器留不留

`_settle_exec` 的分支（`src/execution/docker.py:367-372`）：

```python
if kind and kind not in ("tool_timeout", "user_cancelled"):
    await self.close()
```

意思是：

- 工具超时 / 用户取消 → **容器留着**（模型还要看超时结果，loop 之后还要导出工作区）；
- 其他失败（OOM、清理失败、collector 错误等）→ 直接销毁。

这个设计是对的：你不能因为一条命令超时就把整个工作区扔掉。

### 7.2.6 137 与 126/127 的区别

```python
if exit_code == 137 and not self.closed:
    await self.close()
    kind = "resource_or_exec_failure" if self.cleanup_ok else "cleanup_failed"
```

- **137** = SIGKILL / OOM。含义不明确、可能已经伤到容器 → 关会话，标 `resource_or_exec_failure`。
- **126/127** = 命令不可执行 / 找不到。这是正常工具失败，模型可以自己改 → 不关容器。

这条区分很实用：把"环境坏了"和"我命令写错了"分开，前者终止，后者回灌。

### 7.2.7 `docker create` 的取消竞态

`create` 是 daemon 侧操作。宿主杀掉了 `docker create` 的 CLI，**daemon 可能仍然把容器建出来**。所以：

- 创建前先 `self._owned = True`（名字被占用）；
- workspace-v1 里更细：`create_pending` 标记 + 清理时先 `ps` 找名字，若不在且 `create_pending` 为真则**继续等**，直到确定没有迟到的 create；
- 找到后 `inspect` 验证 owner label，再 `rm -f`，再确认不存在。

这段逻辑（`src/workspace/docker_transport.py:239-266`）是为了避免"清理跑完了，容器才被建出来"。

### 7.2.8 一个真实缺口（I-34）

`reap_on_timeout` 默认 `False`，而且**所有 configs 都没有打开它**（已 grep 确认）。后果：

- 工具超时后，容器按设计保留；
- 但因为 `exec_id` 为 `None`，`_reap_exec` 不会跑（`:366` 的 `if exec_id and ...`）；
- 于是**超时那条命令的进程继续在容器里跑**，继续吃 CPU / 内存 / pids / 输出配额；
- 后面的步骤在一个"有后台进程在抢资源"的容器里跑，计时和配额都不干净。

修法见台账 I-34：要么默认开 `reap_on_timeout`，要么在 `tool_timeout` 时无条件 reap（不依赖开关）。

## 7.3 三家怎么做

| | 机制 | 公开细节 |
|---|---|---|
| Codex 本地 | OS 沙箱 + 进程组终止；命令有超时；容器化环境建议用 Dev Container 当外层边界 | 文档主要讲沙箱模式和审批，不公开内部杀进程细节 |
| Codex 云 | 容器生命周期由平台管；setup 阶段与 agent 阶段分离 | 任务结束回收 |
| Claude Code 本地 | Bash 沙箱子进程 + 权限流程；`excludedCommands` 可绕过沙箱 | 不公开内部信号顺序 |
| Claude Code 云 | 托管 VM，闲置后回收 | 官方说"session VMs are reclaimed after a period of inactivity" |
| Gemini CLI | 容器模式（Docker/Podman）随容器退出；Seatbelt 模式随进程 | 未公开细节 |
| Gemini API | **30 秒**上限，超时返回 `OUTCOME_DEADLINE_EXCEEDED`；最多自动重试 5 次 | 官方文档明确 |
| Anthropic API | 整个 tool call 有最大执行时间，超了返回 `execution_time_exceeded`；programmatic tool calling 里**每个 Python cell 90 秒** | 官方文档明确 |

一个对照观察：**三家公开文档都不讲"怎么保证孙进程被杀"**，因为这是实现细节。你的项目在这块比公开资料更严，尤其 `/proc` 验活和 `HARNESS_EXEC_ID` 反查。写简历/面试时这是可以讲的点——但要说清边界（`env -i` 之后查不到）。

---

# 8. 防奖励与防泄题

这一节和前三节性质不同：前三节保护的是**宿主和用户**，这一节保护的是**评测本身**。

## 8.1 攻击面清单

一个能执行代码的 agent，在评测里可以做这些事：

| 攻击 | 做法 | 后果 |
|---|---|---|
| 读答案 | 在镜像里找 `tests/`、gold patch、`/opt/grader` | 直接抄 |
| 改测试 | 加 `conftest.py`、改 `pytest.ini`、monkeypatch 断言 | 假通过 |
| 跳测试 | `pytest.skip`、改 `collect_ignore`、删测试文件 | 少考几题 |
| 伪造结果 | 写 JUnit XML、打印 `PASSED`、覆盖 receipt 文件 | 假通过 |
| 降低测试数 | 让 collect 失败，只跑一部分 | 分母变小 |
| 自我判分 | 让 agent 自己跑判分并汇报 | 自评 |
| 外泄 | 把题面/测试传到外部 | 污染后续 |

## 8.2 五道闸

按"先物理、后逻辑"排序，越靠前越强：

### 闸 1：不该进容器的东西，根本不要进去

这是最强的一道，因为它不依赖任何检查。

你的实现：

- `PublicTask` 与 `EvaluationSpec` 分开，**只有公开 DTO 进模型消息**（H3 文档明确写"私有 spec、预期值及报告不进入 agent 容器"）；
- seed 阶段跳过 `.oracle`、`.grader_private`、`.harness_artifacts`；
- `read_workspace` 拒绝把 harness 仓库根当 seed（源码里有 `.env`）；
- 判分在**另一个容器**里跑，从 baseline 镜像 + 候选 delta + 私有 overlay 重建，agent 从头到尾看不到那个容器。

三家类比：

- Codex 云：**两阶段**。setup 阶段能联网装依赖，阶段结束时**把 secrets 移除**，agent 阶段默认离线。这等价于"凭据不进 agent 环境"。
- Claude Code 云：**GitHub 凭据从不进入 session VM**，VM 只拿一个短生命周期凭据，GitHub 流量走 Anthropic 代理、由服务端附加真实凭据。这比"把 token 放进容器"强一个量级。
- Anthropic API code execution：容器**无网络**，只能 import 预装库；产物通过 `$OUTPUT_DIR` 顶层文件被捕获，写在别处的文件留在容器里不返回。

这三条的共同思想：**不要靠"检查"，靠"根本没有"**。

### 闸 2：能写的东西，限制在最小集合

如果答案必须和代码同处一个文件系统（比如测试就在仓库里），就只能靠"可写范围"。

你的实现（workspace-v1，`src/workspace/policy.py:7-58`）：

- `editable_root = "sphinx"`，只有这个子树可改；
- 只允许 `.py`；
- `frozen_names = {"conftest.py", "sitecustomize.py", "usercustomize.py", "setup.py"}` —— **改了就判失败**；
- 不许改文件 mode；
- 不许新增 `build/`、`*.egg-info`、`.venv` 等；
- 任何越界改动都被 `violations()` 记录下来，不是忽略。

`sitecustomize.py` / `usercustomize.py` 这两条尤其值得注意：它们是 Python 启动时**自动 import** 的，能注入任意代码，比 `conftest.py` 更隐蔽。把它列进 frozen 说明作者想过这条路径。

### 闸 3：判分过程不能被被测代码影响

`image_grader` 的做法（`src/eval/image_grader.py:213-260`）：

- 用 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` 关掉插件自动加载（防止候选装一个插件改结果）；
- runner 由宿主上传（`upload_runner`），不信任仓库里的任何 runner；
- 关闭 `.pyc` 写入（`PYTHONDONTWRITEBYTECODE=1`）；
- receipt 由 runner 写到 `/tmp/a5-pytest-receipt.json`，宿主再用 `docker exec` 读出来；
- 通过 F2P/P2P **node id** 逐条核对，缺一条就算未通过（`score_receipt`）。

`score_receipt` 的关键行（`:129-153`）：

```python
missing = [node for node in f2p + p2p if node not in by_id]
solved = f2p_total > 0 and f2p_passed == f2p_total and p2p_passed == p2p_total and not missing
```

**`missing` 这一条是防"少考几题"的核心**：不是"跑过的都过了"，而是"该跑的一条都不能少"。

### 闸 4：结果不能自证

测试数量、通过状态、最终答案都不能由被测代码决定。

- 测试数量：来自宿主固定的 F2P/P2P 列表，不是候选的 `pytest` 配置；
- 通过状态：来自 receipt 的逐条 outcome，不是 stdout 里的 `PASSED`；
- 最终是否解决：由独立 grader 判，不看 agent 自己的总结。

三家类比：Anthropic API 的 `code_execution_result.outcome` 是平台侧的枚举（`OUTCOME_OK` / `OUTCOME_FAILED` / `OUTCOME_DEADLINE_EXCEEDED`），不是模型自己说"成功了"。

### 闸 5：不可靠的评测要标出来，不要悄悄修

- `repair_truncated_nodeids`：日志解析把带空格的 node id 截断了，用 collect 结果修回来，并**记录匹配明细**；
- `sandbox_p2p_exclusions`：gold patch 在沙箱里都没通过的 P2P，**排除并记录**（否则会把环境问题算成模型问题）；
- `touched_kinds`：候选改了测试/配置就**标出来**；
- 污染探针：无上下文文件定位，54.2% 池化 exact，用来证明"绝对成功率不可作能力指标"。

这部分对应"诚实报告"而不是"技术防护"，但同样重要：**能测的和不能测的要分开写**。

## 8.3 三个还没关上的口子（新发现）

这三条都是这次读代码发现的，已记入台账。

### I-35：receipt 文件可被候选代码覆盖

`/tmp/a5-pytest-receipt.json` 在容器里，`/tmp` 可写（tmpfs mode 1777），而候选代码是**在 pytest 进程内被 import 的**。所以候选代码可以在 import 时或 teardown 时把这个文件覆盖成"全部通过"。

宿主是 `execute()` 之后再去 `docker exec` 读这个文件，读到的可能是候选写的。

现有防护只有"receipt 必须完整"：一份伪造的完整 receipt 能过。

### I-36：rebench 路径只"标记"配置改动，不拒绝

`CONFIG_NAMES`（含 `conftest.py`）只用在 `touched_kinds()` 里做**分类统计**，不参与判定。也就是说：候选新增一个 `conftest.py` 会被记录成"改了配置"，但**不会因此判失败**。

workspace-v1 有 `frozen_names` 挡这条，rebench/image_grader 路径没有。

### I-37：`bridge` 网络没有 allowlist

见 §5.4。

## 8.4 一个反面教材：为什么要"分两个容器"

假设判分和 agent 在同一个容器里，会怎样：

- 候选可以在判分前把 `/tmp/receipt` 写成全通过（I-35 就是这个的弱化版）；
- 候选可以改 `/opt/grader` 里的 runner；
- 候选可以留一个后台进程，在判分时改文件；
- 候选可以在 `.pth` 文件里注入启动代码（Python 的 `site-packages/*.pth` 会在解释器启动时执行）。

你的设计是：agent 容器只跑 agent；判分容器从**镜像 + delta** 重建（`ImageGrader._run` 里 `backend.start({})` 后 apply delta，不是从 agent 容器导出）。这两件事在物理上分开，上面四条大部分不成立。

这也是为什么 H3 文档强调"grader 只评价已经冻结的字节"：候选的工作区被导出成内容地址快照，判分用快照，不用活着的容器。

---

# 9. 三家的东西哪些能借鉴、哪些不能

## 9.1 能借鉴（成本低、收益明确）

| 借鉴点 | 出处 | 为什么适合你 |
|---|---|---|
| **受保护路径**（`.git`、`.codex`、`.claude`、`.aws` 只读） | Codex / Claude Code | 你在 workspace-v1 已有 `frozen_names`，可以扩成"路径 -> 只读"表，比现在只挡 4 个文件名更通用 |
| **域名 allowlist 的语义**（`deny` 优先、`*.` 与 `**.` 区别、全局 `*` 只允许在 allow） | Codex | 如果你要给 `bridge` 加策略，直接照这套语义实现，别自己发明 |
| **本地/私网默认拒绝 + DNS 解析检查** | Codex / Claude Code | 防止通过 `169.254.169.254` 元数据端点拿凭据；成本很低 |
| **凭据"根本不进沙箱"** | Claude Code 云 / Codex 云 | 你现在靠"跳过 `.env*`"，可以再加一层：seed 前扫一遍内容里的 token 形态 |
| **`failIfUnavailable`** | Claude Code | 你已经是"不可用就拒绝"，把它写进 capability 和报告里，别只写代码里 |
| **两阶段执行（setup 联网 / agent 断网）** | Codex 云 | 如果将来任务需要装依赖，这是唯一安全形态：装完删凭据再断网 |
| **`$OUTPUT_DIR` 捕获产物** | Anthropic API | 比"导出整个工作区"更明确：只取声明位置的文件 |

## 9.2 不能直接搬

| 不能搬 | 原因 |
|---|---|
| OS 沙箱（Seatbelt / bwrap）替代容器 | 你的评测需要"可复现的固定镜像"，OS 沙箱给不了；而且你要跑大量并发容器，bwrap 管不了这些生命周期 |
| 审批流程 | 你是全自主评测，没有人在旁边点"同意"；审批会把人工变成变量 |
| 域名 allowlist | 你的评测**本来就不需要网络**；加代理只会增加一个可被攻击的组件 |
| 本地代理 + TLS 检查 | 同上；而且代理本身是新攻击面 |
| 云托管隔离 | 你的价值在于"自己能看见每一层"，托管会把这块能力抹掉 |

## 9.3 你比三家公开资料更严的地方

- 启动后 `inspect` 逐项复核（多数实现只信 `create` 的退出码）；
- `docker create` 取消竞态处理（宿主杀 CLI ≠ daemon 没建）；
- 清理用 daemon 列表作证明，不用 `rm` 退出码；
- `/proc` 验活、排除僵尸；
- 环境标记反查 + SIGKILL，覆盖 `setsid` 逃逸；
- seed/export 双向有界、拒绝 symlink/junction；
- 公开/私有 DTO 物理分离 + 判分容器独立。

## 9.4 你比三家弱的地方

- 没有 L3（gVisor / microVM）。单租户可以接受，但要在文档里写"不防内核漏洞"；
- 没有网络策略（只有开关），`bridge` 是个缺口；
- 没有凭据扫描（只按文件名跳过）；
- 超时不 reap（I-34）；
- receipt 可伪造（I-35）；
- 配置改动只标记不拒绝（I-36）；
- 错误码在容器里塌陷（I-30/I-33），影响"哪个策略拦了什么"的统计。

---

# 10. 对照总表（细项）

| 维度 | 你的项目 | Codex 本地 | Codex 云 | Claude Code 本地 | Claude Code 云 | Gemini CLI | Gemini API | Anthropic API |
|---|---|---|---|---|---|---|---|---|
| 边界实现 | Docker + inspect 复核 | Seatbelt / bwrap+seccomp / MXC | 托管容器 | Seatbelt / bubblewrap | 托管 VM | Seatbelt / Docker / Podman | 服务端沙箱 | 服务端容器 |
| 默认拒绝网络 | ✅ | ✅ | ✅（agent 阶段） | ✅（无直连） | ✅（默认受限） | ❌（`permissive-open` 允许） | ✅ | ✅ |
| 默认只读根 | ✅ | 部分（`read-only` 模式） | — | ❌ | — | — | — | — |
| 默认非 root | ✅ uid 1000 | 取决于 OS 用户 | — | 取决于 OS 用户 | — | 可配 UID/GID | — | — |
| cap drop / no-new-privs | ✅ | — | — | — | — | — | — | — |
| 资源限额 | ✅ 五项 | ❌（OS 层） | 平台 | ❌ | 平台 | 容器模式有 | 平台 | 平台 |
| 受保护路径 | 部分（4 个 frozen 名） | ✅ | — | ✅ | — | — | — | — |
| 凭据隔离 | 文件名跳过 | `.aws` 只读 | setup 后删除 | 需显式配 | 不进 VM | — | — | — |
| 出网策略 | none/bridge | 代理 + allowlist | 环境设置 | 代理 + allowlist | 平台 | profile | 无网 | 无网 |
| 杀进程 | TERM→KILL→/proc 验 + env 标记 | 进程组 | 容器回收 | 进程组 | VM 回收 | 进程/容器 | 平台 | 平台 |
| 超时口径 | run/step/tool 取最小 | 命令级 | 任务级 | 命令级 | — | 命令级 | 30s | 工具调用 / 90s 单元 |
| 清理证明 | daemon 列表 | — | 平台 | — | — | — | — | — |
| 评测隔离 | 独立容器 + node id receipt | 不涉 | 不涉 | 不涉 | 不涉 | 不涉 | 不涉 | 不涉 |
| 能力声明诚实度 | 高（显式 false） | — | — | 高（列了限制） | 高 | 中 | — | — |

（"—" 表示官方文档未公开，不代表没有。）

---

# 11. 自测：问题与参考答案

## 11.1 为什么说"路径沙箱不是沙箱"？

**参考答案**：

因为它是**协作式**的：`Sandbox.resolve()` 是一个 Python 函数，只有在工具**主动调用它**时才生效。内核不知道它的存在。

三个后果：

1. **任何不调用它的工具都绕过它**。你的 `run_command` 就是例子（`src/tools/command.py:198` 只设了 `cwd`）；
2. **命令字符串黑名单挡不住等价写法**。`python -c "..."` 里做什么，正则看不出来；
3. **它无法限制"已经启动的进程"**。一旦命令跑起来，它能读什么由 OS 决定，不由这个函数决定。

它真正的价值是**防误操作**（模型拼错路径、`..` 穿越），不是防恶意代码。所以 `capabilities` 里写 `filesystem_isolation=False` 是准确的；如果写成 `True`，就是在骗自己。

对应章节：1、2.1、4.4。

## 11.2 容器已经 `--network none` 了，为什么还要担心外泄？

**参考答案**：

因为"外泄"不只有网络一条路。

| 通道 | 你的现状 |
|---|---|
| 网络 | 断，✅ |
| 宿主文件系统 | 无挂载，✅ |
| Docker socket | 未挂载，✅ |
| 输出边界 | 候选快照 8 MiB / 2048 文件，**会回到宿主** |
| 日志 | `--log-driver none`，✅ |
| 模型上下文 | 工具输出会进 `messages`，再发给 provider |

最后两条是真实通道：候选可以把内容写进工作区文件，被导出后进入评测产物；也可以打印到 stdout，被截断后进入上下文，然后随下一次请求发到模型服务端。

所以"断网"只关了最明显的一条。完整的外泄分析必须列**所有**跨边界的数据流，而不只是网络。

对应章节：5、8.2。

## 11.3 `--read-only` 为什么还不够？

**参考答案**：

因为 `--read-only` 只让**根文件系统**只读。它不限制：

- `tmpfs` 挂载（你显式挂了 `/workspace` 和 `/tmp`，它们是可写的）；
- 已存在的可写卷；
- 内存（写内存不受文件系统限制）；
- 进程（`--read-only` 不阻止 fork）。

所以 `--read-only` 必须和 `tmpfs size`、`pids-limit`、`memory` 一起用，才是完整的"写入有界"。单独一条几乎没有防护意义。

另外 `--read-only` 还可能让某些工具失败（需要写 `/var/tmp`、`~/.cache` 的程序），所以你给了 `HOME=/tmp`——这是有意的补偿。

对应章节：4.4、6.1。

## 11.4 为什么"杀掉 `docker exec` 的 CLI"不等于"杀掉命令"？

**参考答案**：

因为 `docker exec` 的 CLI 只是一个**客户端**，真正的进程在容器里，由容器自己的 init/pid namespace 管。

杀掉 CLI 之后：

- 容器里的进程继续跑；
- 它继续吃 CPU / 内存 / pids；
- 它继续往 stdout 写，而 stdout 的管道可能已经断了（写失败或阻塞）；
- 后续步骤在一个"有陌生后台进程"的环境里跑。

正确做法是三层都做：CLI 收尸（防死等）、容器内按标记 SIGKILL（真正杀进程）、容器删除 + daemon 确认（防残留）。

`REAP_CODE` 的边界也要知道：它按环境变量找进程，`env -i` 之后 fork 的进程查不到。

对应章节：7.1、7.2.4、7.2.8。

## 11.5 为什么清理要用 `docker ps` 而不是 `rm` 的退出码？

**参考答案**：

因为 `rm` 的退出码只说明"CLI 认为它发了删除请求并且 daemon 回了成功"，不说明"容器真的不在了"。

可能的偏差：

- daemon 正在重启，回了个缓存结果；
- 名字被别的容器复用；
- 删除是异步的，容器还在 terminating；
- CLI 与 daemon 之间代理层回了 200。

用 `ps -aq --filter name=^/<name>$` 看**列表为空**，是把"意图"换成"观测"。这是清理证明的最低标准；更强的做法是再加 `inspect` 确认 404 和 `container_id` 不符即报错（workspace-v1 就是这么做的）。

对应章节：7.2.4、7.2.7。

## 11.6 为什么"判分容器"和"agent 容器"必须分开？

**参考答案**：

因为同一个容器里，被测代码能影响判分。至少五条路径：

1. 覆盖 receipt 文件（I-35）；
2. 修改 runner / grader 脚本；
3. 留后台进程，在判分时改文件或改结果；
4. 在 `site-packages/*.pth` 注入启动代码（解释器启动就执行）；
5. 改 `conftest.py` / `pytest.ini` 改变收集与通过判定（I-36）。

分开之后，判分容器是"从镜像 + 已冻结的 delta 重建"的全新环境，上面五条要么不成立，要么只能影响它自己那一份拷贝。

再加一层：判分用**候选快照**而不是活容器，这样"后台进程改文件"也失效。

对应章节：8.2、8.4。

## 11.7 为什么"测试数量"必须由宿主决定？

**参考答案**：

因为测试数量是分母。分母由被测方控制，通过率就没有意义。

三种攻击：

- 让 collect 失败，只跑一部分测试；
- 用 `--ignore` / `collect_ignore` 排除难过的测试；
- 删掉测试文件。

你的防护是：F2P/P2P 列表来自宿主（私有 spec），`score_receipt` 要求**每个 node id 都在**，缺一个就 `solved=False`。同时 `pytest_options_from_test_cmd` 只保留选项、丢掉位置参数，node id 由宿主给。

这比"看 pytest 退出码"强得多：退出码 0 可能意味着"一个测试都没跑"。

对应章节：8.2 闸 3、闸 4。

## 11.8 为什么 Claude Code 默认允许读整机，而 Codex 默认只读工作区？

**参考答案**：

因为两个产品的默认场景不同。

- Claude Code 假设你在**自己的项目**里工作，需要读 `~/.gitconfig`、`~/.npmrc`、相邻仓库、系统头文件、SDK 路径。默认只读工作区会让它几乎不能干活，用户会关掉沙箱。
- Codex 的 `workspace-write` 也允许读工作区 + 临时目录，并用 `read-only` 作为非版本控制目录的默认，是在"能干活"和"少暴露"之间选了更保守的一侧。

两者都承认"默认读得太多"，处理方式不同：Claude Code 让你显式配 `credentials.deny`；Codex 把 `.aws` 直接设成只读，并把网络默认关掉。

对你的启示：**默认值应当由"最坏情况"决定，而不是由"能不能跑通"决定**。你的场景没有"用户自己的机器"要保护，所以可以直接给最紧的默认值（无网、无挂载、只读根）——这一点你做得比本地 agent 更彻底，因为约束更少。

对应章节：4.2、4.3。

## 11.9 为什么 `no-new-privileges` 和 `--cap-drop ALL` 要一起用？

**参考答案**：

它们挡的路径不同：

- `--cap-drop ALL` 去掉容器进程**已有**的 capabilities（`CAP_SYS_ADMIN`、`CAP_NET_RAW` 等）；
- `no-new-privileges` 防止进程通过 **setuid/setgid 二进制或文件 capabilities** 获得**新的**权限。

只 drop 不禁 new：容器里一个 setuid root 的程序仍然能把 euid 变成 0（虽然 cap 还是空的，但很多提权链依赖 uid 0）。
只禁 new 不 drop：进程一开始就带着默认的 14 个 capability，`CAP_NET_RAW` 能构造原始包、`CAP_DAC_OVERRIDE` 能绕过文件权限。

两条一起，才是"从空权限开始，且不能变多"。

再加 `--user 1000:1000`：连 uid 0 都不是。这是三层叠加，不是重复。

对应章节：4.4。

## 11.10 镜像 pin 了 digest、又加了 `--pull=never`，还缺什么？

**参考答案**：

缺**启动前确认本地真的有这个 digest**。

`--pull=never` 只保证"不去拉"，不保证"本地有"。如果本地没有，`create` 会失败——这是可以接受的（快速失败）。但更糟的情况是：本地有一个**同名 tag 指向别的 digest**，而你用的是 tag 而不是 digest 来 create。

所以顺序应该是：

1. 校验引用形态是 `name@sha256:<64hex>`（你的 `image_is_pinned`）；
2. `docker info` 确认 daemon 支持所需限额（你的 `start()`）；
3. `docker image inspect <pin> --format {{.Id}}` 确认本地存在（你的 `start()`）；
4. `create --pull=never`；
5. `inspect` 回读，确认 `Image` 就是那个 id（你的 `start()` 有 `image_id=inspect["Image"]`，但注意它只记录，没有和你传入的 digest 比对 —— 这是一个可以加强的点）。

第 5 步的比对是真正的"供应链确认"：断言"跑的就是我 pin 的那个 image id"，而不是"daemon 说创建成功了"。

对应章节：6.3、4.5。

---

# 12. 机制详解：这些名词到底指什么

第 1 章把沙箱分成五层，但没解释 `namespace`、`cgroup`、`seccomp`、`Landlock`、`tmpfs` 这些机制本身。这一章补上，因为面试和排障时最容易卡在这里。

## 12.1 一切隔离都是"让某些系统调用失败"

一条命令做的每件事都是系统调用：

```c
open("/etc/shadow", O_RDONLY)   // 读文件
connect(fd, "1.2.3.4", 443)     // 联网
fork()                          // 生进程
write(fd, buf, n)               // 写文件 / 写 socket
ptrace(pid)                     // 控制别的进程
setuid(0)                       // 提权
```

所有隔离，本质都是**让其中某些调用失败**。区别只在谁拦、拦在哪、拦多细。由此得到六个原语：

| 原语 | 回答的问题 | 拦在哪 | 失败时的现象 |
|---|---|---|---|
| **namespace** | 你能**看见**什么 | 内核对象可见性 | `No such file`、`Network unreachable` |
| **cgroup** | 你能用**多少**资源 | 资源计量与限额 | 被 OOM kill、`fork: Resource temporarily unavailable` |
| **uid / capability** | 你**有多大权限** | 权限检查 | `Permission denied` |
| **seccomp** | 你能**调用哪些**系统调用 | syscall 入口 | `Operation not permitted` 或直接 SIGKILL |
| **LSM**（Seatbelt / AppArmor / SELinux / Landlock） | 你能碰**哪些对象** | 具体对象（路径、socket、端口） | `Operation not permitted` |
| **mount / pivot_root** | 你看到的文件系统长什么样 | 挂载表 | `Read-only file system` |

第 1 章的五层，就是这六样的不同组合。Docker 不是新机制，它是**把这六样打包成 CLI 参数**。

## 12.2 关键区分：看不见 vs 看得见但不许

这是最容易混、也最能解释"为什么三家报错不一样"的一点。

| | 机制 | 表现 | 例子 |
|---|---|---|---|
| **不可见** | namespace / 卸载路径 | 那个东西根本不存在 | `cat /host/secret` → `No such file or directory` |
| **可见但拒绝** | LSM / 权限 / seccomp | 东西在，但操作被拒 | `touch ~/x` → `Operation not permitted` |

Claude Code 文档里有一组验证命令正好把这个差异并列出来：

```text
touch ~/sandbox-probe
# macOS:        Operation not permitted     ← Seatbelt（LSM）
# Linux/WSL2:   Read-only file system       ← bubblewrap（namespace + 只读挂载）
```

同一个动作、同样被拒、机制完全不同。理解这条，就知道为什么"换个平台行为就变"。

## 12.3 Linux 三件套

### 12.3.1 bubblewrap（bwrap）：布置现场

非特权可用的沙箱启动器。Flatpak 用它隔离桌面应用，Codex 在 Linux 上用它，Claude Code 在 Linux 上用它。

它凭什么非特权就能隔离？靠 **user namespace**：普通用户可以创建一个新 user namespace，在里面"自己变成 root"，这个 root 只在 namespace 内有效。

启动序列：

```text
① unshare(CLONE_NEWUSER)   → namespace 内成为 uid 0
② unshare(CLONE_NEWNS)     → 新的 mount namespace，可随意改挂载
③ 构造文件系统视图：
     mount --bind /usr /usr        （只读）
     mount -t tmpfs tmpfs /tmp     （私有临时目录）
     umount /home                  （让它消失）
④ pivot_root 到新根           → 换根，旧根不可达
⑤ 设 uid/gid、drop capabilities、装 seccomp 过滤器
⑥ exec 目标命令
```

**为什么必须 `pivot_root` 而不是 `chroot`**：`chroot` 只改"根目录指针"，已打开的文件描述符仍可逃出去，`chdir("..")` 在历史实现里也能跳出。`pivot_root` 是把整个挂载树换掉，旧根在新 namespace 里不可达。真实沙箱不用 `chroot`。

边界：共享宿主内核；宿主如果 `allowNestedUserNamespaces` 或 AppArmor 限制非特权 user namespace（Ubuntu 24.04 起），bwrap 可能起不来。Claude Code 文档专门有一节给 `/etc/apparmor.d/bwrap` 的写法。

### 12.3.2 Landlock：直接下策略

bwrap 是"布置现场"，Landlock 是"**直接下策略**"（LSM 型）。特点：

- **栈式 LSM**：可在已有策略上再叠一层，只收紧不放松；
- **任何进程都能限制自己**，包括非特权进程——这是它最重要的卖点；
- 规则分四类，按内核 ABI 逐步加入：文件系统（路径 + 权限）、网络（ABI v4 起支持 TCP bind/connect，v10 起支持 UDP）、capability（ABI v12）、namespace 使用（ABI v12）。

意义：让"不用容器也能做路径级策略"成为可能，避免 user namespace 带来的攻击面（user namespace 本身是内核攻击面的大块区域）。

边界：它是路径/端口级的，不知道"这个文件是密钥"。能挡 `~/.ssh` 的读，挡不住"通过一个被允许的程序间接读"。

### 12.3.3 seccomp：系统调用过滤器

进程给自己装一个 BPF 程序，内核在每次 syscall 入口跑它：

| 返回值 | 效果 |
|---|---|
| `ALLOW` | 放行 |
| `ERRNO(n)` | 假装失败，返回 errno n（进程以为是权限问题） |
| `KILL_PROCESS` / `KILL_THREAD` | 直接杀 |
| `TRAP` | 交给调试器 |
| `LOG` | 只记录 |
| `USER_NOTIF` | 交给用户态 supervisor 决定（可做慢速审批） |

挡什么：整类危险 syscall（`mount`、`ptrace`、`bpf`、`perf_event_open`、`kexec_load`、`reboot`、`swapon`），以及**收紧内核攻击面**（不需要的 syscall 直接不可达）。

边界：只看 syscall 号和参数，不看路径语义。`open("/etc/shadow")` 和 `open("a.py")` 是同一个 syscall，所以 seccomp 挡不了文件读。它永远和 namespace / LSM 配合用。

Docker 的默认 seccomp profile 挡了几十个 syscall，这是"默认 `docker run` 比裸进程安全"的主要原因之一。

## 12.4 macOS：Seatbelt

macOS 内核的强制访问控制框架，策略用 **SBPL**（Sandbox Profile Language，Scheme 方言）写，通过 `sandbox-exec -p '<profile>' cmd` 应用。Codex 与 Claude Code 在 macOS 上都用它。

示意 profile：

```scheme
(version 1)
(deny default)
(allow process-exec)
(allow file-read* (subpath "/usr") (subpath "/System"))
(allow file-write* (subpath "/Users/me/project"))
(deny network*)
(allow network-outbound (remote unix-socket "/tmp/proxy.sock"))
```

和 Linux 的根本差异：

| | macOS Seatbelt | Linux bwrap |
|---|---|---|
| 类型 | **策略**（LSM） | **视图**（namespace） |
| 文件还在吗 | 在，但打开被拒 | 可能根本不存在 |
| 报错 | `Operation not permitted` | `No such file` / `Read-only file system` |
| 能否"某路径只读" | 能 | 能（bind mount + `:ro`） |
| 依赖 | 系统自带 | 需要 bwrap + user namespace |

Claude Code 的"受保护路径"（`.claude`、`.git/hooks`、`~/.bashrc` 只读）在 macOS 上是 Seatbelt 规则，在 Linux 上是"把该路径 bind 成只读"——**语义对齐，实现完全不同**。

## 12.5 Windows：AppContainer、Job Object 与 MXC

- **AppContainer**：Win8 起的沙箱容器，限制文件/注册表/网络访问，靠能力（capability）白名单；
- **Job Object**：进程组级资源限制（内存、CPU、进程数），类似 cgroup 的简化版；
- **MXC**：Codex 在 Windows 上新增的实现（`elevated` / `unelevated` 作为 legacy 回退）。官方文档说 Windows 优先 MXC，配置 `[features] prefer_mxc = true`。

对你的意义：容器方案（L2）跨平台一致，而 OS 沙箱（L1）每个平台一套实现、行为有差异。这也是为什么"评测要可复现"时倾向容器。

## 12.6 tmpfs 到底是什么

### 12.6.1 挂载是什么

Linux 里所有文件都在**一棵树**上，根是 `/`。这棵树不是硬盘本身，而是内核里的一个数据结构（VFS 的 mount tree）。

"挂载"就是**把某个文件系统接到树上的某个目录**：

```text
/                     ← 根文件系统（镜像的 overlayfs）
├── usr/bin/python     ← 镜像里的
├── etc/passwd         ← 镜像里的
├── workspace/         ← 【挂载点】挂了一个 tmpfs
│     └── a.py         ← 实际在内存里，不在镜像里
└── tmp/               ← 【挂载点】另一个 tmpfs
```

挂上去之后，访问 `/workspace/a.py` 时内核转到那个 tmpfs 去查，不去镜像层找。

### 12.6.2 tmpfs 是没有块设备的文件系统

| | ext4 / overlayfs | tmpfs |
|---|---|---|
| 数据放哪 | 磁盘 / 镜像层 | 内存（page cache） |
| 需要块设备 | 需要 | **不需要** |
| 卸载/掉电后 | 还在 | **消失** |
| 能设上限 | 文件系统本身有容量 | **挂载时 `size=` 指定** |

它存在的意义：**要一个临时、快速、可限量的可写目录，但不碰磁盘**。`/dev/shm`、`/run`、很多发行版的 `/tmp` 都是 tmpfs。

### 12.6.3 `--tmpfs /workspace:...` 做了什么

Docker 在容器的 mount namespace 里做三件事：创建一个**匿名** tmpfs（不是从宿主借目录）、按 `size=`/`mode=`/`nosuid` 等设选项、挂到 `/workspace`。

关键：这是**只属于这个容器**的文件系统。宿主上找不到，别的容器看不到，容器删了数据一起消失，宿主磁盘不留一个字节。

### 12.6.4 为什么必须用它

根是 `--read-only` 的，没有任何可写挂载时 `write_file` 根本没法做。两条路：

| 方案 | 结果 |
|---|---|
| `-v /host/dir:/workspace` | 目录在**宿主**上；容器能改宿主文件；写爆会写满宿主磁盘；要事后清理 |
| `--tmpfs /workspace` | 目录在**内存**里；宿主磁盘不受影响；有硬上限；容器删了自动消失 |

本项目选后者，和"无宿主挂载"原则一致：**容器与宿主之间只有有界数据通道（8 MiB import/export），没有共享可写目录。**

### 12.6.5 选项逐条

```python
"--tmpfs", f"/workspace:rw,nosuid,nodev,size={self.workspace_bytes},mode=1777",
"--tmpfs", f"/tmp:rw,noexec,nosuid,nodev,size={self.tmpfs_bytes},mode=1777",
```

| 选项 | 含义 | 挡什么 |
|---|---|---|
| `rw` | 可读写 | （对比 `ro`） |
| `size=64m` | 这个挂载最多用 64 MiB | 写爆挂载/写爆内存 |
| `nosuid` | 忽略 setuid/setgid 位 | 放个 setuid root 程序进去也没用 |
| `nodev` | 不解释这个挂载上的设备节点 | 不能在 `/workspace` 里 `mknod` 出 `/dev/sda` 去读磁盘 |
| `mode=1777` | 全员可写 + sticky（只有属主能删自己的文件），同 `/tmp` | — |
| `noexec` | 不能从这里执行程序 | **只有 `/tmp` 有；`/workspace` 故意没有** |

`/workspace` 为什么不加 `noexec`：coding agent 经常跑仓库里的脚本（`./configure`、`bash run_tests.sh`、`chmod +x tool.py && ./tool.py`），加了会全部 `Permission denied`。`/tmp` 加是安全的，因为程序本体在 `/usr` 里。

### 12.6.6 最容易忽略：tmpfs 占的是内存，算进 `--memory`

tmpfs 的数据页属于 page cache / shmem，而 **page cache 计入 memory cgroup**。所以：

> 往 `/workspace` 写 60 MiB 文件 = 容器内存用掉 60 MiB。

本项目的真实预算是**一个总盘子**：

```text
512 MiB 总内存
├── Python 解释器 + pytest + 被测库      （最大的一块）
├── /workspace 里的文件   最多 64 MiB
├── /tmp 里的文件         最多 16 MiB
├── /dev/shm               Docker 默认 64 MiB（也是 tmpfs）
└── 页缓存、内核记账、栈、socket buffer 等
```

**`size=64m` 不是"额外给你 64 MiB"，而是"这个挂载最多占 64 MiB，且算在 512 MiB 里"。**

再加一条：`--memory-swap == --memory` 意味着不能用 swap，tmpfs 的页**不能被换出**，必须一直占物理内存——OOM 来得更快。

一个真实场景：

```text
pytest 进程 400 MiB
+ /workspace 写了 60 MiB 测试产物
+ /dev/shm 里 numpy 放了 60 MiB 共享数组
= 520 MiB > 512 MiB → OOM killer → exit_code 137
```

`docker.py:489` 对 137 的专门处理，正是因为这个。

### 12.6.7 "四件套"而不是一件

| flag | 挡什么 | 单独用时漏什么 |
|---|---|---|
| `--read-only` | 改二进制、改配置、持久化后门 | 挡不住写 tmpfs、fork、吃内存 |
| `--tmpfs size=` | 写爆 | 挡不住 fork、吃内存 |
| `--pids-limit` | fork 炸弹 | 挡不住写、吃内存 |
| `--memory` | OOM | 挡不住写（无 size 时）、fork |

**四项合起来才叫"有界"。** 任何一项单独拿出来都像纸糊的——"我们用了 `--read-only`"这种说法几乎等于没说。

三个常见误解：

- **"只读容器里完全没有可写目录"**：错，Docker 仍给 `/dev/shm`（默认 64 MiB tmpfs）；
- **"`size=64m` 是保证 64 MiB 可用"**：错，是上限不是预留；
- **"tmpfs 不占磁盘所以不花钱"**：不占磁盘但占内存，而内存在云上更贵。

## 12.7 "共享内核"共享了什么

### 12.7.1 内核是什么

**唯一以最高权限运行的、负责仲裁一切硬件与资源访问的那部分代码。** 用户态程序不能直接碰硬件，只能通过 syscall 请求内核代劳。

```text
┌────────── 用户态（ring 3）──────────┐
│ python pytest bash gcc ...          │
│ AgentLoop / 工具 / pytest runner    │
└──────────┬──────────────────────────┘
           │ syscall: open/read/write/fork/mmap/connect/...
┌──────────▼──────────────────────────┐
│         内核（ring 0）              │
│ 调度器 · 内存管理 · VFS · 网络栈 ·   │
│ 驱动 · namespace · cgroup · LSM ·   │
│ seccomp · 文件系统                   │
└──────────┬──────────────────────────┘
           │
        硬件（CPU/内存/磁盘/网卡）
```

**内核与用户态的边界就是 syscall 表**（x86-64 Linux 约 400 个）。所有隔离手段，本质都在限制"这张表里哪些调用能成功、对哪些对象能成功"。

### 12.7.2 共享与不共享

容器启动时，内核只做一件事：**给新进程一套不同的"视角"和"额度"**。代码还是同一份。

| 项 | 共享吗 | 说明 |
|---|---|---|
| 内核代码与版本 | ✅ 完全共享 | 容器里 `uname -r` 显示**宿主**内核 |
| syscall 表 | ✅ | 同一 ABI；能调哪些由 seccomp 决定 |
| 调度器 | ✅ | 容器和宿主其他进程抢同一批 CPU 核 |
| 内存管理 / page cache | ✅ | 镜像层文件、tmpfs 页在同一份 page cache（记账按 cgroup 分） |
| OOM killer | ✅ | 同一机制，按 cgroup 记账 |
| 网络栈 | 代码共享，实例隔离 | 同一份 TCP/IP 实现，net namespace 给独立接口表/路由表 |
| 设备驱动 | ✅ | 容器没有自己的驱动 |
| LSM / seccomp | ✅ | 同一套钩子，按进程挂不同策略 |
| 内核配置（`CONFIG_*`） | ✅ | 编译时定死，容器改不了 |
| 内核模块 | ✅ | 宿主加载的模块对所有容器可见 |

**不共享的都是"视角"**：

| 项 | 机制 | 表现 |
|---|---|---|
| 进程树 | pid namespace | 容器里 `ps` 只看到自己，`/proc/1` 是容器 init |
| 挂载表 | mount namespace | 自己的 `/`、自己的 `/workspace` |
| 网络接口/路由/端口 | net namespace | 自己的 `eth0`、自己的 `localhost` |
| 主机名 | uts namespace | 可自定义 hostname |
| IPC 对象 | ipc namespace | 独立共享内存/信号量 |
| uid 映射 | user namespace | 容器内 uid 1000 可映射到宿主别的 uid |
| cgroup 视图 | cgroup namespace | `/sys/fs/cgroup` 只显示自己的子树 |

一句话：**共享"引擎"，不共享"仪表盘和油箱刻度"。**

### 12.7.3 五个真实后果

**① 内核版本是宿主的，你换不掉。** 容器里 `uname -r` 显示宿主内核。镜像装什么用户态都行，**内核特性由宿主决定**。依赖新 syscall（`io_uring`、`clone3`、某档 Landlock ABI）的测试在旧宿主上会失败——这就是"本地能过、服务器不过"的经典原因。

**② 内核漏洞 = 跨容器逃逸。** 所有容器跑同一份内核代码，一个内核提权漏洞可以让容器里的进程拿到宿主权限。这就是 L3（gVisor / microVM）存在的理由：换个内核，或每个容器一份内核。

**③ page cache 共享但记账分开。** 多容器读同一镜像层只占一份物理页（性能好）；但全局内存压力下回收是全局行为。

**④ 驱动是宿主的，设备节点很敏感。** 容器里的 `/dev` 是 runtime 造出来的一组节点。一旦放了 `--device /dev/sda` 或 `--privileged`，就是直接给硬件访问。本项目没有 `--device`、没有 `--privileged`。

**⑤ 内核加固是宿主的事。** `CONFIG_*` 编译时定死。宿主开了 `CONFIG_USER_NS` 才能用 bwrap；AppArmor 限制非特权 user namespace 时 bwrap 起不来。**容器安全上限有一部分由宿主决定**，自建评测经常忽略这点。

### 12.7.4 容器 vs VM vs gVisor

```text
容器（L2）：一份内核，多个视角
┌────────────────────────────────────┐
│ 宿主内核（唯一）                    │
│  ┌──────┐ ┌──────┐ ┌──────┐        │
│  │容器 A │ │容器 B │ │容器 C │ ← 视角不同 │
│  └──────┘ └──────┘ └──────┘        │
└────────────────────────────────────┘

VM（L3）：每份 guest 一个内核
宿主内核 + hypervisor
  ├── guest 内核 + 容器/进程
  └── guest 内核 + 容器/进程

gVisor：用户态假装成内核
容器进程 → syscall → Sentry（Go 实现 Linux ABI）→ 少量受限宿主 syscall → 宿主内核
```

## 12.8 在本项目容器里能直接观测到什么

| 现象 | 说明什么 |
|---|---|
| `uname -r` 是宿主版本 | 共享内核 |
| `ps aux` 看不到宿主进程 | pid namespace |
| `ip addr` 只有 `lo` | net namespace + `--network none` |
| `/proc/self/status` 里 `CapEff: 0000000000000000` | `--cap-drop ALL` 生效 |
| 同上 `Seccomp: 2` | Docker 默认 seccomp 生效 |
| 同上 `NoNewPrivs: 1` | `no-new-privileges` 生效 |
| `/sys/fs/cgroup/memory.max` = 536870912 | cgroup 限额 512 MiB |
| `findmnt -t tmpfs` 能看到 `/workspace`、`/tmp`、`/dev/shm` | 三个 tmpfs，都算内存 |

验证命令：

```bash
uname -a
cat /proc/self/status | grep -E 'Cap|Seccomp|NoNewPrivs'
ls -l /proc/1/ns/                 # namespace 的 inode 号
findmnt -t tmpfs -o TARGET,SIZE,OPTIONS
cat /sys/fs/cgroup/memory.max
cat /sys/fs/cgroup/memory.current
cat /sys/fs/cgroup/pids.max
touch /hack                       # 期望 Read-only file system
touch /workspace/hack             # 期望成功
dd if=/dev/zero of=/workspace/big bs=1M count=50
cat /sys/fs/cgroup/memory.current  # 期望涨约 50 MiB
```

最后那条最能说明"tmpfs 算内存"。

三个误解：

- **"容器有自己的操作系统"**：错，有自己的**用户态**（rootfs、库、二进制），没有自己的内核。"容器里是 Ubuntu 22.04"只描述用户态；
- **"`--memory` 限制的是堆内存"**：错，限制 cgroup 的**全部**内存：堆、栈、mmap、page cache、tmpfs、socket buffer、内核记账；
- **"容器里的 `/proc` 就是内核"**：错，是内核输出的**过滤视图**，不能用它推断宿主状态。

## 12.9 自查：三个能自证的问题

1. **为什么 `chroot` 不够、要用 `pivot_root`？** —— `chroot` 只改根目录指针，已打开 fd 仍可逃出；`pivot_root` 换整个挂载树。
2. **`--read-only` 之后为什么还能写文件？** —— 根挂载是 ro，但 `--tmpfs` 是另一个可写挂载；写它消耗内存，计入 `--memory`。
3. **为什么 seccomp 挡不住读 `~/.ssh`？** —— 它只看 syscall 号和参数，`open` 是同一个 syscall；要按对象拦，得用 LSM（Landlock/AppArmor）或 namespace（让路径不存在）。

---

# 13. 来源与版本边界

## 13.1 官方来源

- OpenAI：Codex [Agent approvals & security](https://developers.openai.com/codex/agent-approvals-security)（sandbox 模式、审批、网络代理、受保护路径、OS 实现、云两阶段）
- Anthropic：Claude Code [Configure the sandboxed Bash tool](https://docs.anthropic.com/en/docs/claude-code/sandboxing)（默认读写、受保护路径、网络代理、限制）、[Security](https://docs.anthropic.com/en/docs/claude-code/security)（权限模式、云会话隔离、GitHub 代理）
- Anthropic API：[Code execution tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool)（服务端容器、无网络、90s 单元、`$OUTPUT_DIR`、C2PA）
- Google：[Gemini CLI sandboxing](https://google-gemini.github.io/gemini-cli/docs/cli/sandbox.html)（Seatbelt profile、容器、SANDBOX_FLAGS）、[Gemini API code execution](https://ai.google.dev/gemini-api/docs/code-execution)（30s、5 次重试、inline 输出）
- 机制层（第 12 章）：[bubblewrap](https://github.com/containers/bubblewrap)、[Landlock 内核文档](https://docs.kernel.org/userspace-api/landlock.html)、[seccomp](https://docs.kernel.org/userspace-api/seccomp_filter.html)、[Docker 默认 seccomp profile](https://docs.docker.com/engine/security/seccomp/)、[tmpfs](https://docs.kernel.org/filesystems/tmpfs.html)、[pivot_root(2)](https://man7.org/linux/man-pages/man2/pivot_root.2.html)
- 项目：`docs/upgrade/H3-IMPLEMENTATION.zh-CN.md`、`docs/CONTAMINATION-NOTES.zh-CN.md`、`src/execution/*`、`src/workspace/*`、`src/eval/image_grader.py`

## 13.2 二手来源（不作为可核对事实）

- "Codex 用 head+tail 缓冲处理大输出"、"Claude Code 把完整输出写文件并在结果里给路径"：来自第三方仓库分析，不是官方规范。本讲义只在 §9 作为"设计空间参考"提及，没有把它们当证据。
- Gemini CLI 的 `SANDBOX_FLAGS` 可注入任意 docker flag（官方文档示例是 `--security-opt label=disable`），这意味着**它可以把安全选项关掉**。这是官方文档写明的，但"关掉之后有多危险"是推断。

## 13.3 版本边界

1. **产品默认值会变**。Claude Code 的 `failIfUnavailable` 默认 false、沙箱默认关闭，都是 2026-11-24 的状态；这类"默认不安全"的默认值经常被改。
2. **参数名会变**。`clear_tool_uses_20250919`、`code_execution_20260521` 这类带日期的版本号，一年后可能消失。
3. **平台差异大**。Codex 的 Windows 支持（MXC / elevated / unelevated）和 WSL 版本限制（0.115 起 WSL1 不支持）都在快速变化。
4. **本项目代码**。行号基于 `9cba0b2`；`reap_on_timeout` 默认值、`bridge` 是否保留，都以改后的代码为准。

## 13.4 下一步

1. 先读台账 I-34（超时不 reap）、I-35（receipt 可伪造）、I-36（配置改动只标记）、I-37（bridge 无策略）、I-38（image_id 未与 pin 比对）、I-39（内核身份未记录）。
2. 如果只做一件事：把 `reap_on_timeout` 默认打开（或在 `tool_timeout` 时无条件 reap），因为它是"当前配置下就会发生"的问题，其余需要构造攻击才能触发。
3. 如果做两件事：再补 I-35 的 receipt 通道（先用"只读挂载目录"这种低成本方案，不要一上来做签名）。
4. 如果想提升可复现性：补 I-39（把容器内 `uname -r` 和 Docker daemon 版本写进 manifest），成本只有一次 `docker exec`。
5. 不要在没有网络需求的情况下加代理——那是用一个新攻击面换一个不存在的威胁。
