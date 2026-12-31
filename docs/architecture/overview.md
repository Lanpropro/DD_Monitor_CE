# 架构总览

> 类型：架构 ｜ 状态：维护中 ｜ 适用版本：0.7.x ｜ 更新：2026-11-18 ｜ 读者：贡献者、维护者

本页说明软件本体如何组成：有哪些进程、代码分几层、状态由谁持有、一次播放或一次设置保存经过哪些模块。
文件级清单见[仓库文件分类清单](../repository-map.md)，单条功能的交互细节见对应设计文档。

指南首页由 `ddm/settings_guide.py` 按需创建。主窗口保存导览步骤和完成状态，独立设置进程接收进度摘要和已有更新的版本信息与说明，关闭后交回所选导览操作。`ddm/guide_content.py` 从 `ddm/assets/guide.md` 加载分类教程，使用实际快捷键和本地全文搜索。教程复用设置搜索的定位通道，只高亮控件，不触发操作。`ddm/guide_updates.py` 从程序目录读取当前版本和热修说明，与可用新版分开展示，不发起更新请求。`ddm/feature_marks.py` 管理本机批次、已读和五天期限，`ddm/feature_mark_ui.py` 负责入口圆点和设置胶囊，`ddm/feature_mark_options.py` 在指南中管理颜色、显示和已读。设置通过既有自动保存通道交回主窗口。

自由探索由主窗口按需创建。`ddm/exploration.py` 管理临时事件过滤、悬停计时、浏览白名单和退出清理。`ddm/explore_targets.py` 从本体控件和设置目录匹配固定说明、教程及快捷键，不读取输入框内容。`ddm/explore_ui.py` 绘制状态条、轮廓与说明气泡。`ddm/explore_panels.py` 提供只读菜单、布局选择器及使用设置副本的浏览窗口，不启动自动保存、更新或插件管理任务。独立设置进程和本地窗口通过原有导览请求返回 `explore`。仅从详情主动进入新手导览时才结束只读限制并转交已有导览。

主窗口沿用 `geometry` 字段保存 Qt 窗口位置、普通尺寸与最大化状态。`FullscreenPresentation` 恢复成功后清除播放全屏标记。进入播放全屏前保留窗口快照，直到播放全屏结束且 Qt 已退出全屏才允许更新快照，避免自动保存或关窗时写入临时状态。`MainWindow._restore_ui` 记录恢复结果，`WindowLayout` 在新配置或恢复失败时默认最大化。画中画独立保存窗口位置。

检查进程的生命周期证据由 `ddm/check_diagnostics.py` 持有：纯标准库入口在测试导入 Qt 前安装，设置测试子进程继承目录并登记自己的 PID 与角色；脚本入口仍由 `dev/checks/bootstrap.py` 管理。致命栈复用 `native_diagnostics.py` 的外部 watcher，Qt 对象及测试断言仍归原模块管理，不由采集器持有。普通软件启动不启用此测试采集；测试转储明确开启后不被设置快照的默认关闭值覆盖。

侧栏控件仍由Sidebar唯一持有。工具排序由SidebarNavigation协调，横竖迁移沿用SidebarOrientation的移交入口；移动前从当前父控件的实际布局及子布局显式移除，避免当前Qt绑定对隐式删除的QWidgetItem保留过期包装。控件和信号不重建；顺序不变时保留原布局项。

关注滚动区的父控件在两个方向始终是原列容器；PortraitSidebar只改变它在列布局中的顺序和既有滚动轴状态，不迁移卡片子树。工具控件经显式移除后由最终布局直接接收，避免先迁入临时容器；旧右列容器仅保留兼容引用并隐藏。

TilePresentation统一接收浮层置顶请求；交互缩放期间沿用Tile的待收尾标记，继续更新Quick遮罩，退出交互状态时同步恢复完整置顶顺序。状态、原生控件和收尾入口仍由Tile持有，不另建计时器或复制状态。

## 本页导航

- [定位与边界](#1-定位与边界) · [进程与运行形态](#2-进程与运行形态) · [代码分层与依赖方向](#3-代码分层与依赖方向)
- [启动与关闭](#4-启动与关闭) · [职责域与代表模块](#5-职责域与代表模块) · [状态所有权与生命周期规则](#6-状态所有权与生命周期规则)
- [关键数据流](#7-关键数据流) · [扩展点](#8-扩展点) · [修改时先看哪里](#9-修改时先看哪里)
- [详细模块职责](#10-详细模块职责)

## 1. 定位与边界

DD监控室CE 是 Windows 桌面应用，核心能力是同一面画面墙里播放多路直播，并逐路控制画质、声音、弹幕和录制。
本体内置 B 站播放与互动。其他平台、比赛二路和录制切片由独立插件提供。

| 属于本体 | 不属于本体 |
| --- | --- |
| 窗口与布局、画面墙、播放器生命周期、弹幕接收与绘制 | 虎牙/斗鱼/抖音/Twitch/YouTube 的取流与接口解析 |
| 设置、账号会话、图片缓存、录制进程、更新器、B 站直播互动 | 其他平台的专属登录页与互动业务 |
| 插件装载、事件分发、宿主 API、诊断入口 | 插件自己的界面、数据目录和后台进程 |

插件是**受信任的进程内代码**，能力与本体代码等价；不能把它当作权限沙箱。需要隔离时由插件使用
`--plugin-worker` 启动自己的进程。

技术栈：Python + PySide6（固定 6.11.2）、libmpv（`python-mpv`，运行库 `libmpv-2.dll`）、
外部 FFmpeg（录制与转码）、Qt Quick（部分弹幕/主题表面）。依赖清单以 `requirements.txt` 为准。

本架构只描述 Windows 桌面端。仓库中的 `mobile/` 是独立移动端实验，开发尚未完成，不参与桌面端的启动、
插件装载和发布流程；完成后再补独立的架构与发布文档。

## 2. 进程与运行形态

| 进程 | 启动方式 | 职责 | 退出 |
| --- | --- | --- | --- |
| 主界面进程 | 源码版 `run.cmd` 直接启动 `main.py`；打包版使用 `DD监控室CE.exe` | Qt 主窗口、播放器、弹幕、录制、插件、更新 | 关闭窗口或托盘退出 |
| 独立设置进程 | `main.py --settings-worker`（`DDM_SETTINGS_PROCESS=1` 时预热/打开） | 承载常规、弹幕、录制、通知、快捷键页面 | 设置窗口关闭或主程序退出 |
| 插件工作进程 | `main.py --plugin-worker <目录> <模块>` | 插件自己的后台任务，不构造宿主界面 | 插件自行管理 |
| 更新助手 | `main.py --apply-update <计划>` / `--apply-update-elevated` | 等待主程序退出、替换文件、必要时请求 UAC | 完成或失败后退出 |
| 独立诊断工具 | `tools/diagnostics` 构建的 EXE | 用户按需抓取窗口现场和已有日志 | 用户关闭 |

源码开发版允许手动多开，Windows 同一开发数据目录的文件请求交给首个实例。打包版通过 `ddm/single_instance.py` 限制每个用户一个实例，重复启动时唤回已有窗口。资源管理器的 `--open-file` 参数通过同一用户的本地通道转交。窗口就绪后只通知声明对应 `document_suffixes` 的首个已启用插件，由其 `open_document(path)` 处理。
主界面与设置进程通过标准输出上的 JSON 行通信，前缀为 `DDM_SETTINGS:`；不是网络端口，也不共享 Qt 对象。

## 3. 代码分层与依赖方向

```text
入口        main.py / ddm/app.py
             |
宿主协调    app_*.py、*_control.py、*_lifecycle.py（持有 Qt 对象与业务状态）
             |
职责模块    sidebar_*、wall_*、tile_*、stream_*、danmaku_*、recording_*、settings_*、plugin_* …
             |
基础能力    ddm/ui/*、theme.py、motion.py、widget_support.py、corner_geometry.py
             |
兼容出口    widgets.py、sidebar_cards.py（只做旧名字导出，不放实现）
```

依赖规则：

- 聚合入口只保留真正需要的接线：启动/关闭、跨模块编排、Qt 生命周期和必要的状态所有权。
  其余实现按功能留在职责模块；新增代码不把功能实现堆进 `app.py`、`dialogs.py`、`widgets.py`。
- 职责模块不反向导入 `ddm/app.py`、`ddm/dialogs.py`、`ddm/widgets.py`；需要宿主能力时通过构造参数、
  回调或 signal 传入，避免反向依赖和导入循环。
- 这是新增和迁移代码的依赖目标。当前 `danmaku_blocking.py` 仍在方法内导入 `SettingsDialog`，若干诊断模块仍导入 `MainWindow`；整理这些既有入口时应逐项核对生命周期，不把目标规则写成已全部实现。
- 判断标准：把这段代码删掉后，宿主还能不能正常工作？只有“接线/编排/生命周期”必须留在宿主；
  按钮绘制、协议解析、数据校验、文件格式等都应回到职责模块。
- 历史兼容入口逐步迁移，不要求一次改完。
- 基础控件不依赖画面墙、播放器或主窗口；主题令牌集中在 `ddm/theme.py`，不在页面里另建配色表。
- `ddm/widgets.py` 只保留兼容导出，项目内部直接导入职责模块；兼容导出必须指向同一对象，不复制类。

## 4. 启动与关闭

启动顺序（`main.py` → `ddm/app.py:main`）：

1. 解析入口模式（更新助手、设置进程、插件进程或主程序），主程序先初始化数据目录；
2. 创建 `QApplication`，打包版获取单实例锁，安装中文翻译、全局 QSS 和窗口图标；
3. 读取 `utils/config.json`，应用主题，处理首次用户告知、上次更新残留和旧版文件清理；
4. 还原关注房间与画面墙占位，构造 `MainWindow`（控制器、播放器表、侧栏、画面墙、托盘、快捷键）；
5. 安装按需诊断端点与界面看门狗，显示窗口，异步检查本体与插件更新；
6. 进入 Qt 事件循环；退出码在事件循环结束后统一处理更新/重启/进程退出。

关闭顺序（`MainWindow.closeEvent`）：

1. 托盘按用户选择可能只隐藏窗口，不进入销毁流程；
2. 退出画中画与全屏、隐藏窗口、置 `_closing` 防止迟到取流回调访问已释放播放器；
3. 停止设置进程、更新任务、轮询与计时器，关闭录制并发出 `app.closing` 事件；
4. 卸载插件、保存配置、停止弹幕与预览、释放全部播放器；
5. 等待后台线程收尾，清理更新/插件检查任务，最后由 `main()` 处理更新助手或重启。

改关闭流程时先确认：迟到回调、线程等待、Qt 父子销毁和配置保存四件事是否仍然成立。

## 5. 职责域与代表模块

| 职责域 | 代表模块 | 边界 |
| --- | --- | --- |
| 宿主协调 | `app.py`、`app_accounts.py`、`app_notices.py`、`app_shortcuts.py`、`app_updates.py` | 持有窗口状态、Qt 生命周期和跨模块编排 |
| 窗口与布局 | `window_layout.py`、`window_dpi.py`、`layouts.py`、`layout_picker.py`、`wall_layout.py`、`wall_widgets.py`、`resize_layout.py` | 几何、比例与方向；播放器归播放域 |
| 画面墙与格子 | `wall_*`、`tile_*`、`pane_danmaku.py`、`pane_source_picker.py` | 格子内容、类型与换位；播放器核心不在这里重建 |
| 侧栏与关注 | `sidebar_*`、`follow_folders.py`、`search.py`、`live_alert.py`、`watch_history.py` | 卡片、排序、文件夹与预览；账号身份归账号域 |
| 播放与流 | `player.py`、`stream_playback.py`、`playback_*`、`bili.py`、`bili_workers.py`、`hls_proxy.py`、`codec_control.py` | 取流、解码、重连与状态；原生窗口由 `video_surface.py` 约束 |
| 弹幕与 SC | `danmaku_*`、`live_danmaku*`、`video_danmaku*`、`super_chat*`、`video_super_chat.py` | 接收、过滤、排版与绘制；发送归插件 |
| 录制与回放 | `recording*.py`、`capture_control.py`、`recording_service.py` | FFmpeg 进程、片段与回放；界面状态归格子 |
| 设置 | `settings_*`、`settings_process.py`、`settings_worker.py`、`shortcut_actions.py` | 页面、独立进程与保存应用；配置默认值归 `config.py` |
| 外观与主题 | `theme.py`、`theme_*`、`skin*`、`appearance_preferences.py`、`continuous_corners.py`、`motion.py` | 令牌、材质、皮肤与动效；不接管播放器 |
| 账号与平台 | `account_*`、`oauth*`、`login.py`、`web_login.py`、`platform_login.py`、`profile_room.py` | 会话与关注读取；平台协议在插件 |
| 插件 | `plugins.py`、`plugin_*.py`、`workspace_*.py` | 契约、装载、凭据与工作区入口 |
| 更新与发布 | `app_updates.py`、`update_*.py`、`online*.py`、`release_repository.py`、`verified_download.py` | 检查、下载、校验与替换；不在主线程做阻塞 I/O |
| 通知与提示 | `notification_center.py`、`result_notice.py`、`user_notice.py`、`notice_diagnostics.py` | 通知生命周期；不持有账号内容 |
| 图像与缓存 | `images.py`、`image_cache.py`、`room_images.py`、`avatar_widgets.py`、`folder_icons.py` | 下载、缓存与裁切；界面只消费结果 |
| 画中画 | `picture_in_picture*.py`、`pip_*.py` | 复用已有播放格；不复制整套主界面 |
| 诊断与采集 | `*_diagnostics.py`、`responsiveness*.py`、`on_demand_diagnostics.py`、`diagnostic_*.py` | 轻量记录按入口启用，完整专项按需启动；有界记录，采集开销与路径变化见专项说明 |
| 数据与文件 | `config.py`、`data_paths.py`、`image_cache.py`、`file_ops.py` | 数据根、迁移与原子替换 |

## 6. 状态所有权与生命周期规则

- **单一状态来源**：房间、排列、每个格子的音量/静音/画质归 `MainWindow` 与格子对象；拆分出的控制器
  只持有自己的会话状态，不复制宿主状态。
- **Qt 父子关系**：明确 QObject 的持有者、父对象及销毁边界；控制器可引用仍有效的宿主，迟到回调不得访问已销毁对象。线程和定时器在宿主退出前停止。
- **异步回调**：取流、图片、状态轮询都可能在窗口关闭后到达；回调进入界面前检查 `_closing` 或所属对象是否仍有效。
- **播放器生命周期**：`TilePlayer` 由格子宿主创建和释放；换台、清格、布局变化时优先复用播放器核心，
  只有解码或宿主身份变化才重建。原生视频子窗口的几何由 `video_surface.py` 跟随 Qt 遮罩。
- **播放状态读取**：`playback_properties.py` 为每次加载单独订阅 libmpv 属性，事件线程只更新快照。
  播放检查、切换轮询和画中画比例查询从快照取值，首帧到达前不等待视频参数。
  停播或换流时解除订阅。后端不支持订阅或注册失败时沿用原读取方式。
- **多格画面适应**：主窗口按格子保存待适应的播放器，`stream_playback.py` 在每轮事件处理中取一格，
  确认播放器仍属于该格后才更新。进入和还原画中画时，`picture_in_picture.py` 等最终尺寸确定后
  再统一布局，`tile_presentation.py` 按该尺寸应用视频和弹幕遮罩。还原时，仅在隐藏的画面墙
  挂回主布局期间合并其子控件的字体和调色板通知，挂载结束即同步送达。画面墙显示前确定视频、
  遮罩和底栏的几何，显示后校正可见浮层顺序，移动后的文字刷新并入待绘制帧。
- **配置写入**：正常保存走 `config.save`；独立设置进程只回传变化字段，取消不应用。退出时保存当前状态，
  不在多个模块各自写配置文件。

## 7. 关键数据流

**播放**：`StreamPlayback` 解析房间与流地址（B 站内置，其他平台经插件）→ 取流线程返回结果 →
`MainWindow` 选择/复用 `TilePlayer` → libmpv 原生窗口嵌入格子 → `video_surface` 与浮层跟随几何 →
状态回传格子与侧栏。失败进入重试/冻结恢复；录制起始可复用已解析的流地址，画质锁定或录制重连可能重新解析来源。FFmpeg 录制使用独立连接，不共享播放器的下载连接。

**弹幕**：`DanmakuLifecycle` 按房间复用连接（B 站使用 blivedm，其他平台由插件的 `danmaku_client` 提供）→ 过滤与屏蔽 → 弹幕面板或画面弹幕渲染 →
Super Chat 单独存储与展示。发送能力由插件实现，本体只调用接口。

**录制**：`CaptureControl` 决定开始/停止、即时回放范围和画质锁定 → `RecordingManager` 启动 FFmpeg
子进程并记录会话与片段 → 完成后交给回放/插件服务。录制会话与播放器分别管理，退出时由宿主协调收尾。

**设置**：设置窗口在独立进程渲染，宿主传入配置快照；保存时只回传变化字段，宿主应用并写配置。
宿主页（外观、插件、更新）仍由主进程提供，通过原生窗口容器嵌入。环境变量 `DDM_SETTINGS_PROCESS=0`
可关闭独立进程，便于隔离排查。

**插件**：`PluginManager` 扫描 `plugins_user/<ID>/plugin.py`，注册事件、平台、格子菜单、发送和皮肤能力；
装载/卸载在 GUI 线程，普通 Python 回调异常由管理器捕获；同进程的阻塞或原生库故障不受此机制隔离。插件凭据以快照和代次传递，账号事件不携带明文密钥。

**更新**：检查（`release_repository` / `online`）→ 下载并校验 SHA-256（`verified_download`）→ 暂存 →
退出后由更新助手替换 → 失败保留原程序。插件更新与本体更新相互独立。
插件商店与后台更新共用 `plugin_catalog_api.cached_plugin_catalog`。插件仓库只汇总已公开的官方 Release，生成独立的正式目录和包含正式候选的预览目录。作者仓库和审核草稿不参与客户端发现。发布、撤回和归档后应核对对应目录，网站部署时镜像同一批签名文件。

`signed_plugin_catalog.py` 依次读取插件仓库 `store-catalog` 分支和官网 `/catalog/` 下的 `stable.json` 或 `preview.json`，用内置 Ed25519 公钥验证原文、来源、通道、时间、附件和增量元数据。在线目录最多 4 MiB，有效期 14 天，允许时钟快 10 分钟，拒绝覆盖已验证的更新批次。缓存保留签名原文，读取时重新验签并按本体版本选择兼容候选。两处读取失败时继续显示已验证的缓存。仅在从未获取签名目录且两处均明确返回 404 时，沿用旧版官方 Releases 接口和限流等待。下载仍校验官方地址、大小与 SHA-256，安装继续由 `plugin_packages` 校验包结构和清单。

## 8. 扩展点

| 扩展 | 入口 | 约束 |
| --- | --- | --- |
| 平台与互动插件 | `docs/plugins.md`、`plugins_user/_template_platform` | 只依赖公开宿主 API；不导入宿主内部模块 |
| 皮肤与分区美化 | `ddm/skin_parts.py`、`docs/features/skins.md` | 使用声明式外观槽；不替换宿主控件 |
| 诊断采集 | `ddm/diagnostic_session.py`、`dev/checks/` | 普通入口保留轻量日志，完整采集按需、有界、脱敏；方法与开销见[卡顿采集](../development/responsiveness-capture.md) |
| 布局与直播间组合 | `ddm/layouts.py`、`room_presets.py` | 保存结构要有版本兼容和旧配置回退 |

## 9. 修改时先看哪里

| 想改的内容 | 先读 | 首先改 |
| --- | --- | --- |
| 窗口/布局/全屏 | [窗口缩放性能](../features/resize-performance.md)、`docs/development/ui-components.md` | `window_layout.py`、`wall_layout.py` |
| 播放/取流/解码 | `docs/bug-cases.md` 中播放类案例、`stream_playback.py` 文档字符串 | `stream_playback.py`、`player.py` |
| 弹幕/SC | `docs/development/testing.md` 对应小节 | `danmaku_*` 或 `super_chat_*` |
| 设置页 | `docs/development/ui-components.md`、`settings_control.py` | `settings_*.py` |
| 录制/回放 | `docs/plugins.md` 录制服务章节 | `capture_control.py`、`recording*.py` |
| 插件接口 | `docs/plugins.md`、`plugin_types.py` | 先加能力检查，再改宿主 |
| 外观/主题 | `docs/features/appearance-design.md`、`docs/features/skins.md` | `theme.py`、`skin_*` |

## 10. 详细模块职责

画面墙边框组件与拖动会话由 `ddm/wall_border.py` 维护：`WallBorderInteraction` 以画面墙为QObject父对象，统一持有悬停、拖动、待处理位置与32ms合并定时器；预览仍是画面墙的直接Qt子控件，格子边框仍归原格子。WallGrid保留布局/比例/格子状态与旧方法及只读诊断别名，不重复保存活动拖动状态。

直播间组合的快照、保存、重命名、删除和恢复由 `ddm/room_preset_control.py` 的 `RoomPresetController` 协调；校验/比较留在 `room_presets.py`，卡片/管理交互留在 `room_presets_ui.py`。主窗口保留旧方法委托，仍是配置集合、活动组合、恢复事务标志、退役格子及播放器/录制服务的唯一状态所有者，控制器不另存副本。

`ddm/layout_presets.py` 按内置预设 ID 保存分隔线比例和快捷键，兼容此前已保存的自定义条目。`ddm/layout_preset_editor.py` 在画面墙上预览和编辑临时比例，确认后经现有布局流程应用。当前直播间及格子顺序由画面墙保管。

`ddm/snap_grid.py` 校验自定义网格占位并计算吸附后的矩形。`ddm/snap_grid_editor.py` 在蒙版上编辑占位，播放墙复用同一几何，配置用空占位表示被跨格画面覆盖的底格。`ddm/sidebar_drag.py` 将自定义网格内画面及其独立透明控制栏的拖放统一交给播放墙。`ddm/wall_snap_grid.py` 对预览和松手使用同一落点判定。拖动墙内视频时，等比缩放快捷键把临时尺寸和抓取偏移保存在本次拖动的 MIME 对象中。预览与松手均检查占位，禁止挤开其他画面或改绑弹幕，取消时无需回滚布局。墙内画面拖到内置弹幕格时，先由 `PaneDanmaku.tile_drop_swaps` 按当前所属读取设置。关联或更换主播时，整块弹幕栏显示链条图标，松手调用 `choose_source` 更新所属，保留网格占位。选择交换位置时沿用网格规则，画面格中央一半面积用于内部交换，外围用于外部换位。`ddm/snap_grid_guide.py` 用双箭头和四向箭头分别提示两种操作。从关注栏拖入直播时，`ddm/sidebar_drag.py` 将透明控制栏归回所属画面，`ddm/wall_snap_grid.py` 按实际接收替换的画面整格显示四向箭头。松手仍由该格接收房间，空位按原有横竖屏规则预览和放入。
`ddm/snap_grid_moves.py` 计算整块换位、多个阻挡格联合避让和弹幕高度变化。`ddm/wall_snap_grid.py` 将播放墙的拖放与滚轮操作转换为这些几何变更，并同步弹幕绑定与布局保存。弹幕格的高度步进与直播格相反。网格按组暂存每次延长前的成员位置，收缩时只还原本组，成员几何变化或布局重置时丢弃失效记录。自由绘制复用已有的连续滚轮回退记录。

`ddm/snap_grid.py` 根据逻辑网格、视频占位和弹幕绑定计算等比十六格的可伸展行列。播放墙、预设编辑器和直播间组合缩略图共用这套像素坐标计算，预览按落地后的占位计算，保存时只记录逻辑格。`ddm/shortcut_actions.py` 统一读取布局滚轮的方向，`ddm/wall_snap_grid.py` 根据当前视频比例或同场直播的方向预查结果判断能否单独调高。

更新协调由 `ddm/app_updates.py` 的 `AppUpdates` 管理：启动软件/插件检查、结果回填、已读筛选、红点及通知；在线协议、任务和页面仍在 `online`/`online_ui`。主窗口唯一持有任务、检查标志、候选版本、启动定时器和通知，任务Qt父对象及连接的旧回调不变，关闭时仍由主窗口中断和等待。旧方法保留薄委托，控制器仅引用宿主。

设置协调由 `ddm/settings_control.py` 的 `SettingsControl` 维护普通/独立设置入口、预览上下文、页面连接与保存应用流程；`settings_process`/`settings_host` 继续维护进程通信和嵌入宿主页。主窗口唯一持有配置、进程、宿主页、更新页及退出状态，旧方法保留薄委托；三个涉及对话框类型的方法由主窗口传入原 `SettingsDialog` 工厂，保留既有替换入口，协调器不反向导入主窗口。

`settings_wheel.py` 负责 Windows 跨进程嵌入边界的纵向滚轮投递：宿主端转交真实子控件，设置子进程端经 `host-wheel` 消息转交宿主，页面滚动和输入控件规则仍归 `SettingsInputFocus`。原生过滤器以对应嵌入 QWidget 为 Qt 父对象，随父对象销毁移除；隐藏区域和弹出菜单不拦截。屏幕物理坐标按嵌入窗口原生边界及当前 DPI 转为页面局部坐标。

退出时 MainWindow 先进入关闭状态并调用 `SettingsProcess.stop()`，再隐藏和收尾。设置进程负责按已报告的工作进程 PID 校验窗口后异步隐藏外壳，工作进程收到退出指令后先隐藏、停止自动保存观察，再按既有顺序解除外部窗口嵌入；SettingsHost 不提前析构仍被子进程引用的页面。关闭期间的遮挡变化不再重新显示 Quick 弹幕窗口，最终 `finish()` 仍负责在主事件循环结束后等待或终止工作进程。

窗口方向与布局协调由 `ddm/window_layout.py` 的 `WindowLayout` 维护排布、方向布局记忆、显式布局选择、扩容清空隐藏房间、缩容开播优先和窗口限位；主窗口保留旧委托、方向检测/事件入口，唯一持有方向与布局记忆及Qt控件。墙的布局模型、比例与边框拖动仍在原模块，原生窗口父对象不变。

主窗口原生事件入口在交互WM_SIZE及跨屏WM_DPICHANGED到来、Qt处理子控件之前启用现有画面墙合并布局；WindowLayout继续持有手势收尾协调，墙与格子各自持有合并状态和既有定时器。非交互DPI、纯移动和默认Qt消息处理沿用原路径，不建立第二套跨屏几何或播放器状态。

Windows 主窗口收到显示模式或 DPI 变化时，非拖动路径由 `window_dpi.DpiEventBatch` 复用窗口的 150 ms 布局收尾定时器。播放墙合并中间布局，视频表面保留 Qt 遮罩，借现有重试定时器延后原生裁剪。隐藏、进入手动拖动或取消布局时解除等待。日志中布局稳定时间包含等待，单独记录超过 200 ms 的手动跨屏事件重放。两者不能代替原生线程栈。

交互跨屏的Widget层DPI／屏幕通知由 `window_dpi.DpiEventBatch` 合并。该QObject及零间隔定时器归MainWindow所有，临时应用过滤器仅覆盖本窗口当时已有的Widget树；Qt原生QWindow的屏幕状态和几何继续正常处理，Widget通知在队列收尾按首次顺序各重放一次。重放前移除过滤器、清空缓存，销毁的控件跳过，退出时取消；外部窗口及其他事件继续原派发。只缓存接收者与通知类型，几何和播放器状态仍归原模块。

Windows主窗口构造时启用Qt原生同级控件按需创建策略；视频由TilePlayer显式绑定HWND，FullscreenBar显式保留自身原生窗口并由Qt路由普通子控件输入。WindowLayout在首次原生交互时结束启动阶段，避免依赖被子窗口遮满的主窗口Paint。BadgeSurface及VideoCorner使用已有的合并上传定时器保证原生alpha，不依赖偶然曝光；状态仍由原控件持有，Qt父子关系及播放器绑定不变。

画面墙沿用Windows的Qt默认原生祖先策略，布局根／内容容器与画面墙保留原生父子边界，视频及浮层仍归各自原控件。坐标统一使用Qt映射，原生命中回归同时核对实际原生父窗口与物理相对位置，继续沿用原屏幕／DPI通知及交互收尾。

设置页实现按职责由 `settings_general`、`settings_notifications`、`settings_shortcuts`、`settings_danmaku`、`settings_recording`、`settings_plugins`、`settings_appearance` 维护；`shortcut_actions` 唯一定义快捷键契约。`ddm/app_icon.py` 读取打包图标并应用到各进程的 Qt 窗口；主窗口设置保存后同步独立设置进程，托盘随主窗口图标更新。外观页同步主题时刷新应用图标列表的文字和选中色，保留原有图标和选项。`dialogs.py` 保留设置窗口协调与旧导出，按原顺序装入同一Qt类；旧编解码编辑工厂使用一次按需兼容导入，旧插件页工厂仍由设置窗口解析，不复制控件状态。

添加房间、关注导入及共享文件夹选择逻辑由 `ddm/room_dialogs.py` 维护，账号窗口/主窗口直接依赖该模块，旧 `ddm.dialogs` 仍导出相同类和辅助函数。设置进程从 `shortcut_actions` 读取同一份快捷键契约。

关注文件夹编辑器、智能文件夹显示副本和标题按钮由 `ddm/sidebar_folders.py` 维护；`sidebar_cards` 和 `widgets` 保留同类兼容导出，侧栏内部直接使用职责模块。显示副本沿用原卡片及同一room对象，预览定时器仍是副本的Qt子对象，模型/关注集合仍归侧栏。

播放请求与应用由 `ddm/stream_playback.py` 的 `StreamPlayback` 维护逐格启动、画质策略、取流回调、播放器接线及失败分支。窗口唯一持有播放器、解析器代次集合、录制/重试和Qt子对象；旧入口委托并传入原解析器/播放器工厂，保留既有替换契约。回调仍经窗口入口动态路由，不反向导入主窗口，不新增定时器或复制状态。

单格编码/解码设置协调由 `ddm/codec_control.py` 的 `CodecControl` 维护继承值、重取流决策、编码保留回写、实际状态和对话框接线。窗口唯一持有codec_overrides所属格子、原解析器/播放器及对话框映射，旧工厂由主窗口传入，Qt父对象和迟到结果检查保持；设置页控件、协议和解码实现不迁移。

关注文件夹协调由 `ddm/sidebar_folder_control.py` 的 `SidebarFolderControl` 维护创建/归类/默认/智能副本、标题拖动和分组条目；筛选由 `ddm/sidebar_filter.py` 的 `SidebarFilter` 维护搜索、折叠/开播过滤及可见条目。Sidebar唯一持有文件夹、归属、卡片/标题缓存、选择和拖动状态，旧方法继续委托；对话框/标题/副本的旧工厂由Sidebar传入，Qt父对象及动画参数不变，不新增计时器或复制状态。`follow_folders`继续维护纯数据规则，`sidebar_folders`继续维护控件本体。 批量展开／折叠与实际折叠判断仍归该控制器；收起策略沿用常规设置保存和热应用链；当前会话展开前的收起ID集合只归Sidebar持有，模式不变的设置保存不清理，模式切换或重载时清理，不持久化第二份模型；隐藏的顶部头像条延后到实际显示时同步，封面仍使用既有屏外dirty延后裁切；Sidebar唯一持有临时搜索自动展开策略，普通持久化状态仍使用原文件夹collapsed字段；筛选栏按钮、管理菜单及可配置快捷键均委托同一批量入口，单次刷新和保存，不复制房间或文件夹状态。

关注栏多选由 `ddm/sidebar_selection.py` 的 `SidebarSelection` 维护批量选择、Ctrl/Shift选择、拖动分组与删除信号；顺序由 `ddm/sidebar_sort.py` 的 `SidebarSort` 维护过滤落点换算、组内换位、置顶、文件夹排序及常看缓存协调。Sidebar唯一持有选择/锚点、卡片顺序、配置和WatchHistory，旧Qt入口保留薄委托；排序菜单的QActionGroup仍归菜单，实际卡片/定时器归属不变。计分模型仍在watch_history，拖放会话仍在sidebar_drag。

关注栏账号展示/菜单协调由 `ddm/sidebar_account_control.py` 的 `SidebarAccountControl` 维护，登录/退出仍向宿主既有信号派发；原菜单/账号行工厂由Sidebar传入，延迟登录保留Sidebar的Qt上下文。横竖布局、借用控件、账号形状和收起/展开由 `ddm/sidebar_presentation.py` 的 `SidebarPresentation` 维护，Sidebar仍唯一持有所有控件/布局/状态。控件身份、父子迁移、滚动约束及收起异常收尾沿用原行为，Qt虚方法和旧入口留在Sidebar。

Sidebar卡片集合和显示同步由 `ddm/sidebar_items.py` 维护，指针命中/拖动展示由 `ddm/sidebar_interaction.py` 维护；布局选择器协调复用SidebarPresentation。Sidebar保留组装、Qt事件和旧委托，卡片/预览计时器/拖放会话仍由原Qt宿主持有。

`fullscreen_bar.py` 按格子内缘裁切窗口态透明播放控件。16∶9 适配时沿实际视频区域的圆角裁切，无缝布局沿用直角。画面格隐藏时，`Tile.hideEvent` 同步收起顶部和底部的独立工具窗口，避免控件覆盖替换后的弹幕格。

播放格职责：`tile_widgets.py` 保留 Qt 宿主、组装与事件；`tile_state.py` 维护媒体状态/画质/音频展示，`tile_controls.py` 协调控制条交互，`tile_presentation.py` 排列浮层与原生遮罩，`tile_context_menu.py` 构建运行时菜单。状态、信号、定时器与子控件仍只由 Tile 持有。

`info_rail.py` 按视频可用宽度排列顶部信息，给右上角控件、绘图手柄和下方亲密度任务行留出空间。Windows 下每格的 `InfoRail` 持有一个原生子窗口。时长、人数、标题和粉丝牌是普通 Qt 子控件，分别处理命中、面板定位和弹幕遮罩。收放时先完成布局，再把整条信息合成一张带透明度的位图提交，避免分段换位时出现新旧内容混排。

`ui/optical_text.py` 为关注卡片的粉丝牌、直播状态和播放格顶栏测量字形。对字形透明度的水平、垂直投影分别做高斯近似平滑，降低密集笔画的权重，每轴最多补偿 1 个逻辑像素。按字体、文字和设备缩放缓存偏移量，时长和人数共用固定数字样本。只调整绘制位置，保留各段的命中和遮罩。卡片底部各项以平台图标纵向中心对齐。

`medal_chip.py` 负责关注卡片、播放顶栏、详情和佩戴列表的小圆角粉丝牌。舰长等大航海标识放在牌外左侧，侧栏空间不足时优先保留牌面。弹幕内嵌图片继续由 `danmaku_format.py` 按弹幕字号绘制，保留平台配色和显示开关。

用户启用自动佩戴后，`bili_interaction` 在发送时向 `room_medals.py` 请求当前账号的持牌名单，复用正在进行的读取。`bili_api.py` 解析房间后将实际房号和主播 UID 交给 `bili_medals.py`。后台线程串行处理名单刷新、手动佩戴和各播放格的换牌与发送，发送请求返回后才允许下一次换牌。佩戴结果独立于弹幕发送结果，切房或换号后取消尚未发出的弹幕。

`room_info.py` 在主窗口管理画面和侧栏共用的面板及切房、换号和退出。`room_medals.py` 复用当前账号的持牌名单与任务服务，`medal_chip.py`、`medal_panel.py` 负责显示和确认操作。关注卡片按当前账号在对应主播的粉丝牌记录显示大航海身份。切换佩戴影响当前账号的所有直播间，点赞仍需启用观看上报。`bili_interaction/audience_api.py` 和 `audience_popup.py` 按需载入高能榜与大航海，在线人数和榜单共用 `bili.room_online_rank` 的短期缓存。

主窗口协调：`app_accounts.py` 账号与关注导入；`app_shortcuts.py` 快捷键绑定和鼠标目标判断，Alt+M 仅在指针命中有画面的格子时调整各路静音状态；`fullscreen_control.py` 全屏业务；`app_notices.py` 用户通知。播放状态、房间管理、录制源刷新、弹幕消息和设置应用分别归并至原有 StreamPlayback、RoomPlacement、CaptureControl、DanmakuLifecycle、SettingsControl。MainWindow 保留组装、Qt 事件、状态快照与关闭收尾；旧方法继续薄委托，异步任务/Qt 父对象/共享映射仍归窗口。

SC 职责：`super_chat_model.py` 为无 Qt/网络依赖的数据归一化、过期和排序；`super_chat_api.py` 为 B 站快照协议/工作线程；`super_chat_presentation.py` 为布局、预览、头像和绘制；`super_chat_widgets.py` 为弹幕面板卡片，`video_super_chat.py` 为画面 SC 浮层。`super_chat.py` 保留旧导出，滚动画面弹幕继续由 VideoDanmaku 负责。

关注栏和菜单拖动共用 `row_motion.py` 的行位移，调用方仍持有动画字典、16ms GUI时钟与生命周期；关注栏保留原字段、150ms OutCubic和薄委托。`tray_menu.py` 清洗托盘菜单选项并绘制设置示意，运行时动作由SystemTray持有，设置页上下独立编辑两份菜单。

`system_tray.py` 中的 `CloseWindowDialog` 负责关闭提示、独立的记忆选项和等宽操作按钮，`SystemTray` 负责应用关闭选择与协调隐藏后的播放。`tray_preview.py` 仅采集格子几何/类型/标签并绘制布局示意，不取视频帧、不落盘、不持续刷新。`tile_menu.py` 的窄菜单预览和功能列表共用选择状态，界面排序不复制配置。

小窗职责：`pip_geometry.py` 合成几何；`pip_preview.py` 布局预览；`pip_picker.py` 房间选择；`pip_window.py` 原生浮窗及控制。`picture_in_picture.py` 保留原有播放格借用/归还与业务状态，不复制播放器；旧类名兼容导出保持身份。

插件列数按可读卡宽及实际卡片最小宽度确定，不将可省略的进度全文当成列宽门槛；展开仍保持独立列。软件更新页仅重排固定标题、版本操作卡、有界更新说明与原数据区，复用下载/保存/准备/显式重启接口。

更新说明沿用局部滚轮约定，文本视口接收直接和嵌入投递的滚轮并在边界消费事件；普通设置页滚轮策略保持原样。更新操作区域按当前可见控件计算尺寸，闲置/完成靠左相邻，传输或失败说明时展开，原任务及状态来源不变。

在线界面职责：`online_tasks.py` 工作线程与页面关闭后的退役清理；`plugin_downloads.py` 由主窗口持有插件下载／安装任务和状态，设置关闭后继续；`download_progress.py` 采样字节和速度，`update_progress_ui.py` 在通知、更新页和插件卡片显示进度及完成反馈，`ui/progress.py` 提供主题进度条。`plugin_store_ui.py` 插件商店；`plugin_details_ui.py` 卡片内详情展开和文本自适应高度，由卡片拥有并随外层列表滚动，复用原卡片底部操作组；`plugin_card_layout.py` 按筛选后顺序将卡片分入等宽独立列，分别计算高度，展开只推动本列；`app_update_ui.py` 软件更新页；`update_notice.py` 更新提示与标记；`result_notice.py` 用户结果通知；`update_offers.py` 版本提示数据。`update_errors.py` 将在线任务异常分类为可读失败原因，`update_progress_ui.py` 在原操作行显示换行反馈；关闭更新浮层仅标已读，通知中心保留恢复同一任务的入口。`online_ui.py` 保留旧导出和已有任务/通知替换入口，退役集合只保留一份。

B 站职责：`bili.py` 统一持有 HTTP 接口、凭据和协议参数；`bili_workers.py` 持有六种 Qt 取流/查询工作线程。`room_input.py` 提取分享文本及房间／个人主页身份，`bili_profile.py` 通过无账号公开接口将 UID 查询为真实房间号；查询只在现有 `InfoResolver` 工作线程执行，不持有配置或界面状态。工作线程在调用时读取原 API 模块，未复制凭据或函数引用，旧类导出与测试替换入口保持。

画面墙职责：`wall_geometry.py` 自动列数计算；`wall_layout.py` 格子几何、预设/角点比例、边框比例应用与缩放收敛；`wall_presentation.py` 全屏/小窗/侧栏动画期间的原生呈现。WallGrid 保留容器、格子与弹幕分区接线、Qt 事件，所有比例/定时器状态仍归 WallGrid，拖边会话继续归 WallBorderInteraction。

录制职责：`recording_process.py` 为 Windows 后台进程/Job Object；`recording_output.py` 为 FFmpeg 参数与容器/路径；`recording_session.py` 为每路会话数据与分段簿记；`recording_replay.py` 为租约、回放保留和导出。RecordingManager 保留编码器/取流/子进程轮询与关闭协调；会话、租约、导出和定时器仍只有一份。

普通录像由 `recording_names.py` 预览模板、校验相对目录并预留导出路径。`recording_segments.py` 跟踪当前文件大小和稳定的标题变化，沿用 RecordingManager 的分段轮询。录制会话持有当前段的 `recording_xml.py` 写入器，复用宿主弹幕订阅。导出开始后由 SaveTask 接管，成片成功后才发布同名 XML。标题排除只在 AutoRecording 决定是否开录时检查。

`RecordingManager` 持有 `recording_history.py` 的本体普通录制历史。以输出文件为单位，在应用数据目录的 `utils/recording-history.json` 原子写入状态、已封存的分段名和当前 FFmpeg 编号规则。仅记录房间标识和展示、命名、恢复所需字段，不保存取流地址、请求头或账号配置。每个数据目录只有一个实例写入。主窗口显示后，`AppNotices` 将上次异常停录、未收尾和待处理的导出失败合成一条通知，交给通知中心后清除本次提醒标记。「录制」设置页按需创建 `recording_history_page.py` 的历史子页，切换时保留原设置控件。通知携带记录 ID，沿用设置定位流程打开该子页，导航仍选中「录制」。

`recording_recovery.py` 在后台校验本条任务的文件、合并视频并恢复完整弹幕。`recording_exit.py` 将恢复任务纳入退出等待。主线程轮询并提交结果，成功后通过 `recording_replay.py` 复核分段占用与文件身份再清理。历史仅保留最近 200 条已结束记录及活跃、可重试任务，不替代插件录像库，不清理成品。

插件职责：`plugin_types.py` 为公开协议/平台数据/上下文；`plugin_manifest.py` 为目录身份和元数据验证；`plugin_packages.py` 为安装、移除和目录清单。PluginManager 继续管理装载、事件分发与注册，凭据、控件、工作区和通知仍复用既有独立模块。旧插件 API 导出和单例注册表不变。

皮肤编辑职责：`skin_controls.py` 为共享素材控件/文件名显示；`skin_part_settings.py` 为分区外观编辑与预览；`skin_settings.py` 保留全局背景/遮罩控件和旧导出。分区对话框按需构造全局控件，避免互相提前导入，皮肤素材/预览/应用继续复用原有独立模块。

弹幕呈现职责：`danmaku_format.py` 为富文本/勋章格式；`danmaku_document.py` 为文档、表情和有界历史；`danmaku_alignment.py` 供列表与滚动弹幕共用，按文字可见区域校准图片和 Unicode 表情的垂直位置；`danmaku_scrolling.py` 为跟随及滚动位置；面板保留 Qt 控件和事件。`video_danmaku_raster.py` 为异步光栅资源，`video_danmaku_surface.py` 为原生/Quick 表面接线；VideoDanmaku 继续负责弹幕准入、轨道与时钟，SC 画笔归 video_super_chat，旧静态入口保留。

弹幕图片由 `image_workers.py` 的 ChatImageRequests 调度。应用持有最多 4 个工作线程的共享池，任务只携带请求数据和结果对象。`images.py` 使用 QImage 解码并复用表情缓存。画面、弹幕文档和 SC 头像分别管理待处理请求，借助所属控件的定时器在主线程取回结果。清空或销毁时取消排队请求并丢弃在途结果。应用退出先清空线程池队列，再等待运行中任务结束。

其他边界：`image_workers.py` 为图片缓存/下载工作线程，路径和缓存代次仍由 images API 持有；`account_workers.py` 为关注账号解析线程；`live_danmaku_protocol.py` 为三站只读弹幕编解码，连接/重连仍由 LiveDanmakuClient 负责；`add_room_dialog.py` 为添加房间，`room_dialogs.py` 为关注导入，文件夹动作归 `room_folder_controls.py`；`skin_assets.py` 为素材验证/导入，`skin_background.py` 为背景表面，SkinController 仍在 skins；`settings_worker.py` 为独立设置进程界面，SettingsProcess 保留宿主 QProcess 传输和公共协议入口。

登录边界：`bili_login_worker.py`、`oauth_worker.py`、`platform_follow_worker.py` 分别持有扫码、OAuth、平台关注协议工作线程；原 login/oauth_login/platform_login 保留具体登录界面及旧工厂。`platform_profiles.py` 统一持有浏览器 profile 注册表与退出清理，原模块只是同一字典的兼容引用。

房间细分：`room_catalog.py` 管关注目录、异步添加/删除与平台启停；`room_navigation.py` 管房间输入、主页识别和浏览器入口；`watch_history_sampling.py` 将可见播放状态采样交给既有 WatchHistory。RoomPlacement 保留格子放置/互换与旧方法委托，catalog/navigation 只引用同一窗口。`room_configuration.py` 管配置中的房间整理、平台挂起恢复与启动占位数据，config 保留路径、读写、设置定义及兼容导出。

SC 展示细分：`super_chat_layout.py` 为测量/位置/画笔原语及可读字号下限，`super_chat_animation.py` 为运行时展开/折叠期限与按格子尺寸自动紧凑的状态，`video_super_chat.py` 持有画面正文/标题滚动，`super_chat_widgets.py` 保留弹幕栏正文阅读位置，`super_chat_avatar.py` 为头像资源与绘制，`super_chat_preview.py` 为设置预览与位置编辑。原 super_chat_presentation 保留兼容导出，项目内部按实际职责导入，QObject/定时器父对象不变。屏蔽来源元数据的持久化与匹配归danmaku_filter/danmaku_blocking，settings_danmaku_blocking仅编辑及展示；字体搜索保留FontSelectControl的选择/保存契约。

关注栏呈现细分：`sidebar_orientation.py` 管横竖布局与借用控件，`sidebar_collapse.py` 管收起/展开协调，`sidebar_layout_picker.py` 管布局选择器；账号形状/显隐归既有 SidebarAccountControl，焦点交互归 SidebarInteraction。SidebarPresentation 保留兼容委托及外观行同步，控件、动画、计时器、状态全部仍归 Sidebar。

响应采集细分：`responsiveness_probe.py` 为通用心跳、调用计时、进程计数和有界堆栈；`folder_motion_capture.py` 为文件夹动画证据；`theme_capture.py` 为主题及其动画证据。responsiveness 保留通用安装协调与旧导出，旧监测替换点在调用时解析；原 Probe/采样线程、上限、输出字段和隐私规则不变。

设置首次显示专项由 `settings_performance.py` 按需安装，复用 Probe，分别在宿主设置协调器构造和 worker 创建对话框前接线；worker 的覆盖方法在实例化前包装，避免信号仍连接未采集的旧方法。采样线程只读 Python 状态和调用栈，首次绘制过滤器与心跳定时器由 QApplication 持有；退出或应用销毁时停止采样。记录位置沿用宿主诊断目录，不保存控件值或消息负载。

设置布局准备成本由原职责模块处理：`ui/select.py` 只缓存测得的选项宽度，不缓存选中值，模型信号使宽度失效，字体／DPI／根索引和模型列加入测量条件；替换模型前解除旧模型信号。`settings_layout.py` 增量添加卡片，已有控件与布局项保持原所有权，列数变化时仍统一重排，不增加后台预加载或页面状态副本。

外观图库的项目、选择及导入控件仍归 `skin_gallery.py` 所有；`skin_thumbnails.py` 仅在任务池中读取本地文件并产出 QImage，不访问 QWidget/QListWidgetItem，不创建 QPixmap。图库接收排队结果后按批次和路径更新原项目，刷新／销毁通过取消事件停止旧批次。设置性能日志复用 Probe 的有界记录与采样，QueueListener 只负责后台写盘；退出先停止采样，再排空日志并关闭处理器，详细函数剖析改为显式启用。

独立设置的可见常规编辑器由worker持有，隐藏宿主通过工厂的 `hosted=True` 使用 `settings_host_general.py`，仅维护旧插件Show扩展需要的插入grid、平台显示锚点与GeneralContributions。对话框类型、插件经理和accepted接线不变；其余常规值由对话框初始快照及worker保存协议提供，不另建一套隐藏编辑状态。一般设置入口和预览默认仍使用完整GeneralSettingsPage，MainWindow工厂只作薄参数转交；隐藏页和贡献控件均继续归宿主对话框的Qt父子树管理。

嵌入滚轮桥接复用已有原生父窗口，在投递时读取effectiveWinId及最新容器偏移，不为坐标换算强制创建额外原生容器。分区美化普通模式只拥有素材字段的控件，其余显式样式继续来自原配置与草稿；专业模式保留完整编辑器，避免为普通入口复制一套不可操作的隐藏编辑状态。

设置子阶段计时由 `settings_performance.measure` 承接，窗口协调与编辑器在原调用位置传入操作；采集器不提前导入或构建页面，不持有编辑器、参数或返回对象。普通入口直接调用操作，启用时只记录固定阶段名和耗时，保留调用时序及异常语义。

SelectControl由组合框继续持有唯一模型和选中值，关闭时仅绘制控件表面；定制列表、代理及弹窗样式在首次展开或显式view/setView访问时创建，仍由原Qt父子树管理。尺寸缓存、外部自定义view以及字体选择器的搜索接线沿用原入口，不复制选项或选择状态。

在线协议细分：`release_repository.py` 为官方仓库 HTTP/ETag/清单与产物校验；`app_release_api.py` 为本体版本及发布说明；`plugin_catalog_api.py` 协调签名目录、版本兼容和持久缓存，首次发布前兼容旧版 Release 查询；`verified_download.py` 为取消/大小/hash校验/有限重试下载。online 保留公开 API 导出及既有替换点，不再维护插件 ID 白名单，缓存状态仍由调用者传入。

### 诊断中心与崩溃证据

- `ddm/settings_diagnostics.py`：设置内诊断表单、采集状态及手动导出反馈。
- `ddm/diagnostic_export.py`：QProcess 导出/现场采集协调、临时请求与取消清理；复用独立工具后端。
- `ddm/native_diagnostics.py`：Qt导入前安装原生采集、组件状态与转储开关。
- `ddm/qt_lifecycle.py`：关键对象生命周期的有界记录，不持有QObject。
- `tools/native_diagnostics/capture.cpp`：原生未处理异常通知DLL和独立栈/可选转储进程；`dev/build_native_diagnostics.cmd` 构建。
- `tools/diagnostics/CommandLine.cs`：固定JSON请求的无界面入口；WinForms和设置页共用 `Collector.cs`。
- `dev/native_diagnostics_fixture.cpp`、`dev/selfcheck_native_diagnostics.py`：隔离受控崩溃、正常退出、栈与转储回归。
- `dev/selfcheck_settings_diagnostics.py`：临时安装目录中的设置页、实际导出、取消及生命周期回归。


画中画的六格视频/弹幕组合由 `ddm/pip_composition.py` 维护无状态的格位规则：读取既有辅格弹幕绑定，不持有或复制Qt控件和可变配置。控制器协调选择和宽高比，预览与墙的画中画呈现共用格位；弹幕面板、消息文档及来源继续由原PaneDanmaku/WallGrid持有。

头像绘制、圆形裁切与关注头像条集中在 `ddm/avatar_widgets.py`，不依赖主窗口、播放器或 `ddm/widgets.py`。`widgets.py` 保留原组件名的导入兼容；通知和提示组件直接引用头像模块。关注栏拖拽会话由 `ddm/sidebar_drag.py` 管理，排序、归类和播放仍使用原有业务接口。播放恢复调度集中在 `ddm/playback_recovery.py`，独立持有重连与冻结恢复状态及定时器；主窗口负责播放器操作、界面和插件事件，并保留原有内部入口的委托。房间拖入、换格和保留播放器的格子互换策略集中在 `ddm/room_placement.py`，不导入 Qt 或播放器；主窗口保留原入口委托，继续提供播放、录制和界面服务。

播放失败的原因文案由纯函数模块 `playback_feedback.py` 按已观察到的连接／源／解码证据生成；未确定时不推断原因，原始异常不进入界面。`PlaybackRecovery.failure_details` 唯一持有每格最近失败原因，成功、清格及关闭时清理；Tile 只保存当前展示的状态与补充文字。`TileState` 和 `TilePresentation` 复用 `LoadingIndicator` 展示居中反馈、适配尺寸，`CodecControl` 及 `StreamPlayback` 提交故障证据，重连与解码策略不由展示层改变。

开播提醒在可见画面墙满员时，通过 `ddm/wall_replacement.py` 选择替换目标；选择、取消和鼠标事件属于 UI 层，实际换房复用 `ddm/room_placement.py` 的播放与录制协调。

开发诊断从本体 MCP 发起。运行中采集由本地管道按 PID 调度。启动专项由 `ddm/diagnostic_startup_request.py` 保存一次性请求，源码版 `main.py` 领取后交给 `dev/startup_diagnostics.py` 安装对应采集器。用户仍可从设置或独立工具导出已有诊断日志。

直播状态和人数轮询由 `ddm/room_status.py` 协调。每个主窗口按需创建并持有各一个 `StatusPoller` 和 `StatsPoller`，信号只连接一次。主线程处理完成信号并等待该轮退出后，才可更新房间列表、平台快照和状态摘要，重新启动同一个 QThread 对象。空闲时不运行后台线程。关闭时请求中断，等待进行中的请求结束，轮询对象随父窗口销毁。

房间头像、封面和横幅的加载协调及界面回填集中在 `ddm/room_images.py`；主窗口保留原入口和调用时加载器构造器，继续持有线程引用及退出等待。缓存读写与下载仍由 `ddm/images.py` 实现，图片协调器不负责账号头像和播放器。

录制开关、即时回放范围与额度、录制前画质锁定/恢复及录制计时集中在 `ddm/capture_control.py`；主窗口保留原方法入口，继续持有会话、待开始任务、画质记录和退出流程。FFmpeg 执行仍在 `ddm/recording.py`，录制源解析及通知入口保留在主窗口。

开播自动缓存由 `streamer_defaults.py` 校验主播策略，`wall_replay.py` 根据主墙上的开播房间合并手动选择和主播策略。观看时长继承侧栏设置，即时回放继承录制设置，同时开启时两者使用即时回放时长。主播明确指定的时长优先，即时回放总开关仍控制保存权限。手动停止按房间保留至确认下播或识别到新的开播时间。内存模式由 `recording_memory.py` 复用播放器缓存，磁盘模式保留独立会话。关注列表和独立画中画不会单独触发主播缓存。

播放格的 REC / IR 共用入口由 `tile_state.py` 根据两项开关、上报的录制状态与缓存状态决定操作。`playback_controls.py` 绘制剪刀，并在主键上方居中显示菜单，底色沿用播放控制栏。`capture_control.py` 为剪刀和右键菜单选择现有内存缓存或录制分段。完整录制自动提供回放，单独关闭回放不停止录制。手动开启的磁盘缓存升级为录制后，结束录制时会封装完整文件并切回缓存。设置中的「关闭即时回放时自动保存」默认开启，独立于手动保存与退出清理。

B 站弹幕发送栏的表情和礼物按钮共用 `TileCtrl` 背景与交互高亮。`ddm/bili_interaction/emoticons.py` 中的 `EmoticonButton` 只绘制笑脸图标。视频透明底栏的按钮在常态、禁用和仅获焦时都透出底栏背景。

画面墙右键的格子类型、多个弹幕栏及来源绑定由 `ddm/pane_danmaku.py` 管理，关联跟随画面换位，并随布局与直播间组合保存。`ddm/pane_source_picker.py` 管理信号图标左侧的头像来源条、从右向左展开／收起、溢出滚动和缓存头像更新。

`ddm/danmaku_float_window.py` 提供弹幕浮窗和墙内收回按钮。`PaneDanmaku` 管理面板的移出和归位。直播画面右键可唤起已关联的面板，或打开无墙内格位的独立面板。接收由 `DanmakuLifecycle` 按房间共享。浮窗默认仅在关联直播格底栏发送弹幕。开启「浮窗弹幕发送栏」后，`FloatingPane` 按选中房间复用平台的输入控件工厂，在浮窗内独立保存草稿，视频底栏仍可输入。混合弹幕只向底栏选中的单个房间发送。关闭开关隐藏发送栏和目标头像，取消接收来源或收回浮窗时释放对应控件。Windows 的 Qt Quick 画面弹幕通过原生窗口层级保持在弹幕浮窗下方。

Windows 弹幕浮窗的边缘和右下角由 `ddm/danmaku_float_resize.py` 统一处理。每个窗口持有自己的手势和单次定时器，按 16 毫秒合并指针位置，松手立即应用最后的位置。Esc 恢复原始几何。浮窗本身负责暂停和恢复原生模糊，Qt 继续绘制透明背景。

`ddm/danmaku_float_mcp.py` 按画面格号查询和操作浮窗，复用 `PaneDanmaku` 的打开和收回流程。`ddm/danmaku_float_diagnostics.py` 在宿主 MCP 请求期间统计移动、三类缩放、绘制和主线程心跳。停止采集时撤销临时挂钩。详见[弹幕浮窗工具与测量范围](../../tools/host_mcp/README.md)。

弹幕设置选择「用于直播画面」后，可启用「关闭后保留直播格」。关闭浮窗时，原格已有直播便保留直播，开启该选项时空格也保留为直播格。

`ddm/settings_backdrop.py` 为设置窗口和弹幕浮窗设置 Windows 系统圆角。开启浮窗毛玻璃时，DWM 统一裁切底色、文字衬底和模糊层。拖动和缩放仅暂停模糊，系统圆角保持不变。无法启用系统圆角或原生模糊时，由 Qt 绘制半透明圆角。窗口区域和控件截图均无法验证桌面合成结果。需要在交互桌面上检查时，设置 `DDM_CHECK_FLOAT_COMPOSITION=1` 并运行 `selfcheck_pane_danmaku.py --native PaneDanmakuTests.test_float_glass_does_not_blur_the_background_outside_its_corners`，对比条纹底板上的角点和内部对比度。

预设和自定义网格中，`PaneDanmaku` 按主房间与多选的有效房间组成的集合合并相邻弹幕格。选择顺序和发送目标不参与比较。合并区域不能覆盖其他格子。编辑合并栏的接收来源时整组更新，`DanmakuLifecycle` 仅向显示的面板分发消息，并同步清理隐藏成员中失效的选择。自由布局仍按绘制的格子独立显示。

`PaneDanmaku` 按弹幕栏是否已关联主播应用画面拖放设置。交换位置沿用原播放格和来源绑定。主动将画面切换为弹幕时先检查录制状态，再停止并清空该格的直播间。普通布局和自由布局切回画面时显示空格。合并栏的换位和「切换为画面」只操作鼠标指向的一格，剩余弹幕格继续显示原消息。

弹幕连接共享、按需订阅及连接和 SC 快照线程的回收由 `ddm/danmaku_lifecycle.py` 管理。B 站每个房间使用独立的 Python 线程和 asyncio 循环。主窗口持有一个 `DanmakuEvents`，消息、状态和结束通知都携带原连接对象，界面按对象身份排除已有替代连接的旧事件。换房只请求停止，退出时等待未结束的线程。其他平台保留插件的信号及回收协议。

`ddm/bili_interaction/workers.py` 为普通弹幕发送和表情目录共用一个应用级线程池，最多并行四项。请求持有凭据快照和输入框的弱引用，界面线程检查取消状态、控件和上下文后接收结果。礼物和付费留言仍走原有请求流程。致命异常优先记录故障线程，界面无响应时由看门狗采集全线程栈。`qt_lifecycle` 按任务编号关联创建与运行记录，排查时不需要弹幕正文、房间号或凭据。

播放状态浮标（LIVE/时长/标题/加载提示/暂停图标）集中在 `ddm/playback_badges.py`，只依赖 Qt、主题与 `BadgeSurface`，不依赖播放器、Tile、WallGrid 或 Sidebar。Windows 上可见的原生 LIVE 人数、标题和时长浮标共用 `_TopBadge`，只通过 `BadgeSurface` 上传透明图层，避免在 Qt 窗口底图重复绘制。控件快照仍单独绘制。透明模式下 LIVE 和时长沿用控制栏底色，标题使用加深的 `VIDEO_TITLE_BACKING`。`PauseIndicator` 是静态透明图形，保留 Tile 原有状态驱动与鼠标穿透。`ddm/widgets.py` 兼容导出旧类名、尺寸常量与字体辅助入口；加载动画生命周期不变。顶部的第二行亲密度任务由 `ddm/bili_intimacy_bar.py` 绘制，沿用顶部控制层的显隐和原生叠层，不参与标题浮标布局；`ddm/bili_intimacy_service.py` 按当前可见的 B 站格在后台读取任务，`ddm/bili_intimacy.py` 负责非官方任务的解析、单请求点赞和错误映射。该行只在 B 站观看时长上报开启时启用，点赞仍由用户点击触发。

`ddm/settings_viewing.py` 负责「全部」模式的排序、切换方式与优先名单。`ddm/bili_medals.py` 在宿主后台调用 `ddm/bili_intimacy.py` 分页读取账号粉丝牌。后者优先按每页 50 条读取粉丝牌面板，合并特殊和普通列表，以主播 UID 去重并核对总数。面板数据不完整时丢弃本次结果，改从旧接口首页读取。登录、验证和限流错误不触发回退。名单与任务行先匹配 B 站主播 UID，缺少 UID 时兼容原房间号，明确的 UID 冲突不按房间号认领。悬停与优先名单共用正在进行的请求，换号、跨日和手动刷新时丢弃旧结果。设置进程仅接收已关注且持牌的房间 ID 和点亮状态，按请求标识匹配。浮窗按播放房间的持牌情况判断，只显示未完成的任务或未点亮提示，手动点亮入口保留。范围切换或说明换行时，常规页在下一次事件处理中重算选项高度，仅刷新「B 站直播」卡片，滚动范围随内容变化。`ddm/bili_viewing_queue.py` 保留上墙次序、当前轮基准和已轮过的房间，仅依据任务快照选出一个房间。`ddm/bili_viewing_playback.py` 在主线程采样播放状态，等待旧工作线程退出后再打开下一路，进房及心跳仍由 `ddm/bili_viewing.py` 负责。工作线程只累计成功回执并向播放协调器报告错误。协调器在 Qt 主线程处理防抖、退避、有效播放时间与无增长复查，任务服务按心跳、开播、侧栏手动刷新和跨日事件合并请求。队列与悬停任务行共用 `ddm/bili_intimacy_service.py` 的异步读取和缓存，账号或北京时间日期变化时丢弃旧结果。

多画面画中画由 `ddm/picture_in_picture.py` 管理全局入口、选流与独立小窗，WallGrid复用原播放格及共享弹幕层。说明见 `docs/features/picture-in-picture.md`，隔离回归为 `dev/selfcheck_picture_in_picture.py`。

矩形表面的连续圆角几何集中在 `ddm/corner_geometry.py`，无 QWidget、播放器或主题依赖；`ddm/continuous_corners.py` 读取原 QSS 的底色、描边、半径及状态并绘制表面，原控件继续处理文字、输入和布局。自绘图片与原生视频遮罩复用相同路径，系统窗口外框仍由 Windows 控制。

播放控制按钮及音量弹窗集中在 `ddm/playback_controls.py`，依赖 Qt、主题、动效和默认音量，不导入播放器或 `widgets`。`DanmakuSettingsButton` 按主题颜色绘制线条齿轮，避免 emoji 字体产生彩色图案。`ddm.ui` 按需从此模块提供原有按钮，`widgets` 保留旧类及绘制辅助函数的兼容导出；播放状态、格子信号连接与弹窗管理仍由原宿主负责，刷新动画仍以按钮为父对象。

省略标签与工具条图标按钮分别在 `ddm/ui/labels.py`、`ddm/ui/toolbar.py` 维护，`ddm.ui` 按需导入；`widgets` 在原定义位置兼容导出同一类，保留原 Qt 子类加载顺序，`_repolish` 从共享辅助模块兼容导出。基础控件不依赖画面墙、播放器或主窗口，Qt 父子归属与信号行为沿用原实现。

`ddm/widgets.py` 仅保留兼容导出，项目内部直接导入职责模块。弹幕/SC展示在 `ddm/danmaku_widgets.py`，账号行在 `ddm/account_widgets.py`，关注卡片/文件夹/列表在 `ddm/sidebar_item.py`、`sidebar_thumbnail.py`、`sidebar_folders.py`、`sidebar_list.py`，开播动画在 `live_alert.py`，`sidebar_cards.py` 仅作兼容导出，侧栏协调在 `ddm/sidebar_widgets.py`，单格播放UI在 `ddm/tile_widgets.py`，画面墙与分区几何在 `ddm/wall_widgets.py`，布局选择在 `ddm/layout_picker.py`；共有常量和绘制辅助在 `ddm/widget_support.py`。旧类、常量和辅助函数仍是同一对象。布局选择与格子到画面墙的类型判断按需导入，避免模块导入循环；Qt父子关系、信号和播放器/连接/账号的状态所有权沿用原实现。

侧栏的全局功能轨和关注管理入口位于 `ddm/sidebar_navigation.py`；插件入口的搜索、固定及受限尺寸面板由 `ddm/workspace_controls.py` 管理，复用原插件动作。爱心按钮切回或恢复关注栏时保留搜索词，焦点留在按钮上。Ctrl+F 仍由侧栏交互模块负责展开并聚焦搜索。关注排序、分组与拖放仍由原有组件负责。

画中画旁的画面墙全局设置由 `ddm/wall_quick_settings.py` 展示和协调，通过现有播放格及弹幕面板接口批量控制可见的上墙房间。正音量解除静音，批量开启弹幕浮窗时按房间补齐浮窗，并优先复用已有弹幕栏。`ddm/wall_quality.py` 按所选分辨率生成各房间的降序画质档位，`StreamPlayback` 在当前取流失败后尝试较低档位，拿到合适的流后才替换播放。

网页登录由 `ddm/account_browser.py` 管理本应用的浏览器进程和回环连接，`ddm/browser_account_worker.py` 处理取消、身份确认与关注读取，`ddm/browser_account_dialog.py` 负责交互和会话接线。平台接口解析留在独立插件，OAuth 仍由原模块负责。

YouTube 勾选「记住登录」时，`ddm/youtube_browser.py` 管理专用目录、互斥锁和登录跳转识别。`ddm/account_store.py` 将目录名与账号、Cookie 一起加密保存。浏览器自行管理目录内的网站数据。用户主动确认账号或读取订阅时才无窗口复用，校验同一账号后更新记录。退出、切换到 OAuth 或成功改为本次登录时清理旧目录。其他平台仍用临时目录。所有浏览器进程在本次操作结束或取消后释放，不读取日常浏览器资料。

`plugin_replacements.py`负责组合包向独立平台包的声明迁移、设置继承与装载优先级；`plugin_types.PluginContext`只暴露平台是否已接管的查询。平台协议、缓存与互动请求仍属于插件，不在迁移层复制。

缓存清理：`cache_cleanup.py`仅管理固定额外缓存、HTTP请求标记及可删除的历史本体日志；`cache_cleanup_ui.py`管理后台统计和选择反馈。图片与插件目录复用`image_cache`跨进程代次；网页登录资料归原profile，`web_login`在懒入口调用Qt HTTP清理并等待完成再导航，账号和Cookie不进入清理职责。

竖屏关注栏：`sidebar_portrait.py`借用Sidebar已有控件与信号并在横屏归还；`sidebar_orientation.py`保留方向协调与旧委托。播放格、媒体和布局预设继续由原宿主持有。设置分列由`settings_layout`按窗口方向、宽度、字号及同一份用户偏好决定；诊断页面只持有表单与状态，实际收集仍由独立`DiagnosticExport`后端执行。

## 相关文档

- [架构文档索引](README.md)
- [仓库文件分类清单](../repository-map.md)
- [开发文档规范](../standards/documentation.md)
- [验证指南](../development/testing.md)
- [插件接口](../plugins.md)
