# 开发目录

| 位置 | 用途 |
| --- | --- |
| [run-checks.cmd](run-checks.cmd)、[run_checks.py](run_checks.py) | 统一验证入口，默认仅运行仓库检查 |
| [checks/](checks/README.md) | 全部专项脚本的功能索引、已审查的执行套件与子进程引导 |
| [run-sc-simulator.cmd](run-sc-simulator.cmd)、[sc_simulator.py](sc_simulator.py) | 虚拟 SC 手动测试窗口；通过根 `run.cmd --sc-simulator` 启动，使用临时数据，不联网或发送真实消息 |
| [update_preview.py](update_preview.py)、[update_preview_server.py](update_preview_server.py) | 根 `run.cmd --preview-updates` 打开更新样式验收窗口，复用正式通知和设置页，从本机 HTTP 服务下载临时测试包；可选正常、慢速、断流／校验失败后重试，不实际更新本体或加载插件 |
| [benchmarks/](benchmarks/README.md) | 弹幕性能测量；结果不等同于桌面最终呈现帧率 |
| [tools/](tools/README.md) | 品牌资源生成、插件发布目录生成工具 |
| `selfcheck_*.py`、`check_*.py` | 软件专项回归及诊断；暂保留现有路径，兼容相互导入 |
| [build_release.ps1](build_release.ps1)、[build_windows_version.py](build_windows_version.py)、[pyi_rth_pyside6_paths.py](pyi_rth_pyside6_paths.py) | 发布构建、Windows 版本资源和打包运行时钩子 |
| [build_setup.py](build_setup.py)、[check_setup_install.py](check_setup_install.py) | DDMonitorSetup 安装器构建与隔离生命周期验证，见[卸载范围](../docs/development/windows-installer.md) |
| [build_program_inventory.py](build_program_inventory.py) | 从历史EXE包生成路径/大小/SHA-256清单，或为最终便携目录生成当前程序清单，见[更新清理](../docs/online-updates.md) |
| [fetch_mpv.py](fetch_mpv.py) | 获取并校验播放运行库 |
| [check_release_package.py](check_release_package.py) | 本体发布包检查；插件打包在独立插件仓库执行 |
| [screens.py](screens.py)、`repro_*.py` | 显示器信息和特定问题复现；日常启动使用根目录 run.cmd |
| [repro_d3d_quality.py](repro_d3d_quality.py) | 本地视频画质／暂停／音量／重载／关闭链路；使用当前 libmpv 属性、临时配置与空插件目录，带 `--expect-fixed` 执行行为断言，见[本地视频专项](../docs/development/testing.md#本地视频专项) |

目录中还可能存在被 Git 忽略的本机预览或宣传脚本；它们不在源码清单和批量套件内。

## 独立诊断工具

本机开发版可在 MCP 登记 `development-hang` 后重启以启用[外部卡死看门狗](watch_development_hang.py)。
该模式使用本机 `work/development-hang-monitor.json`，配置字段为 `enabled`、`py_spy`（工具绝对路径）和
`native_sampler`（已验证的原生调用栈采样器路径）。独立进程
仅观察本次客户端 PID；预留启动时间后，每两秒检查窗口响应，连续三次超时才采集两份无局部变量的 Python 栈
和原生函数/模块栈，写入 `logs/development-hang/<会话>/`。恢复后可再次触发；客户端退出后观察进程自行退出。
配置缺失、禁用、自动化隔离检查或非 Windows 环境均不启动，不随正式 EXE 默认启用，也不自动上传。
专项：`python dev/run_checks.py --script selfcheck_development_hang`。测试只验证采集机制，真实故障仍需现场栈。

使用 [build_diagnostics.ps1](build_diagnostics.ps1) 构建无需 Qt/Python 的 GUI 诊断 EXE；收集范围、脱敏和分发方式见[工具说明](../tools/diagnostics/README.md)。专项验证：`python dev/selfcheck_diagnostics.py`，使用临时模拟目录。

## 常用命令

设置界面的文案和默认值入口：[`ddm/dialogs.py`](../ddm/dialogs.py) 管理设置页与按钮文案，
[`ddm/widgets.py`](../ddm/widgets.py) 管理主界面入口，
[`ddm/theme.py`](../ddm/theme.py) 管理样式，[`ddm/config.py`](../ddm/config.py) 管理默认值。

从仓库根目录执行：

```powershell
dev\run-checks.cmd
dev\run-checks.cmd --list
dev\run-checks.cmd --suite offline
dev\run-checks.cmd --script selfcheck_documents
python dev/selfcheck_documents.py
```

Windows 包装器优先使用仓库 `.venv`，其次使用相邻的 `DD_Monitor-venv`，也可回退到 PATH 中的 Python。其他环境直接使用当前 Python：

```powershell
python dev/run_checks.py --suite repository
```

分类与适用条件见[验证指南](../docs/development/testing.md)。

本机目录与旧运行库的恢复方法见[工作区维护](../docs/development/workspace-maintenance.md)。

## 独立设置进程原型

Windows 11 下要在开发版同时测试弯曲神灯和实时毛玻璃，使用装有 Visual Studio C++ x64 工具和 Windows 11 SDK 的终端，从仓库根目录执行 `dev\build_settings_genie.cmd`，然后运行根 `run.cmd`。
[设置窗口合成组件](../tools/settings_genie/genie.cpp) 生成在 `work/settings-genie/DDMonitorGenie.dll`，只在独立设置进程的界面线程使用。每次开关上传一次当前页面，逐帧同步更新实时背景与控件的切片位置。未构建时，开启毛玻璃的动画回退到原生窗口缩放。发布脚本会从对应提交构建并附带该组件。

开发版的 `run.cmd` 和 `run-console.cmd` 已启用独立设置进程，使用本目录原有配置与插件直接测试。
直接执行 `python main.py` 时，需先设置 `$env:DDM_SETTINGS_PROCESS='1'`。
程序启动一秒后异步预热一个设置进程，点击关注栏设置时发送配置快照；保存只将变化的字段交回主程序，取消不应用。
不设该环境变量时沿用原入口。源码运行需要开发依赖与 libmpv；现有旧 EXE 不支持新增的 `--settings-worker`，需另行构建才能验证打包行为。

常规、弹幕、录制、通知和快捷键页面复用原控件，在独立进程中运行。外观、插件和软件更新继续由主程序处理，通过 Qt 的原生窗口容器嵌入同一设置窗口右侧；切换页面不关闭或重开设置窗口，不要求提前保存，普通页面中的未保存修改继续保留。主程序页面仍使用现有皮肤控制器、插件管理器和更新器，不在子进程加载账号或运行插件。原生页面不参与透明度切页动画。
独立窗口不阻止操作主程序，因此主程序可继续播放；修改解码或录制等设置后，保存应用仍按原逻辑执行，可能影响正在使用的功能。
子进程使用临时配置目录，不读取账号或加载用户插件，关闭主程序时退出。

现有插件在主进程设置窗口 Show 事件中插入的具名复选框，由宿主收集后镜像到独立常规页；保存时交回原控件并触发插件原有的 accepted 回调，取消不写入。国内/海外 Logo 开关取代宿主总开关；旧总开关关闭时，两组初始均关闭，保存后由插件分别管理。嵌入页面使用不透明主题背景，默认窗口尺寸为 720×650 逻辑像素。

验证命令：

```powershell
python dev/checks/bootstrap.py dev/selfcheck_settings_process.py
# 本机已安装国内/海外插件时，可单独验证控件桥接；只提取控件类，不加载插件运行时。
python dev/checks/bootstrap.py dev/selfcheck_settings_process.py --installed-logo-controls
$env:QT_QPA_PLATFORM='windows'
python dev/checks/bootstrap.py dev/selfcheck_settings_process.py --embedded-native
python dev/checks/bootstrap.py dev/selfcheck_settings_process.py --restart-native
python dev/check_settings_process_playback.py --help
```

普通回归验证保存、取消、窗口切换、失败重试、退出与 GUI 隔离；`--embedded-native` 使用屏幕外且不激活的合成 Windows 窗口，验证等待10秒后跨页 HWND 不变、页面嵌入与 DPI、保存/取消和清理。播放对照脚本用本地双路合成媒体检查画面间隔、音频欠供和时钟年龄。
`--restart-native` 启动独立的屏幕外宿主与设置进程，在临时插件目录模拟安装、确认删除后点击“重启以应用”，以及直接关闭主程序。检查先解除原生页面嵌入、关闭设置窗口再退出宿主，且重启函数确实启动仅写入标记的隔离替代进程；不打开用户客户端、不修改真实插件，不残留设置进程。
合成媒体及 Qt 定时器测试不能替代真实直播与打包 EXE 的人工验收。

Windows 每次打开或再次点击设置时，宿主向握手返回的实际工作进程 PID 授予前台权限；预热本身不激活窗口。
已有窗口最小化时先恢复，再请求系统前台，保持未保存的编辑；不设置永久置顶。
原生前台检查可使用 `QT_QPA_PLATFORM=windows` 运行 `dev/selfcheck_settings_process.py --native-focus`。
该项会显示合成窗口并临时移动和恢复光标，只点击核对过句柄的空白测试窗口；普通后台回归不运行此项。
