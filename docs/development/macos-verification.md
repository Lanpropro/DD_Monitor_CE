# Mac 功能测试与人工验收

> 类型：记录 ｜ 状态：维护中 ｜ 适用版本：1.1.x ｜ 更新：2026-12-18 ｜ 读者：用户、维护者

## 本次补齐（2026-12-18，未提交）

本机目前使用 Python 3.12.10、Qt 6.12.1、libmpv 0.42.0。没有读取真实账号、没有真实登录、没有发送弹幕或礼物；没有提交、推送或创建 PR。

- **播放与界面**：本地原生 13/13 类通过，日志 `work/macos-audit/native-qt612.json`。包括多路播放与音频参数、暂停/恢复、全屏、画中画、主题、弹幕入队/移动、截图、备份、直播间组合、托盘、AppKit 材质、独立设置进程、16 路初始化与缩容。屏幕合成像素、听感、多屏及长时压力仍须单独验收。
- **网页登录**：`work/macos-audit/reauth-and-bili-native.log` 通过原生本地 HTML 点击/聚焦/拖动、平台切换、强制重登录的目标隔离、B 站密码登录窗内存配置、销毁与过滤器恢复。用临时根和假平台/空白页，不表示真实登录已通过。
- **录制与进程**：`work/checks/20261218-011643-521911` 的录制专项通过；`011643-006971` 的标准流、退出码、终止和强制结束宿主后的子进程回收通过。`work/macos-audit/encoders-final.log` 确认本机自动选到 `h264_videotoolbox`，保留强制失败的 CPU 回退检查。
- **OCR**：`work/macos-audit/calendar-ocr-native.log` 使用合成中文周表，识别星期一及 20:00–21:30，并检查坐标与无效图片恢复；图片不上传。离线分派专项在 `work/checks/20261218-010552-021738`。
- **通知与更新**：系统通知的分派、授权拒绝和静默策略仅用替身验证（`work/checks/20261218-011106-106845`），未真实弹出通知或请求授权。Mac 源码更新仅查看官方正式版本和发布说明，专项 `20261218-014939-256504` 通过，不自动下载或执行 Windows 更新。
- **中文菜单与平台契约**：`work/macos-audit/localization-final.log` 与 `platforms-final.log` 通过；后者 17 项。中文目录定位兼容 Qt 的新版命名空间包。
- **离线回归**：本轮首轮 129/145（`work/checks/20261218-012824-239711`）；失败日志保留，修复后按单项复查。新增源码更新专项后的完整轮次为 **145/146**（`work/checks/20261218-020306-108570`），唯一失败为更新预览的运行环境替身缺少 `platform` 字段；补齐后 `selfcheck_update_preview` 在 `work/checks/20261218-183528-541873` 单项通过（3 个用例，未真实安装）。因此本轮覆盖的 146 个脚本均有通过记录，但不是同一次完整运行的 146/146；原失败记录保留。仓库检查 **8/8**（`20261218-020746-185264`），源码编译、依赖关系与脚本语法检查通过。

本机未安装 PowerShell：相关检查明确跳过 Windows 构建脚本的实际执行/解析，其他元数据继续验证。原生 Windows 与签名 Mac 应用包尚未验收。Mac 当前交付为源码入口；独立平台插件的 DLL、DX、Win32 路径需在其仓库另行适配和实播，不能把宿主接口通过视为所有插件通过。

## 首轮范围与结论（2026-12-17）

本轮覆盖已审核的全部 `regression` 与 `offline` 套件（去重 142 个脚本），另做 Mac Cocoa 原生、真实 FFmpeg 和匿名 B 站网络检查。测试基线为 `4ac1738`，本轮补充 TLS 修复及测试夹具适配。没有读取真实账号、没有扫码或授权、没有发送真实弹幕或礼物。

首轮 **115/142 个脚本通过、27 个失败**。保留所有首轮日志；数据路径及完整录制专项适配后单项通过，设置布局复查仍失败。按已执行的单项复查合并看为 **117/142 通过、25 个脚本仍未通过**；这不是在最终代码上重跑整套得到的全绿结果。

原生功能审计 **14/14 通过**，包括活跃公开房间的实际视频解码与匿名事件接收。不能因此宣称所有功能、所有插件或所有边界条件均兼容。

## 已验证功能

| 功能 | 验证方式与实际范围 |
| --- | --- |
| 四路主画面墙播放 | 4 个真实 libmpv 核心与视频输出 |
| 逐路播放与声音控制 | 暂停/恢复、音量、静音、左右声道参数；无扬声器听感结论 |
| 播放格全屏 | 主程序播放格全屏及恢复 |
| 画中画 | 双路画中画、缩放和返回主墙 |
| 主题切换 | 播放中切换深浅主题 |
| 滚动弹幕绘制 | 合成弹幕进入真实绘制队列并移动；不等于屏幕合成像素验收 |
| 视频截图 | 通过正式截图动作保存并读取 PNG |
| 设置关注备份与恢复 | 设置与关注导出、读取、暂存及恢复；只使用临时目录 |
| 直播间组合 | 组合保存、重命名、应用与删除 |
| 托盘隐藏与恢复 | macOS 菜单栏托盘服务、隐藏与恢复；未验证真实鼠标菜单点击 |
| 独立设置进程 | 真实独立设置工作进程显示、协议回执和退出；无账号 |
| 十六路与布局缩容 | 16 个视频输出初始化后缩回四格；短时测试，不是长时间稳定性测试 |
| 在线匿名直播播放 | 匿名公开房间 21669525 实际解码，画质 250；无账号、无发送 |
| 在线匿名弹幕接收 | 匿名只读收到 7 个事件，后台线程已停止 |
| 录制、回放与退出 | 真 FFmpeg/ffprobe：完整录制专项及 recording_shutdown、recording_service、wall_replay、recording_schedule 已通过；覆盖原流、转码、音轨、回放导出及收尾 |
| 弹幕连接与流恢复 | 证书修复后 danmaku_connection、danmaku_room_switches、stream_recovery 单项复查通过 |
| 设置、关注与插件接口 | 自动保存、设置导航、拼音搜索、文件夹、组合、插件契约/凭据替身/通知/工作进程/签名目录等首轮通过；只代表对应断言范围 |

## 首轮失败与后续状态

| 脚本 | 首轮退出码 | 后续结论 |
| --- | --- | --- |
| `selfcheck_ui_polish` | 1 | 删除确认弹窗的自定义标题为空；Mac 对话框标题适配待查。 |
| `selfcheck_settings_layout` | 1 | 原先写死 DXVA2 已改为平台解码器；复查在重建录制设置控件时遇到 Qt 模型包装类型异常，仍未通过。 |
| `selfcheck_startup_scroll_diagnostics` | 1 | 核心替身预期直接 Core，Mac 实际增加 MacMpv 包装；诊断测试边界待适配。 |
| `selfcheck_hotfix_updates` | 1 | 用例期待 Windows EXE 更新报价；Mac 设计上不接收此类更新，不能据此证明 Mac 更新可用。 |
| `selfcheck_main_notices` | 1 | 通知标题/消息/动作的最小高度断言失败。 |
| `selfcheck_notification_center` | 1 | 删除最后一条通知后未恢复原空状态尺寸；含动画子项失败。 |
| `selfcheck_layout_16` | 1 | 小屏布局选择器出现不应有的横向滚动；16 路实际播放另由原生审计通过。 |
| `selfcheck_extra_cache` | 1 | 历史日志清理依赖 Windows 独占文件检查，Mac 跳过删除；尚未实现。 |
| `selfcheck_platform_reauthentication` | -11 | 离屏 QtWebEngine 登录窗口模拟进程 SIGSEGV；真实登录留给用户，不能标为通过。 |
| `selfcheck_recording` | 1 | 原测试写死 ffmpeg.exe 及 NVENC 专属失败参数；已适配测试夹具，完整单项复查通过。 |
| `selfcheck_tile_bottom_order` | 1 | 滚轮向上事件结果断言失败，快捷键/滚轮交互仍需定位。 |
| `selfcheck_brand_assets` | 1 | favicon.ico 与生成基准不一致；不能把图标一致性算通过。 |
| `selfcheck_release_metadata` | 1 | 需要 powershell，当前 Mac 未安装；Windows 发布链未覆盖。 |
| `selfcheck_user_notice` | 1 | 模拟 UserNoticeDialog 的 QObject 构造参数类型错误；用例未通过。 |
| `selfcheck_folder_blank_menu` | 1 | 空白区域右键菜单事件未满足接受/显示断言。 |
| `selfcheck_free_layout` | 1 | 竖屏预览比例/绘制选项恢复失败，并有 DanmakuPanel 已销毁异常；自由布局边界状态未通过。 |
| `selfcheck_platform_offline_tiles` | 1 | 未开播状态文案断言不一致。 |
| `selfcheck_follow_refresh` | 1 | 子进程测试断言失败，关注刷新边界未通过。 |
| `selfcheck_poller_lifecycle` | 1 | 轮询生命周期子进程未通过，需继续定位。 |
| `selfcheck_video_danmaku_controls` | 1 | 时间戳等宽前置断言不成立，Mac 字体/控件几何未适配。 |
| `selfcheck_danmaku_color` | 1 | 测试替身不接受 official 关键字；重着色契约未通过。 |
| `selfcheck_video_danmaku` | 1 | 触及 ctypes.windll 的 Windows 原生断言；Mac 合成弹幕原生移动另有验证，像素合成未验收。 |
| `selfcheck_mobile_share` | 1 | 短链接/主页房间导入的预期调用不一致。 |
| `selfcheck_data_paths` | 1 | Mac 临时目录祖先含系统软链接；测试夹具改用 canonical 路径后复查通过，未放宽生产路径保护。 |
| `selfcheck_development_hang` | 1 | 诊断/采样入口使用 Windows CREATE_NO_WINDOW 等，Mac 测试不支持。 |
| `selfcheck_release_startup_mcp` | 1 | Windows 发布 EXE 启动诊断工具路径未适配 Mac。 |
| `selfcheck_ui_components` | 1 | SegmentMotion 缺少 _press 等接口，控件测试未通过。 |

以上未通过项不一律等同业务缺陷：包括实际缺少平台实现、UI 边界异常、Windows 专属断言及测试替身/字体假设。未明确定位的项目继续保留为失败，不通过跳过断言取得全绿。

## 本轮修复

- aiohttp 在这台 Python.org 安装中无法验证公开 HTTPS/WSS 证书，导致匿名弹幕不断重连。新增 `platforms/network.py`，将 certifi 可信根加入默认 SSLContext，保留系统/自定义根与严格主机名、证书校验；用于 B 站及国内平台弹幕连接。
- 真实活跃房间匿名弹幕接收复查成功，最终审计接收到 7 个事件，线程正常停止；不输出聊天正文或用户昵称。初次安静房间仅连接成功、30 秒内无事件的结果仍保留。
- 录制测试按平台选择 FFmpeg 文件名与硬编失败注入；设置测试按平台选择解码器；迁移测试使用规范化临时路径。未修改 Windows 正常行为，也未放宽生产路径校验。

## 留给用户的登录验收

| 操作 | 预期与检查点 |
| --- | --- |
| B 站二维码/网页登录 | 窗口能操作；登录后显示对应身份；取消不残留错误状态。不要提供 Cookie 或令牌。 |
| 记住登录与钥匙串授权 | 允许系统钥匙串授权后退出重开，仍为正确账号；拒绝授权应有提示，不落盘明文。 |
| 退出、忘记登录、账号切换 | 仅清理所选平台，切换后不混用身份；其他平台不受影响。 |
| 导入账号关注 | 可读取、搜索、选择文件夹导入；取消/重复导入及未开播房间行为正常。 |
| 登录态弹幕和表情 | 在你允许测试的直播间，由你手动发送自选内容，确认状态与身份；自动测试没有代发。 |
| 礼物与稍后再看 | 检查登录态列表、礼物界面与状态即可；无需为验收实际赠送付费礼物。稍后再看需对应插件。 |
| 其他平台登录 | 逐个确认其独立插件支持 macOS 后，再测试 OAuth/浏览器授权、关注读取及重开恢复。 |

## 仍不能自动证明的范围

- 扬声器/耳机实际听感、声道在实体设备的方向；当前仅验证控制参数和文件音轨。
- 实际屏幕上的弹幕/视频像素合成、菜单栏图标真实鼠标点击、高 DPI 多显示器拖动；当前只有对应接口/运动与窗口路径的检查。
- 数小时的 16 路稳定性、真实网络长时间断流与恢复；当前为短时原生及模拟断流检查。
- 当前 `plugins_user` 仅有开发模板，未安装任何独立平台插件；接口和签名检查通过不等于虎牙、斗鱼、抖音、YouTube、Twitch 等插件实播通过。
- Windows EXE 本体更新、UAC、Windows 原生 DWM/OLE、正式发布打包链不适用于 Mac，本轮不声称通过。Mac 仍是源码试用版，待集成，尚未发布 DMG。

## 证据与复现

- 完整首轮：`work/checks/20261217-221522-833410/summary.json` 及同目录逐项日志。
- 原生首轮：`work/macos-audit/native-first.json`；修正审计准备状态后：`native-second.json`；含独立设置进程的最终：`native-final.json`。
- 录制复查：`work/checks/20261217-224805-433664`；此前文件名/NVENC 参数失败日志仍保留。
- 数据路径：`work/checks/20261217-224129-448861`；设置布局失败复查：`work/checks/20261217-224130-489407`。
- 弹幕连接：`work/checks/20261217-223739-574919`；换房：`work/checks/20261217-224645-742127`；恢复：`work/checks/20261217-224708-363611`。
- 额外本机 HTTP 替身的斗鱼 TLS/中继专项 2 项通过；平台专项 14 项通过，仓库检查 7/8（仍缺 PowerShell 打包子用例），文档 16 项、源码编译和差异检查通过。

```sh
LC_NUMERIC=C DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:/usr/local/lib PATH=/opt/homebrew/bin:$PATH .venv/bin/python dev/run_checks.py --suite regression --suite offline --timeout 120
LC_NUMERIC=C DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib:/usr/local/lib PATH=/opt/homebrew/bin:$PATH .venv/bin/python dev/checks/bootstrap.py dev/check_macos_features.py --live-room 21669525 --output work/macos-audit/recheck.json
```

第二条需要 Mac 原生 Cocoa 桌面，测试源须仍在开播；不使用 `--live-room` 时只跑本地项目，不连接公开房间。首次网络验收请确认房间当前状态，平台拒绝匿名或没有聊天样本不能误记为通过。

## 兼容补齐第一批（2026-12-18）

在保留原始失败记录的基础上修复以下五项，并逐项复查通过：

- `selfcheck_extra_cache`：Mac 通过 lsof 查询历史日志占用；占用、检查失败或检查期间变化的文件保留，不再一律拒绝清理。POSIX 检查为保守检查，不声称拥有 Windows 的独占删除句柄语义。
- `selfcheck_settings_layout`：下拉控件显式创建并持有 QStandardItemModel，避免重复重建设置时使用已错误复用的隐式模型包装。
- `selfcheck_main_notices`：通知高度不小于实际布局的总尺寸提示，保留标题、消息和操作按钮。
- `selfcheck_notification_center`：通知数量摘要保持单行，清空后恢复紧凑尺寸，不引入隐藏内容的双行高度。
- `selfcheck_layout_16`：按实际滚动视口重排；显示与视口变化沿用既有事件处理器，同步刷新布局板尺寸，修复小屏横向溢出与首帧列数。

Mac 默认界面字体改为系统自带 PingFang SC，Windows 默认字体不变。平台专项 15 项通过。
专项日志分别为 `work/checks/20261218-002729-821688`、`002731-208547`、`003157-579694`、`003144-833324`、`003846-961082`。
此前迭代中的失败日志仍保留，不把本批单项通过解释为最终整套回归或全部平台兼容通过。

确认弹窗标题：新增 Mac 消息框适配，给自定义标题栏保留原调用标题，并保留标准按钮结果；`selfcheck_ui_polish` 在 `work/checks/20261218-004232-426955` 通过。
模拟登录窗口在 Cocoa 原生后端通过显示、切换和关闭；测试入口增加临时账户/插件/图像根隔离。真实登录仍未执行。


2026-12-18 后续交付：用户已授权提交、推送并创建 PR。本次从 `origin/develop` 的 `8d0ecf9` 重新整理 Mac 差异，保留开发版自由布局等功能；此前完整回归记录属于原发布基线，不能当作新 PR 基线的完整回归。PR 标记为 Draft，待新基线完整回归、Windows 原生及人工验收。

PR 新基线补充验证：`work/checks/20261218-183940-221799` 的 smoke 8/8；`work/macos-audit/pr-native.json` 的 Mac 原生 13/13、Qt 回调异常为零；源码编译与差异检查通过。仍未把旧基线的 146 项记录当作新基线完整回归。

PR #395 随后同步 develop `4ee19da`（v1.1.4 记录），保留新版退出交接与测试改动；该次同步不代表已完成新版基线全量验收，PR 继续保持 Draft。

同步 `4ee19da` 后 smoke 再次 8/8（`work/checks/20261218-184544-664516`），编译与差异检查通过；原生 13 项记录仍属于同步前的 develop 基线。
