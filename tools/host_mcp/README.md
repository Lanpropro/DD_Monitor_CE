# 软件本体 MCP

Windows 本体通过当前用户的本地诊断管道处理请求。MCP 客户端通过标准输入输出启动本目录的 `server.py`，Python 3.11+ 环境按 `requirements.txt` 安装 MCP SDK。本体继续从根目录 `run.cmd` 启动。更新前已打开的本体需正常退出再启动才能加载新协议。

在仓库根目录用 PowerShell 注册本机服务，`$python` 指向安装了 SDK 的解释器。

```powershell
codex mcp add dd-monitor-host -- $python (Resolve-Path tools/host_mcp/server.py).Path
```

先调用 `list_instances` 取得 PID，后续每次调用都显式指定同一个 PID。旧实例也可能出现在管道列表中，用 `get_state` 核对是否支持本体协议。

| 工具 | 用途 |
| --- | --- |
| `open_bili_follow_import` | 使用宿主已有登录状态打开 B 站关注只读预览。未登录返回 `bili-login-required`，不会弹出登录窗口。 |
| `probe_follow_import_switch` | 打开或复用 MCP 专用切换预览，按真实平台按钮或折叠菜单切页，返回选中的平台和 B 站读取进度。 |
| `get_bili_follow_import_state` | 查询 MCP 发起的预览状态和数量，不返回账号、主播、房间明细或验证信息。 |
| `retry_bili_follow_import` | 在预览允许重试时，从上次保留的进度继续读取。 |
| `cancel_bili_follow_import` | 取消读取并关闭 MCP 发起的预览，保留用户自行打开的窗口。 |
| `get_setting_switches` | 返回本体已生效的布尔开关。可传 `keys` 名称列表，省略时读取所有已声明的布尔项，不读取账号或未保存的设置页草稿。 |
| `get_wall_chat_state` | 查看格位、行列、弹幕栏绑定格、实际来源格和连接标识。来源在本进程内匿名化。所有编号从 1 开始。 |
| `save_wall_chat_state`、`restore_wall_chat_state` | 在当前自定义网格保存一次内存快照，结束时用返回的 `token` 恢复格位、弹幕关联和跟随开关。恢复前需回到原布局且房间集合不变，成功后令牌失效。 |
| `set_wall_chat_follow` | 在自定义网格用 `enabled` 设置独立弹幕栏跟随主播。关闭设置窗口后操作。 |
| `bind_wall_chat` | 将自定义网格中空白格或已有弹幕格 `cell` 关联到画面 `slot`。 |
| `drag_wall_video` | 将自定义网格中的画面 `slot` 拖到第 `row` 行、第 `column` 列中央，返回操作前后状态及同步耗时。 |
| `get_wall_playback_status` | 按主墙画面格 `slot`（从 1 开始）读取本机已有的取流、播放器和失败分类。无网络请求。 |
| `reconnect_wall_slot` | 对单个主墙画面格 `slot` 请求重新取流和重连。沿用该格的刷新操作，不激活窗口，不接受房间号或外部地址。 |
| `list_settings_pages` | 返回当前本体的设置分类 ID 和名称。 |
| `get_settings_state` | 返回设置窗口类型（local、worker 或 closed）、可见性和实际选中的分类。独立设置窗口有计时数据时额外返回 `opening`。 |
| `open_settings_page` | 默认按分类 ID 打开或切页。`entry="gear"` 仅接受 `page="general"`，触发侧栏齿轮信号，不指定落地页。`entry="monitor", page="streamer_defaults"` 走主播监控面板的设置请求。 |
| 插件分类测量 | `open_settings_page(page="plugins", entry="category")` 模拟点击设置中的插件分类，首次显示已安装，重入保留标签。默认侧栏入口仍直达商店。`get_settings_state` 可读取 `plugin_tab` 和 `installed_visible`，后者表示列表控件可见，不代表已完成绘制。 |
| `close_settings` | 通过设置窗口原有的关闭流程收起窗口。 |
| `get_state` | 读取背景档位、实际渲染方式、播放及回退状态，以及布局、横竖屏、画中画和从 1 开始的墙内格位。playing 统计墙内播放器状态为 playing 且未暂停的路数。 |
| `capture_diagnostics` | 在指定 PID 的运行中本体采集斗鱼取流、全屏、通知关闭、SC 拖动与开播提醒动效、播放、文件夹、拖放或功能栏高亮。 |
| `capture_wall_buffers` | 从指定格号（1 起算）起，异步观察最多 4 格。播放样本的 slot 为 0 起算，properties 中的 cache-forward-bytes、cache-total-bytes 分别为 libmpv 的前向及总封包缓存字节数。属性缺失表示未取得数据。 |
| `remove_wall_slots`、`undo_wall_removal` | 将所选格位作为一次操作移除，画面墙仍匹配时可撤回至原位。目标中包含录制格或空格时整批拒绝。 |
| `list_startup_diagnostics` | 列出当前源码目录可用的启动专项。 |
| `prepare_startup_diagnostics` | 为当前源码目录登记一次启动采集。 |
| `measure_release_startup` | 按 `build` 选择主工作区 `work/release-builds/<build>/DD监控室CE` 下的 Windows 发布版，启动一次并关闭本次实例。 |
| `measure_sidebar_interactions` | 指定 PID，在 1–60 秒内观察关注栏卡片拖动、放下或取消，以及横向或纵向滚动。默认采集 30 秒。 |
| `list_danmaku_floats` | 查询每个弹幕浮窗的标签、当前格位、位置、大小、可见性和置顶状态。 |
| `open_danmaku_float` | 按视频格位 `slot` 打开弹幕浮窗。已有对应标签时保留当前选择。 |
| `move_danmaku_float` | 按 `slot` 将所在浮窗的左上角移动到全局坐标 `x, y`。整个窗口须在一块屏幕的可用区域内。 |
| `resize_danmaku_float` | 按 `slot` 调整所在浮窗的 `width, height`，遵守窗口最小尺寸和屏幕可用大小。 |
| `return_danmaku_float` | 只收回 `slot` 对应的标签，保留同窗其他标签。 |
| `measure_danmaku_float_interactions` | 在 1–60 秒内观察弹幕浮窗移动、缩放和绘制，默认 30 秒。 |
| `measure_gift_panel_interactions` | 在 1–60 秒内只读观察礼物面板打开、切页、建卡和首张卡片绘制，默认 30 秒。不会主动打开面板、读取账号或赠送礼物。 |
| `measure_main_window_drag` | 只观察主窗口手动拖动，`seconds` 为 1–60 秒，默认 15 秒。手动停顿也计入移动间隔。`move_gap_ms` 是 Qt 移动事件间隔，`heartbeat_ms` 是 16 毫秒定时器实际间隔，两者均非桌面呈现帧率。`visible_comment_samples` 只统计有内容且可见的 Quick 弹幕层采样。`surface_reset_samples` 统计有内容但不可见且等待重建的采样。`geometry` 最多记录 64 次尺寸状态，含客户区逻辑尺寸、Windows 外框像素尺寸、缩放和弹幕可见性，不含屏幕坐标。Windows 按窗口所在物理显示器统计过界，`native_dpi` 是系统 DPI，`scale` 是 Qt 渲染比例。`dpi-held` 表示暂缓缩放，`dpi-release` 表示结束暂缓，回到原屏时可跳过缩放。`dpi-children` 记录本次暂缓的子窗口数量 `windows` 及省去的重复缩放通知次数 `merged`。`crossing_heartbeat_ms` 汇总检测到换屏时的心跳间隔。`phases` 最多 160 条，按 `at_ms` 和主线程累计 `cpu_ms` 对照移动、DPI 协商、原生位置与尺寸、Qt 排版、松手和延迟心跳。仅真实 WM_MOVING 提供 `step_px`，表示系统建议位置与现有外框的最大轴向距离，不是鼠标轨迹。相邻时间差含系统调度，不表示单个函数耗时。 |
| `drag_main_window` | 显式移动指定 PID 的普通主窗口，往返最近的另一块屏幕。每趟往返 4 秒，`round_trips` 为 1–5，默认 2。默认要求普通窗口。指定 `from_maximized=true` 要求最大化窗口，先还原后移动。仅在允许移动窗口时使用。不会操作鼠标或模拟标题栏手势。完成或断开时尝试恢复原位置、尺寸和最大化状态，请检查 `restored` 与 `crossings`。`prepare_ms` 和 `restore_ms` 为同步调用耗时。 |
| `set_pip_picker_visible` | 通过侧栏按钮打开组合画中画面板，或收起面板。返回实际可见状态和同步处理耗时。 |
| `list_layouts` | 列出内置和已保存的布局 ID。 |
| `set_layout` | 使用布局菜单的处理函数应用指定 ID。选择另一方向的布局会切换横竖屏。 |
| `open_picture_in_picture` | 将指定格位列表的已有画面放入浮窗。 |
| `close_picture_in_picture` | 关闭当前画中画。 |
| `remove_wall_slot` | 通过移除面板移除单个格位，可在面板撤回。录制中、待录制和画中画活动时会拒绝移除。 |

测量齿轮打开耗时时，先确认设置窗口已关闭，用 `entry="gear", page="general"` 打开，再轮询 `get_settings_state`。独立窗口的 `opening` 以本体开始处理打开请求为零点，排除 MCP 通信。`prepared` 为 `reused` 表示直接复用，`refreshed-rooms` 表示更新主播名单后复用，其余值表示未预热或重建原因。

`paint_ms` 是首次绘制，可能发生在透明窗口截图时。`motion_ms` 是开启动画开始的时刻，`duration_ms` 单独表示计划动画时长。`ready_ms` 表示首屏窗口已恢复绘制和输入，未播放动画时在首次绘制后的事件循环上报。它不包含首次进入其他分类时的构建时间。

设置打开和关闭返回 `accepted` 后，轮询 `get_settings_state` 可确认完成。分类回读反映导航选中状态，首帧耗时需结合绘制采样。画面墙修改工具返回操作后的状态和同步处理毫秒数。手动选择布局后也可以从 `get_state.last_layout_change` 读取最近一次布局回调的起止布局、完成时间和耗时。画面呈现、异步播放恢复仍需对照实机。请求超时后先重新读取本体状态。

B 站关注预览的打开、查询、重试和取消只使用整数 `pid`，不会向宿主转发额外参数。工具不能添加关注、提交验证或操作用户自行打开的导入窗口。打开、重试和取消返回 `accepted`，随后用 `get_bili_follow_import_state(pid)` 确认结果。状态 `status` 可为 `closed`、`loading`、`cooldown`、`verification`、`failed`、`login_required` 或 `ready`。遇到冷却时等待倒计时，遇到验证时由用户手动完成。进度字段 `pages`、`total`、`follows`、`queried`、`rooms`、`percent` 和 `retry_seconds` 返回整数或 `null`。

检查读取期间能否切页时，直接调用 `probe_follow_import_switch(pid, platform="youtube")`。首次调用用现有 B 站登录启动读取并立即尝试切换。已打开普通预览或其他模态窗口时返回 `host-busy`。未注册 YouTube 关注插件时返回 `youtube-unavailable`，也可用 `legacy_config` 检查旧版入口。切换预览的 YouTube 页仅显示说明，旧版页禁用文件选择，不触发第三方登录或读取订阅。

返回的 `enabled` 表示切换前平台栏是否可用，`selected` 是操作后选中的平台，`switched` 表示本次是否改变选择，`sync_ms` 只计算控件同步处理耗时。`bili` 与进度查询格式一致。切走后 B 站返回 `ready` 表示结果已可用，切回 `bilibili` 才显示列表。仅在 B 站页可重试。结束时调用 `cancel_bili_follow_import(pid)` 关闭预览。

调用 `measure_gift_panel_interactions(pid, seconds=30)` 后，在采集期间打开礼物面板、切换分类、滚动并关闭再打开。`phases_ms` 按方法汇总耗时，嵌套耗时不能相加。`selections` 最多记录 64 次非空分类选择或续建，超出次数见 `skipped`。`select_ms` 是切页同步耗时，续建时为空。`first_paint_ms` 从开始选择到首张新卡收到 Qt 绘制事件，`complete_ms` 到全部卡片建完，两者都不要求图片已下载。隐藏、切页或进入 SC 可中断建卡，结合 `outcome`、`start_cards`、`built` 和 `expected` 查看。16 毫秒定时器的 `heartbeat_ms` 反映事件循环调度间隔。采集不记录礼物名称、网址、房间、余额或账号。

弹幕浮窗使用从 1 开始的画面格号和 Qt 逻辑像素。先用 `list_danmaku_floats(pid)` 查看 `floats`。每个窗口的 `slots` 按标签顺序列出主来源格号，未绑定时记为 `null`，`active_slot` 表示当前标签。多个标签指向同一格时，操作会返回 `ambiguous-float`。操作结果中的 `sync_ms` 只计同步处理耗时。

排查拖动卡顿时，调用 `measure_danmaku_float_interactions(pid, seconds=30)`，在采集期间分别移动浮窗、拖右边、拖下边和斜拉右下角。采集覆盖已打开和中途打开的浮窗，不记录弹幕内容。返回的 `motion` 按 `move`、`horizontal`、`vertical`、`both` 分类。每个窗口连续同类几何变化的间隔以毫秒计，达到 100 毫秒的间隔单列为 `idle_breaks`。这些间隔反映 Qt 处理几何变化的节奏，不能据此推算屏幕帧率。`phases` 记录浮窗、正文视口、标题布局和毛玻璃等阶段耗时，嵌套调用的耗时不能相加。

`heartbeat_ms` 记录主线程 16 毫秒定时器的实际间隔，`over_50_ms` 统计达到 50 毫秒的次数。`phases.resize-commit` 只计 Windows 鼠标缩放手势提交几何的同步耗时。用 MCP 直接设置一次窗口大小可以验证尺寸，不会经过鼠标手势的合并逻辑。

使用 `capture_diagnostics(pid, mode, seconds)` 时，在调用等待期间按平时的方式操作软件。每个进程同一时间接受一次采集，超时或客户端断开后停止采集。

| 模式 | 现场操作与记录 |
| --- | --- |
| `douyu` | 播放或重载出问题的斗鱼房间。在原有连接上记录播放、取流与恢复事件，以及定时播放器状态。详情在 `logs/douyu-on-demand.jsonl`，另有同名的 `-responsiveness.jsonl` 心跳日志。 |
| `fullscreen` | 对目标直播格进入或退出全屏。记录过渡阶段、键盘消息延迟、布局、控制栏与播放器观察值。详情在 `logs/fullscreen-on-demand.jsonl`。 |
| `notices` | 点击当前通知的关闭按钮或通知列表的删除按钮。记录按钮、动画、定时器、窗口可见状态等。详情在 `logs/on-demand.jsonl`。 |
| `overlay-motion` | 拖动画面上的 SC，或观察开播提醒弹出、补位和收起。默认 30 秒，可选 1–60 秒。结束时在返回结果与 `logs/on-demand.jsonl` 各提供一次数值汇总，不记录文字、图像、账号或指针位置。 |
| `folders` | 立即读取当前文件夹和卡片几何。 |
| `drag` | 尝试拖放一张卡片。完成一次操作或等待最多 60 秒。 |
| `playback` | 观察最多四路播放器及缓存、进度等数据，默认 60 秒。 |
| `dock-hover` | 将鼠标划过功能栏，在最长 60 秒内记录指针和高亮状态。 |

斗鱼、全屏和通知默认 30 秒，与播放模式都支持 1–60 秒。在结果的 `specialty-start` 中可以找到日志名和会话标识；通用播放的记录在结果里，也可按会话查 `logs/on-demand.jsonl`。

`overlay-motion` 记录中的 `timings_ms` 按类别给出总次数与最近 4096 次的中位数、P95 和最大值（毫秒）。`heartbeat` 是 GUI 线程 16 毫秒定时器的实际间隔，`sc.drag`、`sc.sync`、`sc.paint` 与 `quick.occlusion` 是各方法耗时。`notice.first_paint` 从开始显示到首次绘制完成，`notice.entry`、`notice.exit` 和 `notice.reflow` 分别跟踪入场、退场与补位，`.gap` 是同一对象连续回调的间隔。没有观测到的类别不返回。这些数据不能代替屏幕实际呈现帧率，也不能证明 GPU 负载水平。

## 单格取流与播放诊断

先从 `get_state.slots` 确认目标格，再调用 `get_wall_playback_status(pid, slot)`。读取结果不含房间标识、地址、账号资料、凭据或原始错误。格子为空时返回 `slot-unavailable`。

- `resolving` 表示该格正在取流，`has_stream` 表示持有播放地址。结合 `state`、`paused` 和 `mpv.active` 判断是否已经交给播放器。间隔几秒比对 `mpv.position_seconds` 的变化。该值来自播放器现有采样，尚无有效样本时为 `null`。
- `mpv.route` 区分插件媒体源（`media-source`）、本地转发（`relay`）、直连（`direct`）和无来源（`none`）。`failure` 仅返回固定错误类别或 HTTP 错误码，`retry_pending` 表示已有重试计时器。需要连续观察缓存和帧进度时可用 `capture_wall_buffers`。
- 仅 YouTube 格子返回插件最近一次取流的 `youtube.mode`（`account`、`anonymous`）和 `youtube.stage`（`resolving`、`ready`、`failed`、`verification_required`）。插件未提供或返回值无法识别时对应项为 `unknown`。取流就绪后仍需核对播放器进度。

需要重新取流时调用 `reconnect_wall_slot(pid, slot)`。主窗口可保持最小化。操作沿用格子的刷新行为，可能恢复暂停的播放。支持该能力的 YouTube 插件会先清除该频道的取流缓存。返回 `accepted=true` 仅代表已启动新解析，随后查询同一格确认播放状态。超时后先查询再决定是否重试。

录制或待录制、同一房间占多格、隐藏或不在当前布局、已知未开播、B 站状态未明、画中画或全屏等情形下拒绝重连。命令不会打开菜单或批量刷新房间。

## 发布版主窗口启动时间

工具支持 0.6 起的发布版。更早的便携 EXE 直接从程序目录读取用户配置，因此工具会在启动进程之前拒绝采样。

调用 `measure_release_startup(build="v1.1.1-hotfix.1")`。工具直接启动包内 EXE，每次使用新的测试数据目录，其中已确认用户须知，房间和用户插件为空。`launch_to_window_ms` 从请求创建进程计至首次观察到同一 PID 的可见主窗口，轮询间隔 20 毫秒。`log_phases` 来自本次应用日志，其中 `launch_to_main_estimate_ms` 按应用记录的累计时间倒推。主窗口出现后工具关闭本次实例。首次提示、进程提前退出和超时分别返回相应状态。比较两个构建时使用相同的重复启动次数，并单列首轮。

## 需要从启动开始的采集

先调用 `list_startup_diagnostics` 核对模式，再调用 `prepare_startup_diagnostics(mode)`。保存返回的 `request_id`，正常退出旧实例，用同一个源码目录的根 `run.cmd` 启动。在新 PID 的 `get_state.startup_diagnostics` 核对模式和编号，随后复现并正常退出。请求在十分钟内供下一次启动领取一次，新请求会替换此前未领取的请求。MCP 不自动关闭或启动软件。

| 模式 | 采集内容 |
| --- | --- |
| `window-resize` / `window-dpi-profile` | 跨屏、窗口缩放和布局阶段，后一项额外采集 DPI 消息的函数耗时。 |
| `settings-scroll` / `settings-performance` | 设置滚轮投递或页面创建和保存耗时，覆盖主进程和新启动的设置进程。 |
| `responsiveness` / `responsiveness-profile` / `folders` / `theme` | 启动和滚动、完整响应性、文件夹动画或主题切换。 |
| `fullscreen-input` / `control-swap` / `wall-replacement` / `tiles` | 全屏输入、控件交换、画面替换或启动布局与格子悬浮栏。 |
| `wall-repaint` | 多格播放时主线程读取视频参数、圆角样式查询与绘制。最多采集 10 分钟，按 Ctrl+Alt+F8 标记现场。 |
| `sc` / `danmaku` / `danmaku-motion` | SC 绘制与拖动，或弹幕运动。部分专项可用 Ctrl+Alt+F8 标记现场。 |
| `drag` / `notices` / `fullscreen` / `dock-hover` | 同类运行中采集之外，可保留从启动开始的专项记录。 |
| `douyu` / `douyu-deep` / `live-elapsed` | 取流与 mpv 生命周期、经本机转发器的逐包实验或直播时长状态。斗鱼深度实验会改变连接路径。 |
| `match-d3d11` / `match-d3d11-quick` / `development-hang` | 源码和本机依赖就绪时才列出，用于二路渲染对照或外部卡死采集。 |

使用 `wall-repaint` 时，先让四格或九格实播稳定并展开关注栏。分开做侧栏滑动、拖动卡片、切主题、换流，每项结束按一次 Ctrl+Alt+F8 并记下顺序。日志在 `logs/diagnostic-session.jsonl`，按 `run` 筛选。每秒、标记时和结束时写一条 `wall-repaint` 分段汇总。未额外读取播放器属性，不记录视频参数值、房间或控件文字。

- `reads` 按调用入口和属性统计主线程同步读取次数、空值、总耗时、最大耗时与对应起点。所有 `*_ms` 均为毫秒，`at_ms`、`max_at_ms` 从采集开始计时。
- `surfaces` 按控件类别统计主体绘制过滤耗时，包含 `values_ms` 样式查询。另记缓存命中、未命中和查询结果不含圆角属性的次数及查询耗时。这些时间有包含关系，不能相加。未命中圆角属性不代表可以永久跳过该控件。
- `heartbeat` 记录 16 毫秒主线程心跳间隔以及达到 50、250 毫秒的次数。`read_ms` 和 `surface_ms` 是最长间隔内的两类累计耗时。若标记或退出先于延迟的心跳送达，已等待至少 50 毫秒的部分也计入统计，最长间隔被截断时 `max_partial` 为真。`tiles`、`players`、`playing` 是分段结束时持有的格子、播放器和处于播放状态的播放器数量。心跳不代表屏幕帧率。

使用 `measure_sidebar_interactions` 采样开始后可按平时的速度滚动关注栏，再拖动一张卡片。按 Esc 可取消拖动。返回值包含卡片拖影生成、启动、落点更新、放下和清理的调用次数与最大耗时，以及滚动期间可见封面的刷新耗时。横纵轴分别记录滚动次数、首末位置变化之间的时长和最大变化间隔。滚动间隔受输入节奏影响。判断界面停顿可看 `heartbeat` 中 16 毫秒主线程定时器的实际间隔及达到 50、250 毫秒的次数。拖动、滚动（含末次输入后 250 毫秒）、两者同时发生与空闲分别计数。原始报告写入本机 `logs/on-demand.jsonl`，可按返回的 session 查找。

`slow_intervals` 按活动保存最慢的三个 ≥50 毫秒心跳。每段最多八次主线程 Python 调用位置采样，只代表采样瞬间。通过侧栏打开组合画中画时，`phases` 记录构造、候选卡、布局、显示等阶段（嵌套耗时不可相加），`picker_first_paint_ms` 从进入打开函数计至面板第一次 paintEvent 返回。

根目录 `run.cmd --check-host-mcp` 验证隔离窗口及本地管道。将环境变量 `DDM_MCP_PYTHON` 指向安装了本目录依赖的 Python 后执行同一命令，还会启动独立 stdio 服务和 SDK 客户端验证全部工具。

拖入后只显示房号时，先查 `get_state.room_status`。`polling` 和 `queued` 表示轮询线程尚未结束和已排队刷新。`current` 是本轮状态查询已完成、线程仍在补头像或收尾时的摘要，`last` 是上次完成的摘要。对比 `requested` 和 `returned` 可发现未返回的房间，`errors` 统计请求异常次数，`elapsed_ms` 不含补头像时间。

已占用的格子返回 `name_resolved`（名称是否已脱离房号占位）、`live_known` 和 `live`。状态未知时不能将 `live=false` 视为已下播。再看 `resolving`、`has_stream`、`has_player` 和 `state`，区分正在取流、持有播放地址和实际起播。以上字段不返回房号、昵称、播放地址或错误原文。

用 `get_state.background` 核对 `mode`（compat、eco、smooth）和 `renderer`（none、static、qt、starting、dcomp）。`fallback` 标记 GPU 初始化或运行失败后的回退。只返回状态和像素尺寸，不返回素材路径或错误原文。

`measure_sidebar_interactions` 记录采样首尾的背景状态、实际测量时长、16 毫秒心跳的总耗时和超过 33、50、250 毫秒的间隔数。即使不操作也可以测空闲响应。`paint` 内的 `window-update` 是主窗口处理 Qt 更新请求的耗时，可能包含 `background-paint`（Qt 背景绘制）。二者不能相加，也不代表 GPU 呈现时间。调用次数为零的项省略。

在 `measure_sidebar_interactions` 采样期间从画中画返回主墙，`pip-return` 记录整墙返回回调耗时，子项分别记录挂回主窗口布局、恢复格位布局、显示画面墙、同步浮层和激活主窗。并行播放的独立小墙使用另一条返回路径。
