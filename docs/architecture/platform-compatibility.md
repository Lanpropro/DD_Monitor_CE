# 操作系统边界与 macOS 适配

> 类型：架构 ｜ 状态：草案 ｜ 适用版本：1.1.x ｜ 更新：2026-12-18 ｜ 读者：维护者、贡献者

## 适配原则

业务层通过 `ddm/platforms/` 获取系统能力，不在房间、画面墙和账号业务内拼装原生 API。
本次先抽离播放参数、硬解选项、用户目录、凭据保护、浏览器定位、防熄屏和窗口操作。
Windows 原生窗口与 DPAPI 实现保留在独立后端；`window_fullscreen.py` 和 `screen_awake.py` 保留原调用入口。
macOS 为源码运行适配候选，尚未发布安装包，不能视为已经完成所有桌面功能验收。

## 检测清单

| 能力 / 原限制 | 代码入口 | macOS 处理与状态 |
| --- | --- | --- |
| D3D11 输出、WASAPI 音频 | `player.py` → `platforms/runtime.py` | 使用 macvk（Metal/Vulkan）、CoreAudio；libmpv 的 NSView 嵌入需实播验证 |
| D3D11VA / DXVA2 硬解 | `config.py` → `platforms/runtime.py` | 暴露 VideoToolbox 和回传内存模式；跨系统旧模式回退默认值 |
| Win32 窗口全屏、置顶、消息时间 | `window_fullscreen.py` → `platforms/windows_window.py` | Qt 窗口和几何恢复；不比较不同时间基准的按键时间戳 |
| HWND 视频裁剪、叠层、DWM 材质 | `video_surface.py`、`badge_surface.py`、`settings_backdrop.py` | Mac 浮层使用 Qt，窗口材质/圆角分派到 AppKit；保留 Windows DWM 实现 |
| DPAPI 加密账号 | `account_store.py` → `platforms/credentials.py` | Keychain 存储随机密钥，AES-GCM 加密文件；拒绝明文回退；不迁移 Windows 密文 |
| Windows 用户目录 | `data_paths.py` → `platforms/runtime.py` | `~/Library/Application Support/DDMonitorCE`；源码版沿用现有数据定位机制 |
| Chrome/Edge 的 exe 路径 | `account_browser.py` → `platforms/browser.py` | 检查系统及用户 Applications 下的 Chrome、Edge、Chromium |
| PowerRequest 防熄屏 | `screen_awake.py` → `platforms/*_awake.py` | caffeinate 子进程持有断言，停用时回收，绑定宿主 PID |
| FFmpeg 录制、回放 | `recording_output.py`、`recording_process.py` | Mac 支持 VideoToolbox 探测与 CPU 回退；标准流由媒体守护进程转交，宿主退出后停止 FFmpeg |
| EXE 增量更新、UAC、安装器 | `app_release_api.py`、`update_install.py` | Mac 检查正式源码版本并打开发布说明；不下载 Windows 安装包，代码通过 Git 更新 |
| Windows 周表 OCR | `recording_calendar_import.py` → `platforms/calendar_ocr.py` | Mac 在独立进程使用 Vision；统一为原图左上原点的文字坐标，可取消/超时回收 |
| Windows 系统通知 | `recording_notifications.py` → `platforms/macos_notifications.py` | 源码使用 AppleScript 通知宿主，避免未签名解释器调用 UNUserNotificationCenter 崩溃；已签名打包分支保留原生通知接口，尚未签名包验收 |
| Qt 内嵌浏览器与全局过滤器 | `platform_login.py`、`web_login.py` → `platforms/qt_browser_lifetime.py` | Mac 模态浏览器存活时暂停 Python 应用级过滤器，保留控件局部过滤器；最后一个浏览器与配置销毁后按原序恢复 |
| 单实例、托盘 | `single_instance.py`、`system_tray.py` | 源码版原本允许多开；托盘表现需桌面环境人工验收 |
| OLE 拖拽诊断、Win32 采集与外部诊断 EXE | `drag_diagnostics.py`、`native_diagnostics.py`、`window_capture.py` | 专用 Windows 诊断不移植；macOS 使用普通日志和 Qt 路径 |
| 独立插件的 DLL、DX / Win32 依赖 | 独立插件仓库 | 不属于本仓适配范围，逐插件验收；不能仅凭 Python 插件可加载就判定兼容 |

此清单为入口审查，不能替代所有运行路径的动态验收。新增系统调用须归入平台层，并补相应专项。

## macOS 源码启动

需要 macOS 13 以上、Python 3.12；部分媒体依赖的预编译包可能要求 macOS 14 以上。
Homebrew 与 Python 需使用相同架构（Apple Silicon 推荐原生 arm64），libmpv 需要 macvk 支持。

```sh
brew install mpv ffmpeg
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./run.command
```

使用近期支持 NSView 嵌入的 libmpv 构建。mpv 后端参数依据
[mpv 官方手册](https://mpv.io/manual/stable/)，安装包仍仅提供 Windows 版本。
启动脚本补充 Homebrew 的动态库与可执行文件搜索路径；不会自动下载或安装依赖。
钥匙串授权由系统管理，测试使用替身，不访问用户的实际钥匙串或账号。

## 验证与后续验收

专项：`python dev/checks/bootstrap.py dev/selfcheck_platforms.py`，设置 `QT_QPA_PLATFORM=offscreen`。
覆盖 Windows 参数保持、macOS 参数与路径、模拟浏览器定位、断言子进程收尾、模拟钥匙串密文往返及篡改拒绝、Qt 回退。
另需仓库检查、源码编译、Windows regression/native；macOS 实播、音频、弹幕浮层、全屏恢复、画中画、录制、登录与钥匙串授权人工验收。
Mac 源码入口为根 `run.command`；Windows 日常验收仍使用根 `run.cmd`。本分支尚待集成与原生验收。

## 本次验证记录（2026-12-17）

- 本地基线 `main` / `ca6d712`；远端 develop 已读取，SHA `8d0ecf99bddf57072b88dadc8797df67764fdc67`。尚未合入 develop、未创建发布包。
- Python 3.12、PySide6 6.11.2：平台专项 9/9 通过；钥匙串、浏览器及 caffeinate 均使用替身。
- 主窗口模块、编解码设置可导入；空房间 MainWindow 构造与关闭通过。此检查替换了 mpv 模块，不代表真实媒体播放通过。
- PlayerLifetimeTests：使用 mpv 模块替身，14 项通过，1 项 Windows GPU 专项跳过；验证播放参数及收尾契约，不代表原生渲染通过。
- 文档结构 16 项通过；源码 compileall、启动脚本语法与差异格式检查通过。
- 仓库套件保留首轮失败记录：新增专项缺少分类链接已修复，单项复查通过；文件清单专项仍有两个 PowerShell 打包子用例因本机无 powershell 无法执行，其余清单断言通过。
- 尚未通过 Windows regression/native、Mac 原生实播与交互验收，不能用上述专项替代。该历史阶段录制仅回退 CPU；2026-12-18 已补齐 VideoToolbox，见末节。

媒体运行库安装受 Homebrew bottle 下载速度限制，本轮未完成 libmpv/FFmpeg 安装，因此保留真实播放、原生窗口和录制验收为待验证，未改写为通过。

## Mac 运行验证补充（2026-12-17）

前述媒体库下载阻塞已解决：本机 arm64 安装 libmpv 0.42.0、FFmpeg 9.1，Python 依赖完整性通过。
新增 `setup-macos.command` 与 `run.command --check` / `--test-playback`，操作见[Mac 安装与使用](../development/macos.md)。

原生测试发现两处离屏检查无法覆盖的问题：同步读取 libmpv 属性会与 Cocoa 主队列初始化互相等待；
默认 DisplayLink 回调在当前嵌入方式下会阻塞首帧及释放。`platforms/macos_mpv.py` 改为属性订阅、异步属性写入/命令，
释放核心时由工作线程等待并让 GUI 事件循环继续运行；`runtime.py` 指定 `macos-render-timer=system`。
其含义见 [mpv 官方手册](https://mpv.io/manual/stable/#options-macos-render-timer)。Windows 保留原核心和同步音频刷新等待。
创建入口统一为 `platforms/player_backend.py:create_mpv`；测试通过替换这个工厂隔离底层原生句柄。

- 原生 `./run.command --test-playback` 通过：FFmpeg 生成本地 H.264/AAC、双路嵌入、静音音轨、视频帧读取、缩放、全屏恢复、换流复用、播放器释放。
- 同一专项覆盖空房间 MainWindow、设置对话框、明确退出路径；无真实账号、外网取流或弹幕发送。
- 平台契约与启动器专项 12 项通过；FFmpeg 编码器探测与 CPU 回退专项通过。
- 播放器生命周期 37 项，1 项 Windows GPU 检查跳过；最终单项复查通过。日志 `work/checks/20261217-220305-137638`。
- 保留早期原生死锁采样、受限执行 SIGABRT、替身边界不匹配及测试脚本缩进失败记录；后续通过不覆盖这些记录。
- 仓库套件 7/8，通过项复用；剩余文件清单中的两个 PowerShell 打包子用例因未安装 powershell 无法执行。
- 仍待真实直播网络、扬声器听感、账号钥匙串授权、独立插件与 Windows 完整回归。当前为本地 Mac 试用入口，未发布 DMG、未集成远端 develop。

异步属性写入使用 python-mpv 持续消费的事件句柄接收回复，避免长期调节音量、暂停等操作使未消费的回复队列堆积。

已补齐浅克隆的历史并恢复 `--changed origin/develop --plan`：计划要求完整相关专项及 Windows native；本轮完成上述 Mac 原生与重点专项，其余选测及 Windows 完整回归仍为待集成条件，不计为通过。

## 正式启动区域设置修复（2026-12-17）

用户从根 `run.command` 启动出现 `Non-C locale detected` 后段错误，发生在 QApplication 初始化后的 libmpv 版本探测。
先前原生播放专项没有覆盖 `app.main` 的这段版本探测顺序，不能据此证明正式启动入口已通过。
`prepare_mpv_runtime()` 只将 `LC_NUMERIC` 设为 `C`，在 QApplication 初始化后、版本探测和平台播放核心构造前调用；
根启动器也导出 `LC_NUMERIC=C`。不修改消息、日期或界面语言。

平台专项新增真实逗号小数点环境的版本探测/核心创建回归，13 项通过。
使用空配置、阻断账号及房间轮询，在 `LC_ALL=de_DE.UTF-8` 下执行真实 `main.py` 入口，确认主窗口显示和正常退出。
源码编译、差异检查与启动器语法检查通过；未进行 Windows 全量回归，改动仍待集成。


## 2026-12-18 源码补齐

Mac 依赖更新为 Qt 6.12.1（Windows 固定版本不变）。Qt 上游记录了 [PYSIDE-3409 与布局对象生命周期修复](https://www.qt.io/blog/qt-for-python-release-6.12-is-here)；本机对照 6.10.3、6.11.2、6.12.1 后，浏览器销毁阶段仍需应用过滤器生命周期保护。源码入口和设置工作进程在 QApplication 前准备进程内 Cocoa 恢复策略，不写系统偏好。标准中文目录通过 QLibraryInfo 定位，并保留旧绑定目录的兼容查找。

新增平台后端、原生检查与当前验收范围见 [Mac 验证记录](../development/macos-verification.md)。这些修改保留在当前工作区，按用户要求不创建提交、不推送、不提 PR。Windows 原生/多 DPI、真实账号、系统通知授权与独立插件实播仍不能由本机离线结果替代。


2026-12-18 后续交付：用户已授权提交、推送并创建 PR。本次从 `origin/develop` 的 `8d0ecf9` 重新整理 Mac 差异，保留开发版自由布局等功能；此前完整回归记录属于原发布基线，不能当作新 PR 基线的完整回归。PR 标记为 Draft，待新基线完整回归、Windows 原生及人工验收。
