# DD监控室CE MCP 1.1 使用说明

让本机的 Agent 查看画面墙、排查卡顿，或在明确授权后操作窗口。支持 Windows 10 / 11 x64，免安装 Python。推荐搭配 DD监控室CE v1.1.7，以及能启动本地 stdio 服务的 Agent 客户端。

**第一次使用建议选诊断模式**。这样 Agent 能读取状态和采集性能，不能切换布局或移除画面。

## 第一步　解压并检查连接

1. 从 [MCP 1.1 发布页](https://github.com/Lanpropro/DD_Monitor_CE/releases/tag/mcp-v1.1) 下载 **DDMonitorCE-MCP-v1.1-win64.zip**。GitHub 自动生成的 Source code 是源码。
2. 把整个压缩包解压到自己可写、准备长期保留的文件夹。无需放进本体或插件目录。
3. 启动 DD监控室CE，双击解压目录里的 **检查连接.cmd**。看到「已连接」、进程号 PID、画面格数和播放路数，就表示本机连接正常。播放中为 0 也能配置。
4. 双击 **生成配置.cmd**。脚本会在当前文件夹的 `configs` 下生成三组配置示例，填好本机的实际路径。它不会修改任何客户端。移动目录后请重新生成并更新客户端中的路径。

## 第二步　选一种权限

| 目录 | 允许 Agent 做什么 | 适合场景 |
| --- | --- | --- |
| `read` | 只读状态和能力，8 个工具 | 了解当前布局、播放和浮窗。省略启动参数时使用此模式 |
| `diagnose` | 增加性能采集和脱敏日志摘要，10 个工具 | 排查卡顿、启动慢、全屏或通知问题 |
| `interactive` | 增加设置窗口、内置布局、画中画、浮窗和画面操作，默认 22 个工具 | 让受信任的 Agent 在测试画面中复现问题 |

**交互模式允许连续操作，工具不会逐次询问。** 移除会打断播放，部分操作会保存设置。客户端仍可能要求确认。正式版 v1.1.3 仅支持单格移除，需在「移除画面」菜单手动撤销。批量移除、自动撤销和弹幕网格调试需要本体支持对应扩展。工具数量不代表当前本体支持全部操作。

### 需要联网时单独授权

单格重连和 B 站关注预览默认都关闭。三个目录里的配置示例均不含下列授权。只有在信任客户端、确认操作范围后，才在 `interactive` 的启动参数中追加需要的开关。每行都是一组独立的参数示例。

| 允许的操作 | 参数数组 |
| --- | --- |
| 仅本地交互 | `["--mode", "interactive"]` |
| 额外允许单格重新取流 | `["--mode", "interactive", "--allow-reconnect"]` |
| 额外允许 B 站关注预览 | `["--mode", "interactive", "--allow-follow-preview"]` |

两个参数可分别撤销。保存配置后停止旧服务并重新连接，调用 `capabilities` 核对 `allow_reconnect` 与 `allow_follow_preview`。授权在本次服务运行期间持续有效，适用于客户端可访问的本机实例。不要把参数写进聊天消息来授权。

- `reconnect_wall_slot` 让本体对指定的主墙格重新取流，可能中断播放。录制中、已下播等情况会被拒绝。返回 accepted 后用 `get_wall_playback_status` 确认是否恢复，勿循环请求。
- `open_bili_follow_import` 使用本体已有登录状态联网打开只读预览。`get_bili_follow_import_state` 只返回进度与汇总。冷却期间等待，遇到验证交给用户。仅在读取失败且确认重试后调用 `retry_bili_follow_import`。`cancel_bili_follow_import` 只关闭 MCP 预览。工具不能登录、提交验证或导入关注。

## 第三步　接入你的客户端

以下以 `configs\diagnose` 为例。先备份客户端配置。每个客户端只选一组权限，保留原有服务器和其他设置。如果已经配置过 `dd-monitor-ce`，更新原条目，避免重复添加。

### Codex

1. 打开 `configs\diagnose\codex.toml`，复制完整内容。
2. 合并到用户配置 `%USERPROFILE%\.codex\config.toml`。如果自定义了 `CODEX_HOME`，使用该目录里的 `config.toml`。
3. 重启客户端并新建会话。确认 MCP 列表中出现 `dd-monitor-ce`。命令行用户也可以运行 `codex mcp list` 检查。

### Claude Desktop

在「设置 → 开发者 → 编辑配置」打开 `%APPDATA%\Claude\claude_desktop_config.json`。使用 `configs\diagnose\claude.json`。完全退出 Claude Desktop 后重新打开。

### Cursor

使用 `configs\diagnose\cursor.json`。所有项目共用时放入用户配置 `%USERPROFILE%\.cursor\mcp.json`，只给当前项目使用时放入项目根目录的 `.cursor\mcp.json`。重载窗口，检查 MCP 列表并启用服务。不要把带本机绝对路径的示例提交到共享仓库。

**合并 JSON 的方法**　新建空配置时可以复制整个示例。已有 `mcpServers` 时，只把示例中 `"dd-monitor-ce"` 这一项放入原有 `mcpServers` 对象，与其他服务用英文逗号分隔。不要在文件末尾拼接第二份完整 JSON。

### 其他支持本地 stdio 的客户端

选择 stdio 类型，名称填 `dd-monitor-ce`。命令填解压后 `DDMonitorMCP.exe` 的完整路径，参数分成 `--mode` 和 `diagnose` 两项。建议启动超时设为 30 秒，工具调用超时设为 100 秒。无需填写网址、端口或密钥。仅支持远程 URL 的客户端无法直接连接。

## 第四步　复制给 Agent 做首次检查

```text
请使用 dd-monitor-ce 的 list_instances 查找本机 DD监控室CE。如果有多个实例，先让我选择 PID。如果只有一个，调用 capabilities 和 get_state，告诉我当前权限、画面格数、正在播放的路数、能否批量移除和自动撤销。请区分探测结果和推断，不要改变任何窗口或画面。
```

核对 PID 和播放路数与「检查连接.cmd」的结果是否一致。看到 `mode` 为 `diagnose` 后，可以继续排查问题。

## 常用调试指令

**播放卡顿**

```text
请使用 dd-monitor-ce 采集 15 秒 playback，检查缓冲时长、掉帧和停顿。指出哪些画面有异常，哪些数据缺失，不要切换直播间。
```

**全屏切换卡顿**

```text
请用 fullscreen 采集 20 秒。开始前提醒我，我会手动进入全屏再退出。结束后分别列出进入、退出和各阶段的耗时。如果没捕获切换，请明确说明。
```

**启动慢或软件异常**

```text
请调用 recent_diagnostics，列出本次启动各阶段耗时、最近错误类型和界面卡死记录。只根据现有数据给出排查建议，不需要读取原始日志。
```

**交互复现，仅限测试画面**

```text
请先确认当前为 interactive 模式，并核实目标实例支持批量移除和自动撤销。如果任一项不支持或测试格 1、2 为空，就停止。否则一次移除测试格 1、2，立即撤销，再回读两格是否恢复。不要改动其他画面。
```

## 1.1 新增排查方法

下面的指令可以直接发给本机 Agent。先选定 PID，再把格号改成要排查的画面。

**画面卡住或一直加载**

```text
读取第 2 格的 get_wall_playback_status，再用 playback 从 first_slot=2 采集 15 秒。区分取流、缓冲、解码错误和等待重试。报告缓存字节数和中转耗时，缺失的指标请标为未知。不要重连。
```

**跨屏拖动不流畅**

```text
使用 capture_diagnostics 的 main-window-observe 模式采集 15 秒。我会手动将主窗口拖到另一块屏幕。请对照跨屏次数、心跳间隔和播放器进度。不要自动移动窗口。
```

- `get_state` 增加开播轮询的请求与返回数量、错误和耗时，以及背景渲染方式、回退状态。没有相应数据时省略字段。单格查询仅读取已有状态，格号从 1 开始。旧版不支持时返回 `supported=false`。
- `get_setting_switches` 可按 `keys` 查询布尔项。交互模式下，`settings_window` 可用 `entry="monitor", page="streamer_defaults"` 从监控入口打开设置。
- `drag_main_window` 仅限交互模式。需要双屏及空闲可见窗口，往返 1–5 次，每次约 4 秒。最大化时显式传 `from_maximized=true`。结束后核对 `restored`，未还原时请手动恢复。自动移动无法代替手动拖动实测。

## 采集范围与隐私

**切换布局时请留意**　v1.1.7 在离屏测试中退出全屏后切换到自定义十六格，关闭窗口时可触发访问冲突。不启动 MCP 也能复现。实际桌面环境尚未确认。建议在单独的测试实例中调试自定义网格，避免与全屏测试连用。

**v1.1.7 兼容提示**　该版本缺少拖放观察器依赖的字段，`drag` 无法启动时会返回 `supported=false` 和 `drag-observer-unavailable`，请勿重复尝试。主窗口跨屏观察、侧栏性能和弹幕浮窗采集各自独立。跨屏观察不能用来判断画面格拖放是否流畅。

- `capabilities` 的 `probed` 来自只读探测，`inferred` 根据已知接口组合推断，不会试做移除。多个实例时请始终使用同一 PID。
- `capture_diagnostics` 一次采集一项。播放 `playback`、侧栏 `sidebar`、弹幕浮窗 `danmaku-float`、叠层动效 `overlay-motion`、全屏 `fullscreen` 和通知 `notices` 默认采集 10 秒，可选 1–60 秒。主窗口观察也使用相同时长范围。播放采集默认最多四路。
- `folders` 立即检查关注栏布局，`drag` 等待一次拖放，`dock-hover` 等待功能栏悬停异常，后两项最多等待 60 秒。这三项不传 `seconds`。请在采集期间复现问题。
- `recent_diagnostics` 会请求一次侧栏快照定位本机日志，最多返回最近 20 条错误和 10 条卡死记录。窗口显示是本体内部累计耗时，不能与前面阶段相加。日志轮转、同目录多开、网络目录或程序未完成启动都可能导致数据缺失。
- 本体采集时会写入本地诊断日志。工具返回筛选后的状态和统计，省略个人预设名、直播地址、弹幕正文、登录凭证和原始日志。客户端可能将工具结果发送给其模型服务。不要把完整日志或账号资料粘贴给 Agent。
- 本工具不监听网络端口，不提供发送弹幕、登录、任意命令或文件读写接口。权限仅约束此服务。切换模式请更新客户端配置，停止旧服务后重连。撤销只针对最近一次移除，请勿同时手动操作。

## 常见问题

| 现象 | 处理办法 |
| --- | --- |
| 双击 EXE 后只剩空白窗口 | 它在等客户端发送请求。关闭窗口，改用「检查连接.cmd」或让客户端启动 |
| 找不到实例或拒绝访问 | 先打开本体。确认两个程序在同一台 Windows 电脑上，使用相同用户和权限级别。建议都按普通用户运行 |
| Agent 找不到工具 | 检查解压目录是否移动、配置是否重复、JSON 是否有效。重启客户端并新建会话 |
| 只有查看工具 | 确认客户端加载的参数。排查性能用 diagnose，需要改变界面才用 interactive |
| 采集超时或没有事件 | 等待前一次采集结束，检查客户端超时设置，并在采集期间复现动作。隐藏后暂停播放时没有正常播放样本 |
| 操作超时 | 先回读 get_state 核对是否已经执行，避免重复移除 |
| 不再使用 | 在客户端禁用或删除 dd-monitor-ce 条目，重启客户端，然后删除解压目录。无需卸载本体 |

客户端配置参考 [Codex](https://developers.openai.com/codex/config-basic/)、[Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) 和 [Cursor](https://cursor.com/docs/context/mcp)。
