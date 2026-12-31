# 专项检查分类索引

按功能列出 Git 已跟踪的全部 `selfcheck_*.py` 与 `check_*.py`，不收录本机未跟踪脚本。
表中的套件名对应 [suites.json](suites.json)；执行条件与命令见[验证指南](../../docs/development/testing.md)。

Windows 原生弹幕限帧检查和发布构建使用 MSVC 2022 x64 与 Qt 6.11.2 对应 SDK。将 `DDM_QT_SDK` 指向含 `include/QtCore` 和 `lib/Qt6Core.lib` 的目录（默认 `work/qtbase-6.11.2`），运行 `dev\build_danmaku_pacing.cmd`。源码运行缺少组件时使用 Qt 垂直同步，驱动禁用垂直同步时需此组件限帧。发布构建自动编译组件，运行端无需 SDK。

已核对隔离条件的脚本才进入批量套件。标记“单项执行前核对”的历史脚本保留其用途，执行前需确认配置读取、网络、图形后端、媒体与发布包依赖，不推断其适合自动运行。

新增检查应更新此索引；仓库检查会核对它与 Git 索引一致。

## 当前回归与历史诊断

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_playback_account_ui](../selfcheck_playback_account_ui.py) | `offline`；隔离平台状态、账号切换、等待取消、侧栏退出以及已安装插件入口 |

本轮设置与竖屏专项均使用临时数据，不连接直播或读取账号：

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_settings_card_layout](../selfcheck_settings_card_layout.py) | `offline`；10项，自动/单列/双列、主窗口方向/宽设置壳、本地工厂/真实工作进程/嵌入上下文、仅高度变化、窗口重挂、旧设置兼容与保存热应用 |
| [selfcheck_portrait_ui](../selfcheck_portrait_ui.py) | `offline`；9项，搜索行收起入口/文件夹横向像素与横屏恢复、外置展开收起/清空、右侧布局/画中画、相邻命中不重叠、深浅色入口/横屏选中底色/菜单去重、分组顶部工具条/独立关注操作行、360至1000宽度/大字号、横向关注条、筛选/多选/收起、功能中心同步和横竖往返控件身份 |
| [selfcheck_diagnostic_settings_layout](../selfcheck_diagnostic_settings_layout.py) | `offline`；宽窄/大小字号/主题布局、固定操作、局部滚轮、原导出字段及转储隐私默认值 |
| [selfcheck_extra_cache](../selfcheck_extra_cache.py) | `offline`；临时目录六类统计清理、迟到写入、HTTP请求与导航等待、日志占用和路径链接保护 |

Windows x64 检查进程的原生栈记录由 `build_native_crash.cmd` 编译 `native_crash.cpp`；
`bootstrap.py` 通过 `ddm/check_diagnostics.py` 自动发现 `work/check-native-crash.dll`，
`DDM_CHECK_NATIVE_STACK_DLL` 可显式指定。仓库模式默认关闭，`DDM_CHECK_NATIVE_CAPTURE=0` 可关闭默认采集。
每个检查及其设置子进程记录 PID、父进程、用例名、Python 异常位置和脚本／Qt关闭阶段；复用正式原生采集器记录致命异常。
默认只有文本，`DDM_CHECK_MINIDUMP=1` 才在隔离测试中保存转储；不记录其他命令参数、locals或异常正文。
证据在 runner 日志目录内，直接 bootstrap 默认写 `work/checks/native-evidence/`，子进程继承同一目录。
仅检查进程禁用 Windows 系统故障对话框以自动收尾；保留异常和非零退出码，不重试、不改 GC 或断言。
`selfcheck_check_runner` 以受控子进程验证访问地址、PID、阶段和原始退出码；这些用例验证采集机制，不是 Qt 故障复现。

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_development_hang](../selfcheck_development_hang.py) | `offline`；本机开发入口的外部看门狗、只采调用栈、目标进程退出后结束；不作为真实卡死定位证据 |
| [selfcheck_responsiveness](../selfcheck_responsiveness.py) | `regression` / `offline` |
| [selfcheck_diagnostic_session](../selfcheck_diagnostic_session.py) | `offline`；隔离进程验证未决专项启动、手动现场标记、列表快照与消息隐私，不替代真实故障复现 |
| [selfcheck_sidebar_diagnostics](../selfcheck_sidebar_diagnostics.py) | `offline`；模型对照、旧动画目标、拖放恢复、原生窗口只读、环形与记录大小上限、隐私；Windows单项原生后端补查现有HWND，不作为真实故障复现 |
| [selfcheck_main_window_drag](../selfcheck_main_window_drag.py) | Windows 双屏隔离桌面手动专项，需 FFmpeg 和 `DDM_MCP_PYTHON`。默认普通窗口，`--maximized` 验证最大化起步和中断恢复，`--overlay` 添加本地测试弹幕。仅测两路本地播放与 MCP 路径，不代表真实拖动帧率。 |
| [selfcheck_host_mcp](../selfcheck_host_mcp.py) | `offline`；隔离窗口验证本体管道、手动布局计时及画面操作，设置 `DDM_MCP_PYTHON` 时附加 stdio 端到端检查 |
| [selfcheck_release_startup_mcp](../selfcheck_release_startup_mcp.py) | `offline`；验证发布版采样目录、隔离数据、日志阶段及异常窗口识别 |
| [selfcheck_on_demand_diagnostics](../selfcheck_on_demand_diagnostics.py) | `offline`；空闲不采集、即时错位快照、一次拖放/取消/超时后的清理、请求校验、Windows .NET/Qt 管道通信与诊断包内容；仅隔离夹具，不作为真实故障复现 |

- 登记套件包含 `repository`、`smoke`、`regression`、`offline`、`native`、`live`。普通功能 PR 运行核心 smoke 和相关专项，发布前完整离屏回归使用 regression。相同模式下合并执行会自动去重。

- 画中画生命周期与选择器涉及真实 HWND 和原生子窗口销毁，归入 native；CI 在 Windows 后端独立执行，避免在 offscreen 后端误触发已知销毁异常。
- 待复核／历史诊断：下表标记“单项执行前核对”的脚本。这个标记表示尚未批准批量执行，不代表已废弃；再次使用前核对当前断言和隔离条件，通过后再纳入套件。
- 文件继续保留现有位置；分类依据套件元数据和本索引，不通过移动脚本改变导入路径。

## 主题、资源与动效

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_appearance](../selfcheck_appearance.py) | 单项执行前核对 |
| [selfcheck_appearance_options](../selfcheck_appearance_options.py) | `regression`；主题色/字体/字号与布局保存重开、大字号与默认按钮、实时毛玻璃alpha/纯色回退、分段焦点/中断/键盘/减少动画、图库目录与遮罩、横图cover裁切／默认与导入同网格／真实临时文件导入和拖放契约、滚轮路由、静默重载的开关绘制及安静保存标题栏 |
| [selfcheck_appearance_design](../selfcheck_appearance_design.py) | `repository` |
| [selfcheck_appearance_playback](../selfcheck_appearance_playback.py) | 单项执行前核对 |
| [selfcheck_badge_memory](../selfcheck_badge_memory.py) | `native` |
| [selfcheck_brand_assets](../selfcheck_brand_assets.py) | `offline` |
| [selfcheck_button_feedback](../selfcheck_button_feedback.py) | `offline` |
| [selfcheck_button_focus](../selfcheck_button_focus.py) | `offline` |
| [selfcheck_completion_motion](../selfcheck_completion_motion.py) | 单项执行前核对 |
| [selfcheck_control_dpi](../selfcheck_control_dpi.py) | 单项执行前核对 |
| [selfcheck_control_edges](../selfcheck_control_edges.py) | 单项执行前核对 |
| [selfcheck_control_physical_edges](../selfcheck_control_physical_edges.py) | 单项执行前核对 |
| [selfcheck_light_refinements](../selfcheck_light_refinements.py) | 单项执行前核对 |
| [selfcheck_menu_motion](../selfcheck_menu_motion.py) | 单项执行前核对 |
| [selfcheck_native_control_hit](../selfcheck_native_control_hit.py) | Windows 屏外单项；可传本地视频，检查 libmpv 起播／重载、全屏往返后的原生命中和按钮信号；固定测试悬停状态，不移动系统鼠标 |
| [selfcheck_sidebar_text_theme](../selfcheck_sidebar_text_theme.py) | `offline` |
| [selfcheck_skins](../selfcheck_skins.py) | 单项执行前核对 |
| [selfcheck_wall_border](../selfcheck_wall_border.py) | `regression` / `offline`；单一拖动状态、预览与提交、取消/换布局/隐藏清理、父对象销毁和旧入口兼容；合成格子、无媒体/账号/外网 |
| [selfcheck_dialog_modules](../selfcheck_dialog_modules.py) | `regression` / `offline`；独立设置页/房间对话框模块、旧导出及共享快捷键身份、Qt类加载顺序、编解码/插件页旧工厂；离屏，无账号/媒体/网络/工作进程 |
| [selfcheck_sidebar_presentation](../selfcheck_sidebar_presentation.py) | `regression` / `offline`；账号菜单工厂/平台绑定/延迟与销毁、动作路由、横竖父对象往返、滚动/密度、收起提交/异常收尾及Qt销毁；隐藏真实控件、假账号，无浏览器/媒体/外网/系统鼠标 |
| [selfcheck_sidebar_order](../selfcheck_sidebar_order.py) | `regression` / `offline`；多选/过滤/批量删除、整组移动/置顶/文件夹边界、常看缓存、菜单Qt归属及刷新顺序；隐藏合成控件、临时数据，无账号/媒体/外网 |
| [selfcheck_folder_stress](../selfcheck_folder_stress.py) | 独立 `run.cmd --check-folder-stress`；真实Qt合成规模报告、屏外封面恢复及真实bulk采集路由；不设耗时通过阈值，不进入默认smoke |
| [selfcheck_sidebar_folder_control](../selfcheck_sidebar_folder_control.py) | `regression` / `offline`；一键展开/折叠、单次刷新/保存、直播中/搜索过滤、智能副本、按钮、拖拽恢复、快照；两种收起模式/当前会话恢复、图标过滤、隐藏头像延后补同步；文件夹/筛选状态唯一归属、默认切换/移动/搜索、旧工厂、智能副本、标题拖动与Qt销毁；隐藏真实控件、临时数据，无账号/网络/播放器 |
| [selfcheck_functional_modules](../selfcheck_functional_modules.py) | `regression` / `offline`；职责模块的独立依赖、唯一宿主、工厂及Qt生命周期，逐用例进程、临时数据，无真实媒体/账号 |
| [selfcheck_widget_modules](../selfcheck_widget_modules.py) | `regression` / `offline`；独立职责模块导入、主窗口不依赖兼容入口、旧类与常量身份、完整Qt子类加载顺序；文件夹独立导入、共享卡片数据/操作、预览计时器隐藏及销毁清理；隐藏合成控件，无账号或媒体 |
| [selfcheck_widget_lifetime](../selfcheck_widget_lifetime.py) | `regression` / `offline`；真实 Qt 菜单进退、操作与异常收尾、背景主题槽销毁回收；离屏，无媒体／账号／外网；面板删除后跳过排队滚动恢复，避免访问已删除文本控件 |
| [selfcheck_smooth_edges](../selfcheck_smooth_edges.py) | `native` |
| [selfcheck_theme_latency](../selfcheck_theme_latency.py) | `offline` |
| [selfcheck_theme_native_reveal](../selfcheck_theme_native_reveal.py) | Windows屏幕外单项；默认检查原生裁剪和软件回退，`--render-thread` 检查圆形shader、视频透明孔、GUI暂停时继续渲染、反向切换及移动取消；不移动鼠标或激活窗口，不作为真实直播性能证据 |
| [selfcheck_theme_palette](../selfcheck_theme_palette.py) | 单项执行前核对 |
| [selfcheck_theme_wave](../selfcheck_theme_wave.py) | 单项执行前核对 |
| [selfcheck_ui_motion](../selfcheck_ui_motion.py) | 单项执行前核对 |
| [selfcheck_control_library](../selfcheck_control_library.py) | 根目录 `run.cmd --check-motion-lab`，两种主题下的原生控件、样例销毁、动效跳转与草稿保留 |
| [selfcheck_motion_lab](../selfcheck_motion_lab.py) | 根目录 `run.cmd --check-motion-lab`，37 个场景、A/B、临时预设与开发版启用隔离 |
| [selfcheck_settings_transition](../selfcheck_settings_transition.py) | 单项执行；设置动画快照、打断与录制页滚动，使用合成数据 |

## 仓库、启动与文档

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_check_runner](../selfcheck_check_runner.py) | `repository` |
| [selfcheck_customization_plan](../selfcheck_customization_plan.py) | `repository` |
| [selfcheck_documents](../selfcheck_documents.py) | `repository`；文档元信息、索引可达、相对链接与锚点、发布索引；只读 Git 跟踪的 Markdown |
| [selfcheck_launch_scripts](../selfcheck_launch_scripts.py) | 单项执行前核对 |
| [selfcheck_feature_mark_release](../selfcheck_feature_mark_release.py) | `repository`；用临时清单与说明检查发布前的功能标记核对规则 |
| [selfcheck_project_workflow](../selfcheck_project_workflow.py) | `repository` |
| [selfcheck_qt_log](../selfcheck_qt_log.py) | `offline`，使用临时日志目录验证字体库 info 和 Windows 平台字体 warning 的原生过滤，以及其他 warning、critical 和 fatal 的记录 |
| [selfcheck_logging](../selfcheck_logging.py) | `offline`；临时日志、脱敏、轮转失败与并发 stderr 锁顺序、启动失败与线程异常；根 `run.cmd --check-qt-log` 包含此项 |
| [selfcheck_readme](../selfcheck_readme.py) | `repository` |
| [selfcheck_repository_files](../selfcheck_repository_files.py) | `repository` |
| [selfcheck_repository_map](../selfcheck_repository_map.py) | `repository` |
| [selfcheck_startup](../selfcheck_startup.py) | 单项执行前核对 |
| [selfcheck_startup_danmaku](../selfcheck_startup_danmaku.py) | 单项执行前核对 |
| [selfcheck_startup_requests](../selfcheck_startup_requests.py) | 单项执行前核对 |
| [selfcheck_startup_wmi](../selfcheck_startup_wmi.py) | 单项执行前核对 |
| [selfcheck_watchdog](../selfcheck_watchdog.py) | 单项执行前核对 |

## 侧栏、控件与其他交互

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_tile_screenshot](../selfcheck_tile_screenshot.py) | `run.cmd --check-tile-screenshot`；指定直播格、快捷键与输入焦点、常规页开关、仅复制和同时保存、独立失败提示、Windows 原生 PNG 像素核对。原生测试使用剪贴板替身，离屏模式另测 Qt 剪贴板读回 |
| [selfcheck_picture_in_picture](../selfcheck_picture_in_picture.py) | `native`；临时房间、1～16路布局边界、六路单主布局与横竖比例、主画面选择／预览／取消／保存、整窗实时合成／Windows原生拖动接管及Esc取消／源视频窗口保持静止、悬浮控件暂停同步／松手最终位置、拖动换位与缓冲缩放、缩放置顶、原音量／静音继承、分路面板与监控室同步、头像单行紧凑布局／后加载头像更新、深浅主题透明度／圆角、共用喇叭与滚轮行为对照／快捷键及退出恢复；Windows原生单项 `--native` 另验证仅关闭与返回监控室的最小化／托盘状态、本地横竖 MP4 的核心／HWND／进度、DWM 实时合成缩放及弹幕、醒目留言归属；`--live-resize` 可见连续帧取证，`--audio-preview` 输出隔离音量面板截图 |
| [selfcheck_pip_picker](../selfcheck_pip_picker.py) | `native`；独立进程覆盖入墙优先、自定义弹幕格排除/下方回选/旧索引拒绝/再次管理、四视频＋两弹幕预览/来源/文档/消息路由/恢复、文件夹分块及智能归属／副本、上下重复入口鼠标／键盘勾选同步与单份组合、墙外选择与清理、80候选头像网格、中文／全拼／首字母／多词及文件夹搜索与关注栏对照、靓号搜索及刷新/保存恢复、搜索重排与选择保持、预览拖动／取消；复用隔离主窗口 fixture，不与其他主窗口测试共用进程 |


| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_room_add_inline](../selfcheck_room_add_inline.py) | `offline`；原位添加、自动多行、横竖切换、画面墙几何保持、失败保留、文件夹／导入与关闭；临时数据和查询替身 |
| [selfcheck_room_add_entry](../selfcheck_room_add_entry.py) | `offline`；多行验证、去重、收起侧栏入口、空格按钮／右键、指定空位与后台队列，使用临时数据和查询替身 |
| [selfcheck_add_room_folder](../selfcheck_add_room_folder.py) | 离屏合成数据；添加归类、并发失败提示、网络错误分类与诊断脱敏 |
| [selfcheck_mobile_share](../selfcheck_mobile_share.py) | `offline`；手机中文分享、短链及 B 站主页 UID→房间号、未开播／未开通、无凭据查询、后台响应及并发错误／文件夹回填，无账号和外网 |
| [selfcheck_add_room_hints](../selfcheck_add_room_hints.py) | 单项执行前核对；多次主窗口构造有 Qt 类型异常记录，不作为本次主页识别通过的依据 |
| [selfcheck_alt_tab_orientation](../selfcheck_alt_tab_orientation.py) | Windows 原生单项；空配置、禁用插件装载，最大化跟随屏幕，还原保留最大化前的窗口方向 |
| [selfcheck_bili_2k_live](../selfcheck_bili_2k_live.py) | 单项执行前核对 |
| [selfcheck_bili_builtin_recent](../selfcheck_bili_builtin_recent.py) | `regression` / `offline`，用合成目录和替身发送验证内置表情最近使用 |
| [selfcheck_bili_plugin_boundary](../selfcheck_bili_plugin_boundary.py) | `regression` / `offline`；含默认小表情紧凑网格、窄屏重排及普通表情包拖动排序 |
| [selfcheck_bili_cookies](../selfcheck_bili_cookies.py) | `offline` |
| [selfcheck_cover_cache](../selfcheck_cover_cache.py) | 单项执行前核对 |
| [selfcheck_drag_scroll](../selfcheck_drag_scroll.py) | 单项执行前核对 |
| [selfcheck_drag_wheel](../selfcheck_drag_wheel.py) | `native`；合成视频与 60 次应用内拖放，报告 UI 心跳与抓起耗时；`--physical` 需交互桌面 |
| [selfcheck_drag_lifecycle](../selfcheck_drag_lifecycle.py) | `regression` / `offline`；首次快照准备在显示后完成、拖动中不补做；按视觉帧合并拖影、静止不重复移动、落点合并及拖放/取消恢复；另覆盖关注栏独立位移时钟、Qt共享时钟停走注入、连续反向收展和隐藏／删除清理 |
| [selfcheck_sidebar_hit_test](../selfcheck_sidebar_hit_test.py) | `regression` / `offline`；命中后端回退、透明遮挡、外部窗口、子控件与混合DPI坐标；CI另在Windows原生后端验证可见拖影下命中，不移动系统鼠标或激活测试窗口 |
| [selfcheck_drag_diagnostics](../selfcheck_drag_diagnostics.py) | `native`；合成拖放、COM 变化、阶段耗时、左键状态与模拟主线程停顿，不执行真实 OLE 拖动；根 `run.cmd --check-sidebar-drag` 另以离屏/隔离后端验证每次拖动的有界耗时汇总 |
| [selfcheck_pending_room_follow](../selfcheck_pending_room_follow.py) | 离屏单项，用模拟平台和临时数据验证待识别房间的关注及刷新 |
| [selfcheck_room_placement](../selfcheck_room_placement.py) | `regression` / `offline`；纯 Python 替身检查房间分配、换格、音频位置归属和启动去重，不导入 UI 或播放器 |
| [selfcheck_room_placement_native](../selfcheck_room_placement_native.py) | `native`；屏外合成窗口、双路本地视频，检查换格时 libmpv/HWND 保留、进度连续、位置音频和退出释放，无账号或外网 |
| [selfcheck_duplicate_tile_controls](../selfcheck_duplicate_tile_controls.py) | 单项执行前核对 |
| [selfcheck_encoders](../selfcheck_encoders.py) | 单项执行前核对 |
| [selfcheck_folder_blank_menu](../selfcheck_folder_blank_menu.py) | `offline` |
| [selfcheck_folder_card_drag](../selfcheck_folder_card_drag.py) | `offline` |
| [selfcheck_folder_card_size](../selfcheck_folder_card_size.py) | `offline` |
| [selfcheck_folder_drag](../selfcheck_folder_drag.py) | `offline` |
| [selfcheck_folder_icons](../selfcheck_folder_icons.py) | 单项执行前核对 |
| [selfcheck_general_settings](../selfcheck_general_settings.py) | `smoke` / `regression` / `offline` |
| [selfcheck_settings_performance](../selfcheck_settings_performance.py) | `offline`；设置采集契约、测量缓存及追加布局回归，使用临时配置，不作为真实性能测量 |
| [selfcheck_settings_autosave](../selfcheck_settings_autosave.py) | `regression` / `offline`；默认和临时数据，回放倍速档位校验与保存／自动保存合并／滑块松手／回执与待保存关闭／失败重试及撤回旧值／插件有效组、真实主窗口应用且不重启、独立进程回执及显式迁移隔离；不读取真实账号、不联网 |
| [selfcheck_settings_navigation](../selfcheck_settings_navigation.py) | `regression` / `offline`；分组／拼音搜索、按钮收展、鼠标停留不自动变化、图标栏切页及编辑保持、键盘触发、过渡中断、隐藏重开与销毁；隔离窗口和鼠标位置输入，不读取账号 |
| [selfcheck_settings_layout](../selfcheck_settings_layout.py) | `regression` / `offline`；宽屏双列、窄屏纵排与滚动、常规页步进框统一宽度／不同宽度右对齐／选区清理、设置滑条160px和加粗数值、旧插件入框保留对齐／禁用边界／编解码独立卡片／下拉弹层几何稳定／独立卡高／保存取消和重置／旧 Show 插件注入、延后追加与嵌套布局入框及身份保持、无边框顶部搜索／关闭取消语义、Windows 原生系统材质和标题栏样式、SC 同卡片归组／曲线预览及宽窄排列与重建保值、菜单缩略图及已发布插件插入点；离屏且不保存配置 |
| [selfcheck_shortcut_settings](../selfcheck_shortcut_settings.py) | `offline`；快捷键页紧凑同行、中文/拼音/当前按键检索、禁用空值/键盘录入/鼠标组合、单项组全重置、自动保存及窄屏大字号；逐用例隔离Qt进程，不操作实际全局快捷键 |
| [selfcheck_ui_polish](../selfcheck_ui_polish.py) | `regression` / `offline`；角标透明边缘、底栏背景、历史按钮、控制点缩放曲线和菜单缩略图排序；Windows 原生 alpha 子项单独执行 |
| [selfcheck_card_drop](../selfcheck_card_drop.py) | `regression` / `offline`；原缓冲标识保持、短前奏限时与首帧立即清理、透明小窗口、墙内可见卡片抓取／取消／换格、元数据备用卡片、连续拖入、销毁、系统关闭动画及中性圆角来源图标；bootstrap 加 `--native` 用本地视频核对抓取期间进度、libmpv/HWND 保持；不读取账号、不移动系统鼠标 |
| [selfcheck_audio_normalization](../selfcheck_audio_normalization.py) | `regression` / `offline`；压低／保持／恢复时间、静音保持、参数边界、左右参数／曲线布局、下拉预设／拖动／关闭均衡时编辑与自动保存／重置、播放器暂停与退出生命周期；不读取账号、不联网 |
| [selfcheck_startup_windows](../selfcheck_startup_windows.py) | `regression` / `offline`；隔离配置与空插件，含 318 个关注和 16 个占位格子的固定启动场景（`StartupWindowsTests.test_startup_318_follows_16_tiles`），核对分段日志、首帧和房间对应关系，检查构建期间无独立小窗口和 HWND、底栏过滤范围、首次最大化、普通/最大化状态关闭落盘再开及普通还原尺寸、无效几何默认、横竖屏和隐藏重开；未开播格子初始化不重入窗口绘制，下一轮事件仍清空画面/状态（默认及1.5倍原生后端复查）；原生专项在实际绘制帧检查 Qt 与 Win32 客户区尺寸及完整画面墙，不作为真实冷启动耗时依据 |
| [selfcheck_menu_drag](../selfcheck_menu_drag.py) | `offline`；菜单拖影、共享行让位、松手提交、取消不保存、相同落点不重启动画与系统动画关闭；合成控件，不做真实性能结论 |
| [selfcheck_system_tray](../selfcheck_system_tray.py) | `regression` / `offline`；托盘选项清洗/排序/显隐及动作复用、布局示意采集/绘制、最小化前快照保留与点击恢复、托盘画中画选中路恢复/关闭重暂停、托盘设置保存／重置、默认停止观看取流、恢复与手动暂停保留、录制保护、首次关闭选择及记忆、退出；隔离配置、无真实账号或鼠标操作 |
| [selfcheck_settings_control](../selfcheck_settings_control.py) | `regression` / `offline`；设置协调导入、旧对话框工厂、普通/独立入口、真实Qt信号、宿主页/更新页复用、保存取消异常清理、状态与应用顺序、SC预览；隔离替身、无窗口/进程/账号/网络 |
| [selfcheck_settings_process](../selfcheck_settings_process.py) | 单项执行；保存取消与主线程隔离；windows 下 `--native-zorder` 检查屏幕外独立设置窗口归属、遮挡及重开，不移动光标或激活窗口；`--embedded-native` 检查屏幕外跨页 HWND/DPI；`--footer-native` 检查首次进入插件、切页返回和同进程关闭重开时原生内容完整位于分配区域、取消／保存不被覆盖，等待实际嵌入完成、检查分层子窗口透明底板及清晰文字；`--coordinates-native` 使用可见、不抢焦点的临时原生窗口，检查首次显示、重绘、移动缩放、外观／录制／插件／软件更新切换与同进程重开；本机有非零坐标且启用缩放的副屏时也在副屏运行，不读取真实配置、不移动光标；`--cross-screen-native` 在双屏间往返移动同一隔离窗口，检查缩放、重绘边界、原生句柄和软件更新页滚轮；可由环境变量 `QT_SCREEN_SCALE_FACTORS` 覆盖测试进程的 Qt 缩放；`--restart-native` 检查安装/删除后的真实退出、隔离重启与无残留设置进程；`--native-focus` 会显示测试窗口并临时移动光标，须单独授权 |
| [selfcheck_settings_occlusion](../selfcheck_settings_occlusion.py) | `native`；真实独立设置 HWND 与顶层 Quick 窗口，检查句柄交付前的显示屏障、反复抬升后的原生前后顺序、滞后设置矩形不留裁剪空洞、排序失败的原生裁剪回退、表面重建／呈现窗口切换，以及打开、移动、缩放、隐藏、最小化、重开、取消／退出／异常结束后的恢复；屏幕外窗口，不移动光标或激活窗口 |
| [selfcheck_single_instance](../selfcheck_single_instance.py) | `regression` / `offline`；隔离锁目录和真实子进程，检查重复／并发启动、启动中唤回、异常退出恢复、重启释放，以及第二实例在加载配置前退出 |
| [check_settings_process_playback](../check_settings_process_playback.py) | 单项执行；需本机插件源码、双路合成媒体、libmpv、FFmpeg 和音频设备 |
| [selfcheck_hls_proxy](../selfcheck_hls_proxy.py) | `offline`；仅本机 HTTP，清单/分片转发、连接复用、非阻塞停止与资源回收，无账号或外网 |
| [selfcheck_live_alert](../selfcheck_live_alert.py) | 单项执行前核对 |
| [selfcheck_live_alert_sort](../selfcheck_live_alert_sort.py) | 单项执行前核对 |
| [selfcheck_localization](../selfcheck_localization.py) | 单项执行前核对 |
| [selfcheck_main_notices](../selfcheck_main_notices.py) | `regression` / `offline`；包含开播提醒满墙后的目标选择、替换、取消、空格优先与去重，以及多选删除关注后的房间状态和无新窗口回归；共享主窗口夹具使用空临时插件目录，不扫描本机安装清单；每个完整窗口用例独立Qt进程 |
| [selfcheck_notification_center](../selfcheck_notification_center.py) | `smoke` / `regression` / `offline` |
| [selfcheck_offline_badges](../selfcheck_offline_badges.py) | 单项执行前核对 |
| [selfcheck_orientation_work](../selfcheck_orientation_work.py) | 单项执行前核对 |
| [selfcheck_overseas_playback_live](../selfcheck_overseas_playback_live.py) | 单项执行前核对 |
| [selfcheck_overseas_stability](../selfcheck_overseas_stability.py) | 单项执行前核对 |
| [selfcheck_poller_lifecycle](../selfcheck_poller_lifecycle.py) | `offline`；复用两类 QThread、换房、延迟完成信号和退出，无账号或外网。可追加 `-- --rounds 10000` 进行压力检查（需 psutil） |
| [selfcheck_resolve_retry](../selfcheck_resolve_retry.py) | `offline`；取流失败、恢复、下播、清格和隐藏后的重连清理，使用替身和空插件 |
| [selfcheck_search](../selfcheck_search.py) | 单项执行前核对 |
| [selfcheck_settings_status](../selfcheck_settings_status.py) | 单项执行前核对 |
| [selfcheck_sidebar_avatar](../selfcheck_sidebar_avatar.py) | 单项执行前核对 |
| [selfcheck_sidebar_collapse](../selfcheck_sidebar_collapse.py) | 独立 Sidebar；检查封面挂起/重裁及同步切换，可离屏执行 |
| [selfcheck_workspace_controls](../selfcheck_workspace_controls.py) | `offline`；独立功能轨、24 插件不挤压卡片、搜索/不限数量固定/滚轮与持久化、原动作与卸载、收起/竖屏往返、关注筛选/密度、菜单与插件商店；离屏无账号或网络 |
| [selfcheck_continuous_corners](../selfcheck_continuous_corners.py) | `offline`；连续曲线边界、圆形/胶囊保留、输入编辑、样式状态与调色板切换、菜单和复选操作、开关自身绘制不被复选指示器叠画；仅隔离功能／绘制回归 |
| [selfcheck_workspace_pages](../selfcheck_workspace_pages.py) | `offline`；嵌入页替换/返回、互斥切换、宿主隐藏/恢复和插件卸载；无账号或媒体 |
| [selfcheck_sidebar_performance](../selfcheck_sidebar_performance.py) | `native`；60 张合成封面、完整布局切换与屏外封面恢复；`--players` 使用 FFmpeg 生成本地视频，`--background` 置于屏幕外且不激活；耗时仅作功能检查记录 |
| [selfcheck_startup_scroll_diagnostics](../selfcheck_startup_scroll_diagnostics.py) | `regression` / `offline`；实际离屏滚轮事件保持投递、每次滚动定长汇总、视频窗口/核心初始化阶段分开计时且排除后台线程；启动12秒内记录Qt慢事件与总量，并识别子控件慢绘制而不重复累计窗口耗时；保留返回/异常，以独立进程验证真实notify；仅验证采集机制 |
| [selfcheck_smart_folder_sources](../selfcheck_smart_folder_sources.py) | 单项执行前核对 |
| [selfcheck_smart_folders](../selfcheck_smart_folders.py) | 单项执行前核对 |
| [selfcheck_sort_manager](../selfcheck_sort_manager.py) | `offline` |
| [selfcheck_frequent_sort](../selfcheck_frequent_sort.py) | `regression` / `offline`；主动观看计分、快照刷新、文件夹与持久化 |
| [selfcheck_tile_bottom_order](../selfcheck_tile_bottom_order.py) | `offline` |
| [selfcheck_tile_overlay](../selfcheck_tile_overlay.py) | 单项执行前核对 |
| [selfcheck_tile_ui](../selfcheck_tile_ui.py) | 单项执行前核对 |
| [selfcheck_user_notice](../selfcheck_user_notice.py) | `offline`；首次须知默认尺寸、确认、关闭和启动接线 |
| [selfcheck_official_announcement](../selfcheck_official_announcement.py) | `offline`；环回 HTTP 验证单次查询、公告去重和详情 |
| [selfcheck_wall_card_replacement](../selfcheck_wall_card_replacement.py) | 单项执行前核对 |

## 布局、窗口与全屏

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_stream_info](../selfcheck_stream_info.py) | `offline`；合成播放器属性、格子右键入口、单位换算、逐格刷新及窗口清理；根入口 `run.cmd --check-stream-info` 另含 Windows 原生独立全屏窗口归属回归，不连接直播或读取账号 |
| [selfcheck_notice_close](../selfcheck_notice_close.py) | `run.cmd --check-notice-close`；Windows 原生／离屏通知关闭、动画停走时两类通知独立收尾、重开取消旧收尾、删除幂等、自动超时及两类通知只读采集上限；合成通知，不替代久用或负载故障复现 |
| [selfcheck_danmaku_motion_diagnostics](../selfcheck_danmaku_motion_diagnostics.py) | 原生单项；隔离 Quick 层数值采集上限、隐藏恢复、控件保留；不接入渲染线程、不读取消息，不替代真实回退复现 |
| [check_live_restore](../check_live_restore.py) | `live` |
| [selfcheck_corner_drag_updates](../selfcheck_corner_drag_updates.py) | 单项执行前核对 |
| [selfcheck_corner_resize](../selfcheck_corner_resize.py) | 单项执行前核对 |
| [selfcheck_corner_resize_live](../selfcheck_corner_resize_live.py) | 本地六路 libmpv 单项；需 FFmpeg，检查拖动／换位／全部预设与播放器、媒体及 HWND 保持；默认离屏，Windows 屏外运行见验证指南；`--native` 会激活窗口并采样屏幕，需单独人工执行 |
| [selfcheck_corner_small_resize](../selfcheck_corner_small_resize.py) | 单项执行前核对 |
| [selfcheck_corner_state](../selfcheck_corner_state.py) | 单项执行前核对 |
| [selfcheck_feedback_layout](../selfcheck_feedback_layout.py) | 单项执行前核对 |
| [selfcheck_fullscreen_audio](../selfcheck_fullscreen_audio.py) | 单项执行前核对 |
| [selfcheck_fullscreen_capture](../selfcheck_fullscreen_capture.py) | 离屏单项；几何事件上限与过滤器回收、采集边界、异步观察者清理、返回／异常及嵌套退出；无账号／外网，不是实际性能证据 |
| [selfcheck_fullscreen_volume](../selfcheck_fullscreen_volume.py) | 离屏：全屏方向键音量、调音量解除静音、上下限、输入隔离及保存 |
| [selfcheck_fullscreen_border](../selfcheck_fullscreen_border.py) | 单项执行前核对 |
| [selfcheck_quick_child_occlusion](../selfcheck_quick_child_occlusion.py) | Windows 原生单项，检查 Qt Quick 子窗口遮挡区移动，使用合成区域，无视频或账号 |
| [selfcheck_playback_badges](../selfcheck_playback_badges.py) | `regression` / `offline`；浮标状态、主题绘制、加载动画与双行故障反馈恢复、缩放及 Qt 归属。根 `run.cmd --check-playback-feedback` 及 Windows CI 另测原生标题单层绘制与快照 |
| [selfcheck_playback_controls](../selfcheck_playback_controls.py) | `smoke` / `regression` / `offline`；独立导入、旧类身份、音量边界与信号、按键交互、刷新显隐与父对象销毁、深浅主题及多缩放绘制；无媒体／账号／外网 |
| [selfcheck_fullscreen_controls](../selfcheck_fullscreen_controls.py) | `offline`；全屏底栏动画、Qt 透明窗口、输入期间原生像素可见性、窗口跟随及隐藏／恢复回归；原生 Windows 下可用 `python dev/checks/bootstrap.py dev/selfcheck_fullscreen_controls.py --desktop` 检查实际桌面合成，会短暂显示测试窗口 |
| [selfcheck_fullscreen_cursor](../selfcheck_fullscreen_cursor.py) | 单项执行前核对 |
| [selfcheck_fullscreen_native_focus](../selfcheck_fullscreen_native_focus.py) | 单项执行前核对 |
| [selfcheck_fullscreen_enter_focus](../selfcheck_fullscreen_enter_focus.py) | `native`；隔离输入控件验证全屏底栏隐藏/显示时一次Enter聚焦、工具窗口激活、小键盘及重绑定、跨屏鼠标位置、不误提交草稿，以及输入保护、点击视频释放焦点后恢复闲置收起；暂停共享动画时钟后连续三轮进出全屏，底栏仍完成收起和展开；不读取账号或发送弹幕，不代替用户真实复现 |
| [selfcheck_empty_tile_quality](../selfcheck_empty_tile_quality.py) | 离线替身；关闭平台房间、空格子旧画质编号及重启恢复 |
| [selfcheck_douyu_diagnostics](../selfcheck_douyu_diagnostics.py) | 离线替身；采集器功能回归，不作为真实故障定位依据 |
| [selfcheck_douyu_deep_capture](../selfcheck_douyu_deep_capture.py) | 本机 HTTP／分段 FLV；逐包解析、单连接转发和采集失败不改字节 |
| [selfcheck_douyu_cdn_control](../selfcheck_douyu_cdn_control.py) | 离线替身；自动／指定线路的请求与实际 CDN、失败映射脱敏采样、原生画质不变及恢复默认线路策略 |
| [selfcheck_douyu_transport](../selfcheck_douyu_transport.py) | 本机 HTTP；边缘源 TLS 密码套件兼容范围、证书校验及转发会话注入 |
| [selfcheck_douyu_quality_order](../selfcheck_douyu_quality_order.py) | 离线替身；斗鱼 2K 菜单顺序和原生取流档位映射 |
| [selfcheck_fullscreen_quality](../selfcheck_fullscreen_quality.py) | 离屏纯画质／取流逻辑；隔离原生呈现，窗口生命周期另见下项 |
| [selfcheck_fullscreen_switch](../selfcheck_fullscreen_switch.py) | `native`，包含于根 `run.cmd --check-fullscreen-layers`；固定屏幕外且不接受焦点，验证进入先绘制重建底栏再显示全屏 HWND、退出先画好恢复的底栏再撤下全屏、共享弹幕及浮动 SC 转移、留言保留、零画面墙重排、原位置恢复、快捷键与 HWND 连续性；非 Windows 后端跳过，不是实际性能证据 |
| [selfcheck_layout_16](../selfcheck_layout_16.py) | `regression` / `offline`；十六分几何，以及九分／十六分／两分切换后的原房间、空位数量与提示 |
| [selfcheck_window_layout](../selfcheck_window_layout.py) | `smoke` / `regression` / `offline`；方向记忆/显式选择、布局扩缩与音频位置、异常恢复根布局、窗口限位、Qt父对象及原生子窗口身份；隐藏合成控件，无媒体/账户/桌面输入 |
| [selfcheck_free_layout](../selfcheck_free_layout.py) | `offline`，覆盖自由绘制、16 格预设应用、横竖切换、抽屉收起、退出后限制、重启恢复和显式更新预设。直播、点播均使用离线夹具。 |
| [selfcheck_wall_geometry](../selfcheck_wall_geometry.py) | `offline`，共边与独立缩放、局部让位、比例和位置锁、临时覆盖、恢复与静音。使用离线窗口和替代播放器。 |
| [selfcheck_wall_templates](../selfcheck_wall_templates.py) | `offline`，套用模板、拆分、合并、组合与撤销，使用临时布局目录。 |
| [selfcheck_wall_sources](../selfcheck_wall_sources.py) | `offline`，独立弹幕栏的关联、手动换源、主播离墙及主画面切换。 |
| [selfcheck_layout_growth_empty](../selfcheck_layout_growth_empty.py) | `offline`；使用空临时插件目录，布局增长不扫描本机安装副本 |
| [selfcheck_layout_live_priority](../selfcheck_layout_live_priority.py) | 单项执行前核对 |
| [selfcheck_layout_none](../selfcheck_layout_none.py) | 单项执行前核对 |
| [selfcheck_layout_playback](../selfcheck_layout_playback.py) | 单项执行前核对 |
| [selfcheck_nav_layout](../selfcheck_nav_layout.py) | 单项执行前核对 |
| [selfcheck_orientation_layout](../selfcheck_orientation_layout.py) | 单项执行前核对 |
| [selfcheck_pane_borders](../selfcheck_pane_borders.py) | 单项执行前核对 |
| [selfcheck_portrait](../selfcheck_portrait.py) | 单项执行前核对 |
| [selfcheck_portrait_compact](../selfcheck_portrait_compact.py) | 单项执行前核对 |
| [selfcheck_portrait_native](../selfcheck_portrait_native.py) | 单项执行前核对 |
| [selfcheck_portrait_sidebar_return](../selfcheck_portrait_sidebar_return.py) | 单项执行前核对 |
| [selfcheck_portrait_small](../selfcheck_portrait_small.py) | 单项执行前核对 |
| [selfcheck_preset_resize](../selfcheck_preset_resize.py) | 单项执行前核对 |
| [selfcheck_preset_state](../selfcheck_preset_state.py) | 单项执行前核对 |
| [selfcheck_resize_preview_cleanup](../selfcheck_resize_preview_cleanup.py) | 单项执行前核对 |
| [selfcheck_resize_surface](../selfcheck_resize_surface.py) | `native`；无mpv输出时保留Qt遮罩且不构建原生裁剪区，播放器子窗口创建/替换、尺寸/DPI/遮罩更新与重试生命周期 |
| [selfcheck_resize_widgets](../selfcheck_resize_widgets.py) | `native`；最新尺寸合并、最终提交、原生身份、遮罩与封面、拖动中合并重绘/直接置顶请求和松手后的完整浮层抬升／原生文字重绘 |
| [selfcheck_pane_danmaku](../selfcheck_pane_danmaku.py) | `regression` / `offline`；画面墙右键直接转换、顶部头像展开选择／收起／滚动／动效中断／缓存更新、多个弹幕栏、独立关联与共享连接、换位／换台／清空、空主画面启动及关闭后的来源复位、录制保护、重启及组合恢复、横竖屏所有格位；默认每个完整窗口用例独立Qt进程，保留全部断言；`--native` 加本地静音 MP4 核心／HWND／进度检查，根 `run.cmd --check-wall-panes` 统一执行 |
| [selfcheck_room_presets](../selfcheck_room_presets.py) | `offline` |
| [selfcheck_room_preset_control](../selfcheck_room_preset_control.py) | `regression` / `offline`；独立协调器导入、宿主状态唯一来源、组合管理、全屏快照、重复恢复、录制取消、异常收尾及播放器声音恢复；隔离替身、无媒体/账号 |
| [selfcheck_tile_fullscreen](../selfcheck_tile_fullscreen.py) | 单项执行前核对 |
| [selfcheck_window_resize](../selfcheck_window_resize.py) | `native` |
| [selfcheck_window_move_restore](../selfcheck_window_move_restore.py) | `native`；原生标题栏消息委托、无鼠标接管/替代窗口、同屏移动不隐藏且不重排、等尺寸最大化原生还原及双击、还原与交互进入两种消息顺序、缩放/菜单横竖细分记录及轮次上限；功能回归不代替真实鼠标与视觉验收 |
| [selfcheck_display_transition](../selfcheck_display_transition.py) | `native`；方向切换排布合并与异常恢复；`--screens --players 3` 使用双屏、123张合成关注和三路本地视频，检查3/6/16格原生跨屏/DPI、连续播放、几何、HWND/播放器保持及无替代窗口；不代表实际拖动帧率 |

## 弹幕与表情

| 脚本 | 执行分类 |
| --- | --- |
| [check_emoticon_live](../check_emoticon_live.py) | 单项执行前核对 |
| [check_live_danmaku_motion](../check_live_danmaku_motion.py) | `live` |
| [check_medal_size](../check_medal_size.py) | 单项执行前核对 |
| [selfcheck_danmaku](../selfcheck_danmaku.py) | 单项执行前核对 |
| [selfcheck_danmaku_button](../selfcheck_danmaku_button.py) | 单项执行前核对 |
| [selfcheck_danmaku_connection](../selfcheck_danmaku_connection.py) | `offline` |
| [selfcheck_danmaku_emoji](../selfcheck_danmaku_emoji.py) | 单项执行前核对 |
| [selfcheck_danmaku_limit_migration](../selfcheck_danmaku_limit_migration.py) | 单项执行前核对 |
| [selfcheck_danmaku_limit_settings](../selfcheck_danmaku_limit_settings.py) | 单项执行前核对 |
| [selfcheck_danmaku_menu](../selfcheck_danmaku_menu.py) | 单项执行前核对 |
| [selfcheck_danmaku_blocking](../selfcheck_danmaku_blocking.py) | `offline`；特看操作栏 UID、头像、来源房间、名单勾选与设置同步、平台＋ID／昵称回退、手动ID格式与错误反馈、首次屏蔽来源及原文临时落盘／远程同步、Ctrl/Shift多选与同行操作、列表及详情边界滚轮隔离、接收前过滤与插件派发、历史及排队栅格／SC过滤、设置增删／自动保存／临时文件重建、已开及延后设置页同步；临时数据、不读取账号、不联网、不发送真实弹幕 |
| [selfcheck_danmaku_actions](../selfcheck_danmaku_actions.py) | `offline`；单条悬停、点击、复制和房间绑定发送，使用替身输入控件 |
| [selfcheck_danmaku_render_thread](../selfcheck_danmaku_render_thread.py) | `native`；另以 `--unthrottled` 检查不等待垂直同步时的实际滚动速度 |
| [selfcheck_danmaku_retention](../selfcheck_danmaku_retention.py) | 单项执行前核对 |
| [selfcheck_danmaku_room_switches](../selfcheck_danmaku_room_switches.py) | `offline` |
| [selfcheck_danmaku_smoothness](../selfcheck_danmaku_smoothness.py) | 单项执行前核对 |
| [selfcheck_danmaku_sort](../selfcheck_danmaku_sort.py) | 单项执行前核对 |
| [selfcheck_danmaku_unicode](../selfcheck_danmaku_unicode.py) | `offline`；历史 Unicode 字形回退、文字栅格非空和输入框主题刷新 |
| [selfcheck_live_danmaku](../selfcheck_live_danmaku.py) | 单项执行前核对 |
| [selfcheck_live_danmaku_live](../selfcheck_live_danmaku_live.py) | 单项执行前核对 |
| [selfcheck_super_chat](../selfcheck_super_chat.py) | `offline`；特看默认关闭、总开关保留名单、关注主播卡片筛选、与 SC 互斥、无额外规则标签、身份和 UID、粉丝牌和荣耀等级、独立规则整套覆盖与切换保留、历史清理；状态、官方六档金额边界、两处实际像素、正文自适应高度与完整换行、小格子默认紧凑／保底字号／向下展开／正文及标题滚动 |
| [selfcheck_sc_simulator](../selfcheck_sc_simulator.py) | `offline`；SC 模拟、多条纵向排列、独立折叠计时与关闭、滚动定位、画面／弹幕栏独立位置与实际对照、设置重开及重置、全屏恢复、紧凑控件及外置单位、共用大小和透明度、画面自动等比缩放与手动大小叠加／预览及实时重排、小画面弹幕缩放曲线单调及大画面不变、正文留白与背景混色；合成消息、隔离数据 |
| [selfcheck_video_danmaku](../selfcheck_video_danmaku.py) | `offline`；含后台尺寸重绘、最终像素／进度、两个尺寸缓存、旧结果丢弃与 GUI 事件交付；主窗口路由、设置和连接取消保留全部断言，在独立进程运行，隔离此前栅格／Quick夹具 |
| [selfcheck_video_danmaku_controls](../selfcheck_video_danmaku_controls.py) | `offline`；含按格独立设置、全局隔离、SC 范围、全屏、换格、空格及重启恢复 |
| [selfcheck_caption_interaction](../selfcheck_caption_interaction.py) | 单项执行前核对；字幕交互与位置预览功能检查，原生视频／输入层级待人工验收 |
| [selfcheck_video_caption](../selfcheck_video_caption.py) | `regression` / `offline`；独立字幕样式边界、逐行背景、PiP 隐藏、播放栏安全区域及插件接口生命周期 |
| [selfcheck_caption_playback](../selfcheck_caption_playback.py) | `offline`，检查字幕同步播放租约、音频时钟、解码回退、原源恢复与 MCP 指标 |
| [selfcheck_live_translate_acceptance](../selfcheck_live_translate_acceptance.py) | `offline`；根入口验收配置与插件副本隔离、摘要验证、已有改动拒绝覆盖，不加载模型或真实账号 |
| [selfcheck_danmaku_color](../selfcheck_danmaku_color.py) | `offline`；根入口 `run.cmd --check-danmaku-color` 另验 Windows Quick RGB 纹理；合成文字，无直播连接 |
| [selfcheck_video_danmaku_native](../selfcheck_video_danmaku_native.py) | 单项执行前核对 |
| [selfcheck_video_danmaku_quick](../selfcheck_video_danmaku_quick.py) | `native` |

实时翻译候选从根 `run.cmd --accept-live-translate` 打开真实本体与插件界面，读取本机 `work/live-translate-acceptance/candidate.json` 中明确记录的源码包、摘要和模型路径；数据保存在该目录的候选摘要子目录。`run.cmd --accept-live-translate --smoke` 仅核对隔离装载，不启动取流、模型或下载。真实直播、声音和长时间资源趋势由维护者另行验收。

人工验收入口使用带控制台的 Python，在仓库目录启动并保留终端输出及真实退出码；启动异常可直接从终端查看。普通双击启动不受影响。验收入口回归还覆盖路径含空格、从其他目录调用、启动错误可见及退出码传递。

由其他 Windows 账号准备候选副本后，须用实际用户权限验证插件源码可读及原生入口启动。2026-11-17 的候选曾保留沙箱账号的临时目录权限，正常用户在启动校验阶段读取 README 被拒绝；修复仅对该候选的 `plugins_user` 恢复父目录权限继承，未改动账号配置和模型。离屏装载通过不能替代这项实际用户验证。

## 插件、更新与发布

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_setup](../selfcheck_setup.py) | `offline`；安装输入白名单、初始清单及卸载脚本边界，不运行安装器 |
| [check_setup_install](../check_setup_install.py) | 单项 Windows 后台隔离安装、修复、更新与卸载；需明确传入包路径，已有安装时拒绝执行 |
| [check_setup_reinstall](../check_setup_reinstall.py) | 单项 Windows 实际微型安装器；独立 AppId、临时目录和合成数据，验证保留数据卸载后原目录重装，以及普通非空目录、损坏位置记录、程序文件冲突拒绝与数据保留 |
| [check_setup_permissions](../check_setup_permissions.py) | 单项 Windows 后台检查；需原生入口和 ISCC，使用独立 AppId、临时目录 ACL 及合成安装验证目录／单文件权限、EXE／DLL 占用、只读文件拦截和解除限制后修复安装 |
| [selfcheck_data_paths](../selfcheck_data_paths.py) | `offline`：离屏、合成数据，验证安装版与便携版路径、迁移与失败回退、数据设置入口及更新提权分支；不调用真实 UAC、不读真实账号 |
| [selfcheck_image_cache](../selfcheck_image_cache.py) | `offline`；临时图片与数据目录、新图替换/共享引用/失败保留、封面640及头像256长边/JPEG与PNG压缩、下载后头像快照、小图不放大、裁切元数据/透明度保留、无URL旧图本地转存和重复读取不再压缩、跨进程清理及头像迟到转存保护、饼图选择及后台清理；不联网、不读真实账号 |
| [selfcheck_ui_components](../selfcheck_ui_components.py) | `offline`；共用组件入口、按需导入、原类身份、旧设置函数兼容、省略标签缩放恢复、图标按钮切换/绘制/销毁、开关鼠标／空格／禁用兼容、展开条焦点和按下时的圆角、分段互斥／方向键／信号／立体表面／主题／内容宽度、下拉提交取消／禁用／父销毁清理、字体搜索与无匹配／少字体可见几何／确认保存、一体式数值步进的输入／范围／键盘／禁用边界、选区失焦清理／阴影开关／固定宽度、开关鼠标250ms可中断过渡／键盘和系统动画关闭时直达、曲线独立底板／绘图区／网格／白色节点、卡片静态背景缓存／分区遮挡／预览草稿和子控件清晰及实际页面复用；离屏、临时数据，无账号/外网；设置原生/嵌入根节点的深浅色录屏基础色像素、原生与自绘控件、弹出菜单及设置外主题隔离、均匀卡片底色与独立外阴影 |
| [check_setup_data_cleanup](../check_setup_data_cleanup.py) | 单项 Windows 后台检查；先构建原生入口，再传入 ISCC；使用独立登记和合成文件验证软件目录／独立数据目录的默认保留、勾选清理、中文路径、链接保护及额外文件保留 |
| [check_feature_marks](../check_feature_marks.py) | 发布前按当前版本生成并检查功能标记核对单 |
| [check_release_package](../check_release_package.py) | 单项执行前核对 |
| [selfcheck_close_release](../selfcheck_close_release.py) | 单项执行前核对 |
| [selfcheck_download_retry](../selfcheck_download_retry.py) | 单项执行前核对 |
| [selfcheck_fixed_exe_entry](../selfcheck_fixed_exe_entry.py) | 单项执行前核对 |
| [selfcheck_app_updates](../selfcheck_app_updates.py) | `regression` / `offline`；启动检查去重、宿主任务归属与Qt sender、旧任务/替换任务清理、已读/红点/通知动作及关闭迟到回调；合成响应、无窗口/账号/网络 |
| [selfcheck_online](../selfcheck_online.py) | 合成响应；发布正文刷新、清单回退、下载校验及插件升级事务 |
| [selfcheck_update_settings](../selfcheck_update_settings.py) | `offline`；更新页共享控件、源码/EXE状态、下载准备/失败重试/显式重启、固定标题与有界更新说明、宽窄/大字号及启动检查自动保存；临时数据与合成请求，无真实下载或安装 |
| [selfcheck_update_download_progress](../selfcheck_update_download_progress.py) | `offline`；隔离插件目录和下载替身；按钮原位进度、成功色／勾号、字节／速度、独立重试及重启确认；卡片内详情无新窗口、折叠与重建、共享下载、13／20px文字高度及无横向溢出，不代表真实网络提速；软件更新左侧锚点、两列独立展开／收起、单一底部操作组及窄窗切换；异常类型分类、无需悬停的换行失败原因及重试清除；更新浮层底部双按钮横排与操作独立；窗口级鼠标命中设置中心／边角／按钮间隙和正文，不误触下载 |
| [selfcheck_update_preview](../selfcheck_update_preview.py) | `offline`；本机 HTTP 真实传输、断流与错误摘要、半成品清理，以及验收窗口复用正式通知／设置控件但不安装本体或加载测试插件；不作为公网提速证据 |
| [selfcheck_online_ui](../selfcheck_online_ui.py) | 离屏合成数据；64 项商店与 16 项已安装紧凑列表、固定搜索／状态筛选／排序／详情与目录变化、深浅主题及长文本、已安装和商店共用卡片玻璃材质；刷新／页签／保存区边界、列表末尾留白、未保存选择与隐藏条目重建清理；下载期间筛选与滚动、详情更新及待重启、关闭/重开普通及独立设置、后台完成/退出收尾、当前版本正文及更新保存衔接 |
| [selfcheck_parallel_plugin_downloads](../selfcheck_parallel_plugin_downloads.py) | 单项执行前核对 |
| [selfcheck_signed_plugin_catalog](../selfcheck_signed_plugin_catalog.py) | `regression` / `offline`，临时密钥和合成请求验证双通道目录、签名、镜像、防回退、缓存、额度冷却和取消 |
| [selfcheck_plugin_cache](../selfcheck_plugin_cache.py) | `offline`；合成 Release 与临时 ZIP；覆盖插件发现、商店元数据及缓存、增量重建、全量回退、重启替换回滚、官方来源及完整性、条件查询与离线保留；不读取账号或执行插件代码 |
| [selfcheck_plugin_drop_restart](../selfcheck_plugin_drop_restart.py) | 单项执行前核对 |
| [selfcheck_plugin_rename](../selfcheck_plugin_rename.py) | 单项执行前核对 |
| [selfcheck_plugin_settings](../selfcheck_plugin_settings.py) | 离屏单项；临时插件目录、商店请求替身；覆盖可见设置窗口安装成功提示、保存重启状态、禁用与删除，不读取真实账号或执行安装中的插件 |
| [selfcheck_plugin_update_notes](../selfcheck_plugin_update_notes.py) | 单项执行前核对 |
| [selfcheck_plugin_windows_lock](../selfcheck_plugin_windows_lock.py) | 单项执行前核对 |
| [selfcheck_plugin_controls](../selfcheck_plugin_controls.py) | `offline`；插件控件分配、换位与回收；等分格子跨 599/600 宽度边界时统一音量条样式，手动不等宽独立判断，全屏／布局切换恢复及各格音量保留 |
| [selfcheck_plugin_credentials](../selfcheck_plugin_credentials.py) | `offline` |
| [selfcheck_plugin_notices](../selfcheck_plugin_notices.py) | `offline` |
| [selfcheck_plugins](../selfcheck_plugins.py) | 单项执行前核对 |
| [selfcheck_plugin_worker](../selfcheck_plugin_worker.py) | `offline`；真实子进程及相邻模块导入、源码/冻结参数路由，不初始化主窗或账号；仅标准库与临时插件 |
| [selfcheck_plugin_contract](../selfcheck_plugin_contract.py) | `smoke` / `regression`；临时插件的装载、事件、平台注册与卸载 |
| [selfcheck_plugin_replacements](../selfcheck_plugin_replacements.py) | 单项执行；临时插件与内存设置，组合包迁移、独立禁用、设置继承和失败清理，不读取真实账号 |
| [selfcheck_release_metadata](../selfcheck_release_metadata.py) | `offline` |
| [selfcheck_hotfix_updates](../selfcheck_hotfix_updates.py) | `regression` / `offline`；同版本修订号、hotfix 标签、包校验与回滚；根入口 `run.cmd --check-hotfix-updates` |
| [selfcheck_update_install](../selfcheck_update_install.py) | 单项执行；临时更新目录验证增量重建、全量回退、图标变体、回滚、目标访问检查、有限重试和失败记录的版本归属；Windows 下只读检查运行中的 Python 映像并使用临时文件句柄验证占用；不操作真实安装。根目录 `run.cmd --check-update-install` 联合执行更新、安装脚本、更新页和设置进程回归 |
| [selfcheck_legacy_cleanup](../selfcheck_legacy_cleanup.py) | `offline`；历史包哈希、备份迁移、用户数据及链接保护 |
| [selfcheck_update_notifications](../selfcheck_update_notifications.py) | 单项执行前核对 |
| [selfcheck_windows_version](../selfcheck_windows_version.py) | 单项执行前核对 |

## 播放、音频、取流与录制

| 脚本 | 执行分类 |
| --- | --- |
| [check_preview_live](../check_preview_live.py) | 单项；显式房间号或 `--source` 本地视频二选一，libmpv 预览抓帧与静音断言，临时数据与空插件目录，不读取本机账号；本地分支不联网 |
| [selfcheck_audio_audit](../selfcheck_audio_audit.py) | 音量漂移、均衡开关与声道滤镜共存；替身内核、离屏 |
| [selfcheck_audio_cycle_shortcut](../selfcheck_audio_cycle_shortcut.py) | 单项执行前核对；`--folders-only` 仅使用临时配置、真实离屏编辑控件与宿主替身，检查文件夹快捷键默认/修改/禁用/重置和输入保护 |
| [selfcheck_audio_hotplug](../selfcheck_audio_hotplug.py) | 单项执行前核对 |
| [selfcheck_audio_owner](../selfcheck_audio_owner.py) | 单项执行前核对 |
| [selfcheck_codec_control](../selfcheck_codec_control.py) | `regression` / `offline`；全局继承/单格覆盖、重连延迟、原编码保留、旧对话框工厂/接线/状态及Qt销毁；不启动线程/媒体，不读账号 |
| [selfcheck_stream_playback](../selfcheck_stream_playback.py) | `smoke` / `regression` / `offline`；取流替换/迟到结果、暂停/关闭、播放器身份与动态接线、画质/登录失败、重连加载反馈及Qt父对象销毁；临时替身，不启动线程/媒体或联网 |
| [selfcheck_media_sources](../selfcheck_media_sources.py) | `regression`；私有媒体读取器的回环交付、独立消费者、取消/卸载及不阻塞界面；仅本机HTTP夹具，不读取账号或访问外网 |
| [selfcheck_playback_recovery](../selfcheck_playback_recovery.py) | `regression` / `offline`；退避、冻结、稳定播放、关闭收尾、主窗口兼容/插件事件、故障证据优先级及原因保留；临时替身 |
| [selfcheck_playback_feedback](../selfcheck_playback_feedback.py) | `offline`；真实格子的故障提示居中、尺寸与恢复/换台/下播清理、协调器错误接线，无媒体/账号。`--native-feedback` 使用 Windows 屏外窗口检查浮层上传，不激活窗口、不移动鼠标 |
| [selfcheck_player_lifetime](../selfcheck_player_lifetime.py) | `regression` / `offline`；构造、重绑、释放参数、音频设备刷新调度及错误反馈、各平台恢复任务去重与定时器回收。单项 Windows 原生用例检查普通格子延迟创建 GPU 输出、本地图片出帧与取消；窗口不激活、不移鼠标，静音且媒体无音轨，不读取账号或联网，不作为真实卡顿性能依据 |
| [selfcheck_mpv_com_lifetime](../selfcheck_mpv_com_lifetime.py) | `native`；Windows 本地静音 WAV、真实 WASAPI，反复刷新音频设备、终止/释放及预览清理，检查刷新后继续播放及 COM apartment 不变；不执行 OLE 拖动，属于功能回归，不代替真实故障采集 |
| [selfcheck_audio_routing](../selfcheck_audio_routing.py) | 合成 PCM 验证音量、路由及均衡后的响度差/静音/关闭还原；以实际 Qt 计时与限速输出验证增益控制，需 FFmpeg、libmpv、numpy；不作为真实人声听感证据 |
| [selfcheck_auto_quality](../selfcheck_auto_quality.py) | 单项执行前核对 |
| [selfcheck_auto_quality_live](../selfcheck_auto_quality_live.py) | 单项执行前核对 |
| [selfcheck_auto_quality_switch_live](../selfcheck_auto_quality_switch_live.py) | 单项执行前核对 |
| [selfcheck_bili_codec](../selfcheck_bili_codec.py) | `offline`；含 B 站取流回退、大航海验权、普通失败回退及悬停提示 |
| [selfcheck_bili_request_policy](../selfcheck_bili_request_policy.py) | `offline`，覆盖限流冷却、并发恢复、验证确认与已取到的播放源 |
| [selfcheck_bili_catchup](../selfcheck_bili_catchup.py) | `offline`，验证 B 站自动追帧默认关闭、设置跨重启、右键选择在刷新／换画质／重连后保留、结束后恢复默认值，以及画中画与缓冲速率 |
| [selfcheck_bili_quality](../selfcheck_bili_quality.py) | 单项执行前核对 |
| [selfcheck_bili_viewing](../selfcheck_bili_viewing.py) | `smoke` / `regression` / `offline`，用替身检查 B 站观看上报协议、主画面与全部、点亮门槛、优先队列与按轮切换、心跳计数、冷启动、限流退避和无增长复核、同房间去重、缓冲计时、界面读取本地有效播放秒数及停止条件 |
| [selfcheck_bili_intimacy](../selfcheck_bili_intimacy.py) | `regression` / `offline`，用替身检查亲密度任务解析（含发送弹幕进度只展示不发送、完成态「已完成」与去单位文案）、未点亮点赞、单请求补齐、后台队列与悬停共用缓存、认证暂停、空闲与跨日补查、开关/可见性门控、每次显示读取与 5 秒最小间隔、错误重试、操作后 1 秒刷新和第二行布局/按钮 |
| [selfcheck_douyin_stream_fallback](../selfcheck_douyin_stream_fallback.py) | 单项执行前核对 |
| [selfcheck_mpv](../selfcheck_mpv.py) | `native` |
| [selfcheck_platform_preview](../selfcheck_platform_preview.py) | 单项执行前核对 |
| [selfcheck_platform_preview_live](../selfcheck_platform_preview_live.py) | 单项执行前核对 |
| [selfcheck_platform_quality](../selfcheck_platform_quality.py) | 单项执行前核对 |
| [selfcheck_platform_quality_live](../selfcheck_platform_quality_live.py) | 单项执行前核对 |
| [selfcheck_preview](../selfcheck_preview.py) | 单项执行前核对 |
| [selfcheck_preview_collapsed](../selfcheck_preview_collapsed.py) | 单项执行前核对 |
| [selfcheck_preview_popup](../selfcheck_preview_popup.py) | 单项执行前核对 |
| [selfcheck_preview_scroll](../selfcheck_preview_scroll.py) | `offline`；卡片滚出指针立即收起、65行紧凑关注栏取流竞态及拖动保护；`--native` 用本地MP4检查内嵌预览连续滚动24次的Qt/HWND位置、核心与播放进度、半卡片的Qt/mpv原生裁剪及离开先隐藏 |
| [selfcheck_quality](../selfcheck_quality.py) | 单项执行前核对 |
| [selfcheck_recording](../selfcheck_recording.py) | `offline`；FFmpeg 与临时合成视频、本机 HTTP 的功能回归，含手动回放停止/恢复、缓存升级、录制计时、画质请求取消及过期源恢复；不能作为真实性能改善依据 |
| [selfcheck_recording_shutdown](../selfcheck_recording_shutdown.py) | `offline`；FFmpeg 功能回归：退出保存完整录制、等待重连的分段和主动导出的回放，清理未保存缓存；隔离账号和安装插件 |
| [selfcheck_recording_service](../selfcheck_recording_service.py) | `offline`；会话边界、未封口尾段、分段租约、录制后端归属/卸载恢复及增长索引边界；临时文件/替身，无账号或外网 |
| [selfcheck_recording_schedule](../selfcheck_recording_schedule.py) | `offline`；每周时段、跨天、标题匹配、旧文件夹计划迁移、手动录制隔离及定时录制通知；可控时钟和录制替身 |
| [selfcheck_recording_names](../selfcheck_recording_names.py) | `offline`；文件名模板、层级与路径边界、并发防重名 |
| [selfcheck_recording_history](../selfcheck_recording_history.py) | `offline`；本体录制历史、异常中断、失败重导、文件保护与弹幕恢复，临时数据目录与本地 FFmpeg |
| [selfcheck_recording_history_ui](../selfcheck_recording_history_ui.py) | `offline`；录制设置整行入口、历史子页与返回、重试按钮、刷新与页面布局 |
| [selfcheck_recording_segments](../selfcheck_recording_segments.py) | `offline`；普通录制的大小和标题分段、模板导出及弹幕配对，使用本地 FFmpeg 测试片源 |
| [selfcheck_recording_xml](../selfcheck_recording_xml.py) | `offline`；弹幕订阅、XML 转义、断流时间、写入失败与清理 |
| [selfcheck_wall_replay](../selfcheck_wall_replay.py) | `offline`；侧栏入口、确认与取消、缓存时长、换位与下墙、格内时间轴与输入区互换、窄格双行、独立倍速与追上直播复位、悬停缩略图和历史弹幕、内存预算与磁盘切换、全屏临时缓存、单次取流、同房间重连保留历史、跨连接回看和片段导出。本地 FFmpeg 与 libmpv，无账号或外网 |
| [selfcheck_recording_plugin_settings](../selfcheck_recording_plugin_settings.py) | 单项执行前核对；录制插件设置懒加载、Qt 父子归属与独立设置宿主页字段 |
| [selfcheck_replay_scope](../selfcheck_replay_scope.py) | 单项执行前核对 |
| [selfcheck_stream_recovery](../selfcheck_stream_recovery.py) | `offline` |
| [selfcheck_stream_relay](../selfcheck_stream_relay.py) | 单项执行前核对 |
| [selfcheck_video_surface](../selfcheck_video_surface.py) | 单项执行前核对 |
| [selfcheck_video_surface_growth](../selfcheck_video_surface_growth.py) | 单项执行前核对 |
| [selfcheck_volume_channel](../selfcheck_volume_channel.py) | 单项执行前核对 |

## 比赛二路插件

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_match_dev_launch](../selfcheck_match_dev_launch.py) | 本机开发插件单项，验证已安装比赛二路开发副本的 Qt Quick 与 D3D11 入口，以临时宿主代替个人设置，阻断真实媒体及网络 |
| [selfcheck_match_sync_host_release](../selfcheck_match_sync_host_release.py) | `offline`；工作区切换时静音、分批释放、快速返回和录制保护 |

## 直播平台

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_douyin_restart_cache](../selfcheck_douyin_restart_cache.py) | 单项执行前核对 |
| [selfcheck_douyin_room_source](../selfcheck_douyin_room_source.py) | 单项执行前核对 |
| [selfcheck_douyin_startup](../selfcheck_douyin_startup.py) | `offline`；抖音启动缓冲宽限、启动后恢复边界和失败状态保持 |
| [selfcheck_global_live](../selfcheck_global_live.py) | 单项执行；需核对受控海外插件安装副本，设置`DDM_CHECK_MODE=offline`拦截外网；覆盖本机协议与Qt状态，不作实播性能依据 |
| [selfcheck_huya_live](../selfcheck_huya_live.py) | 单项执行前核对 |
| [selfcheck_huya_watch](../selfcheck_huya_watch.py) | 单项执行前核对 |
| [selfcheck_live_platforms](../selfcheck_live_platforms.py) | 单项执行前核对 |
| [selfcheck_platform_login_expiry](../selfcheck_platform_login_expiry.py) | 单项执行前核对 |
| [selfcheck_platform_logo_background](../selfcheck_platform_logo_background.py) | `offline` |
| [selfcheck_platform_reauthentication](../selfcheck_platform_reauthentication.py) | `offline`；使用替身账号和本地网页，校验内嵌页挂载后再加载及强制登录只重置目标平台。Windows 后端另检查独立登录和抖音关注导入的网页点击和拖动 |
| [selfcheck_failed_stream_quality](../selfcheck_failed_stream_quality.py) | 单项执行前核对；取流失败后的平台画质菜单 |
| [selfcheck_platform_offline_tiles](../selfcheck_platform_offline_tiles.py) | `offline` |
| [selfcheck_platform_storage](../selfcheck_platform_storage.py) | 单项执行前核对 |
| [selfcheck_room_status](../selfcheck_room_status.py) | `offline` |
| [selfcheck_room_audience](../selfcheck_room_audience.py) | `regression` / `offline`；高能榜人数复用、大航海列表、分栏失败隔离、切房与头像过期回调 |
| [selfcheck_room_medals](../selfcheck_room_medals.py) | `regression` / `offline`；粉丝牌与亲密度共用读取、切房和换号隔离，使用替身检查点赞与佩戴 |
| [selfcheck_room_medal_ui](../selfcheck_room_medal_ui.py) | `regression` / `offline`；粉丝牌面板进度、操作确认、失败重试、账号变更和侧栏点击隔离 |
| [selfcheck_room_info_rail](../selfcheck_room_info_rail.py) | `regression` / `offline`；主窗口顶部信息栏、切房、点击切换和关闭清理 |
| [selfcheck_live_elapsed](../selfcheck_live_elapsed.py) | `regression` / `offline`；开播时间后到／先到、关注栏缓存入墙、缺失时间、下播重开及悬停显示；根 `run.cmd --check-live-elapsed` |
| [selfcheck_room_status_controller](../selfcheck_room_status_controller.py) | `smoke` / `regression` / `offline`；合成信号检查轮询父对象、请求去重、平台参数、刷新排队、旧回调和关闭清理 |
| [selfcheck_room_images](../selfcheck_room_images.py) | `regression` / `offline`；合成加载器检查图片分流、横幅去重、回填和线程引用清理；临时缓存与真实 Qt 线程检查主线程回填及关闭，无账号或外网 |

## 账号、登录与关注导入

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_account_dialog](../selfcheck_account_dialog.py) | 单项执行前核对 |
| [selfcheck_account_login_reopen](../selfcheck_account_login_reopen.py) | `native` |
| [selfcheck_account_recovery](../selfcheck_account_recovery.py) | 单项执行前核对 |
| [selfcheck_account_render](../selfcheck_account_render.py) | 单项执行前核对 |
| [selfcheck_accounts](../selfcheck_accounts.py) | 单项执行前核对 |
| [selfcheck_domestic_follows](../selfcheck_domestic_follows.py) | 单项执行前核对 |
| [selfcheck_douyin_account_import](../selfcheck_douyin_account_import.py) | 单项执行前核对 |
| [selfcheck_douyin_follow_cache](../selfcheck_douyin_follow_cache.py) | 单项执行前核对 |
| [selfcheck_douyin_follow_resolution](../selfcheck_douyin_follow_resolution.py) | 单项执行前核对 |
| [selfcheck_douyin_profile_add](../selfcheck_douyin_profile_add.py) | 单项执行前核对 |
| [selfcheck_douyin_room_verification](../selfcheck_douyin_room_verification.py) | 本地 WebEngine 验证页、身份核对、取消重试与首次添加复用 |
| [selfcheck_douyin_ui_follows](../selfcheck_douyin_ui_follows.py) | 单项执行前核对 |
| [selfcheck_follow_folders](../selfcheck_follow_folders.py) | `offline` |
| [selfcheck_follow_import_ui](../selfcheck_follow_import_ui.py) | `offline`；覆盖仅勾选新主播、跨筛选保留选择、双列重排、待识别回填和滚动点选；Windows 后端另检查窗口层级及首次浏览器句柄，使用假账号数据 |
| [selfcheck_follow_import](../selfcheck_follow_import.py) | 离屏合成数据；覆盖 32／33 位已有主播与 1 位新增主播的归类、重复导入、取消及保存 |
| [selfcheck_follow_stress](../selfcheck_follow_stress.py) | 隔离离屏压力测试：模拟登录、3000关注／750主播，无真实网络或配置写入；默认输出 `work/test-artifacts/host/follow-stress.json` |
| [selfcheck_pinyin_search](../selfcheck_pinyin_search.py) | `offline`；中文/全拼/首字母共用匹配、关注及导入、插件商店与已安装筛选/排序、字体和功能搜索、750行缓存回归 |
| [selfcheck_follow_refresh](../selfcheck_follow_refresh.py) | `offline`；合成关注列表、替身轮询器，检查刷新连点、头像补充阶段、失败与空列表恢复 |
| [selfcheck_oauth](../selfcheck_oauth.py) | 单项执行前核对 |
| [selfcheck_playback_capture](../selfcheck_playback_capture.py) | `offline`；按需播放采样的上限、迟到回调、管道断开与隐私回归，使用替身，不启动实播采集 |
| [selfcheck_playback_install_report](../selfcheck_playback_install_report.py) | Windows 单项，使用模拟安装登记、临时文件和事件数据检查报告与信息过滤 |
| [selfcheck_browser_accounts](../selfcheck_browser_accounts.py) | `offline`；浏览器与平台请求替身、临时账号存储；校验独立窗口参数、内置代理传递、复用会话、取消及平台隔离，不启动真实浏览器或登录 |
| [selfcheck_oauth_accounts](../selfcheck_oauth_accounts.py) | 单项执行前核对 |
| [selfcheck_oauth_guide](../selfcheck_oauth_guide.py) | 单项执行前核对 |
| [selfcheck_platform_accounts](../selfcheck_platform_accounts.py) | 单项执行前核对 |
| [selfcheck_platform_follow_reopen](../selfcheck_platform_follow_reopen.py) | 单项执行前核对 |
| [selfcheck_platform_follows](../selfcheck_platform_follows.py) | 单项执行前核对 |
| [selfcheck_qr_refresh](../selfcheck_qr_refresh.py) | 单项执行前核对 |
| [selfcheck_qr_responsiveness](../selfcheck_qr_responsiveness.py) | 单项执行前核对 |
| [selfcheck_remove_follow_position](../selfcheck_remove_follow_position.py) | 单项执行前核对 |

## 独立诊断工具

| 脚本 | 执行分类 |
| --- | --- |
| [selfcheck_diagnostics](../selfcheck_diagnostics.py) | 单项执行前核对；Windows .NET Framework，临时模拟目录，不读取真实账号配置，不启动主软件，含启动采集包构建、单次启动替身、早退与日志白名单 |

| [selfcheck_huya_live_eof](../selfcheck_huya_live_eof.py) | 离线验证虎牙实时流结束后的缓存播放与自动恢复 |
| [selfcheck_douyu_recovery](../selfcheck_douyu_recovery.py) | `offline`；验证失败反馈、EOF恢复、正常进度／暂停等静帧排除、2与8检查阈值差异及稳定后重置退避；不代表真实播放稳定性 |


### 诊断中心专项

| 检查 | 范围 |
| --- | --- |
| [selfcheck_settings_diagnostics](../selfcheck_settings_diagnostics.py) | 离屏单项；临时安装、实际C#后端导出、设置默认值、关闭清理、生命周期；不读取账号，不复现真实故障 |
| [selfcheck_native_diagnostics](../selfcheck_native_diagnostics.py) | Windows单项；需要MSVC x64，受控原生子进程异常/退出码、模块偏移栈、显式转储有效性；不代表复现issue222 |
