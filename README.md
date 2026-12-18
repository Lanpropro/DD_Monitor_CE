<div align="center">

<img src="design/icon-concepts/app-icon-badge.png" alt="DD监控室CE Logo" width="320" height="320">

# DD监控室CE

把喜欢的直播，摆成你的样子。

免费、开源的 Windows 多窗口直播观看与监控工具，无付费解锁功能。

![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?logo=windows&logoColor=white)
[![版本](https://img.shields.io/badge/版本-1.1.4-5cd6ff)](https://github.com/Lanpropro/DD_Monitor_CE/releases/latest)
[![许可](https://img.shields.io/badge/License-LGPL--2.1-blue.svg)](LICENSE)

**[下载安装版](https://github.com/Lanpropro/DD_Monitor_CE/releases/download/v1.1.4/DDMonitorSetup.exe) · [下载便携版 ZIP](https://github.com/Lanpropro/DD_Monitor_CE/releases/download/v1.1.4/DDMonitorCE-v1.1.4-exe.zip) · [更新说明](docs/releases/RELEASE-v1.1.4.md)**

[快速开始](#快速开始) · [功能特性](#功能特性) · [插件扩展](#插件扩展) · [移动端项目](https://github.com/Lanpropro/DD_Monitor_Mobile) · [文档](#文档) · [反馈问题](https://github.com/Lanpropro/DD_Monitor_CE/issues)

</div>

## 一块屏幕，多路直播

最多同时观看 16 路直播。把主画面放大，旁边留给其他视角和弹幕，再为每一路单独设置画质和声音。下次打开时，可以直接恢复保存的直播间组合。

![DD监控室CE 横屏画面墙](docs/assets/screenshots/overview4_Landscape_mode.png)

<details>
<summary>查看弹幕布局与竖屏布局</summary>

![弹幕布局](docs/assets/screenshots/overview5_Landscape_mode.png)

![竖屏布局](docs/assets/screenshots/overview2_Portrait_Mode.png)

</details>

## 功能特性

| 想做什么 | 可以这样用 |
| --- | --- |
| 安排画面墙 | 选择横竖屏预设或等比十六格。在自由布局画板复制、粘贴格子，批量调整比例。可分别去掉格子间距和画面墙外侧留白 |
| 管理关注 | 导入账号关注，按主播名或直播间标题搜索。支持拼音、置顶、拖动排序、常看优先和智能文件夹 |
| 跟踪直播状态 | 接收开播提醒，悬停预览直播。支持状态刷新、断流重连和画面卡死检测 |
| 控制播放 | 逐路播放、暂停、全屏、切换画质和左右声道，单独调节音量、静音和解码设置 |
| 画中画同播 | 默认保留主墙上的直播，独立调整小窗布局和音量 |
| 阅读弹幕 | 在画面上滚动显示，或单独留出弹幕格。交换画面时弹幕栏默认跟随主播，也可以固定在原位 |
| B 站直播互动 | 发送弹幕、表情和礼物。可开启浮窗发送栏，分房间保留草稿。亲密度任务显示观看、弹幕和点赞进度，发弹幕和点赞仍需手动操作 |
| 使用 OBS 采集 | 在「设置 → 弹幕 → 画面弹幕」按需开启 OBS 窗口采集兼容 |
| 录制与回放 | 每路独立录制，保存最近数分钟的即时回放。支持原始流直存和显卡重编码 |
| 调整外观 | 切换深浅主题，使用图片、静音视频背景或皮肤插件 |
| 查找与备份设置 | 用中文、拼音或首字母搜索设置，备份软件设置、快捷键和关注列表 |
| 后台常驻 | 关闭窗口时可选择隐藏到托盘或退出。隐藏时可暂停观看，录制继续运行。双击托盘图标恢复窗口 |

## 插件扩展

本体支持 B 站直播观看与互动。其他平台和扩展功能可从插件商店按需安装，插件版本独立于本体。

| 插件 | 功能 |
| --- | --- |
| 国内直播平台 | 按需安装虎牙、斗鱼、抖音和企鹅体育扩展 |
| 海外直播平台 | 按需安装 Twitch、YouTube 和 CHZZK 扩展 |
| IPTV Play | 导入本地 M3U 文件或在线频道列表，在画面墙观看频道 |
| 比赛二路同步 | 多路比赛画面对齐、声音与弹幕合并 |
| B 站稍后再看 | 在侧栏浏览和播放账号的稍后再看列表 |

具体能力及兼容要求以插件说明为准。

抖音关注读取完成后会进入软件内的勾选菜单，可搜索并选择文件夹导入。未开播、暂时取不到房间号的账号也可直接勾选导入，无需寻找直播间链接；导入后随状态刷新自动查找直播间。补充识别支持进度显示与停止后继续，不会自动播放。

[查看插件仓库](https://github.com/Lanpropro/DD_Monitor_Plugins) · [插件说明](docs/plugins.md)

## 下载

当前已发布版本 **1.1.4**，支持 **Windows 10 / 11 64 位**。

- **首次安装**　[下载安装版](https://github.com/Lanpropro/DD_Monitor_CE/releases/download/v1.1.4/DDMonitorSetup.exe) 并运行安装程序。
- **免安装使用**　[下载便携版 ZIP](https://github.com/Lanpropro/DD_Monitor_CE/releases/download/v1.1.4/DDMonitorCE-v1.1.4-exe.zip)，完整解压后运行 `DD监控室CE.exe`。
- **已有用户**　打开「设置 → 软件更新」。符合条件的 1.1.3 用户可优先下载增量包。基线不匹配或校验失败时回退到完整包。插件独立更新，提供匹配的增量包时也可按差异下载。

[查看 1.1.4 更新说明](docs/releases/RELEASE-v1.1.4.md) · [查看所有版本](https://github.com/Lanpropro/DD_Monitor_CE/releases)

macOS 源码适配版先运行 `setup-macos.command`，以后通过 `run.command` 启动。详见[Mac 安装与使用](docs/development/macos.md)及[兼容清单](docs/architecture/platform-compatibility.md)。

## 快速开始

1. 首次启动可以跳过登录和导入，在导览中用临时主播练习上墙、换位和查看弹幕。退出导览后临时主播会自动移除。
2. 打开「添加直播间」，粘贴一个或多个 B 站房间号或分享链接。点击空白格的添加按钮，从关注列表选取直播间。
3. 从「布局预设」选择排列方式，调好各路声音后保存直播间组合。观看其他平台时，到「设置 → 插件 → 插件商店」安装对应扩展。

想重看导览或了解新版变化，打开「设置 → 使用指南」。功能标记中，绿色表示新增，蓝色表示优化，橙色表示操作变化。

## 文档

[文档目录](docs/README.md) · [插件说明](docs/plugins.md) · [外观与皮肤](docs/features/skins.md) · [直播间组合](docs/features/room-presets-design.md) · [更新机制](docs/online-updates.md) · [开发与贡献](CONTRIBUTING.md)

可离线试用界面交互样例，并查看 Qt 外观对照。[界面控件图鉴与设计参考](docs/references/ui-control-library-draft.md)

## 贡献者

感谢所有为 DD监控室CE 贡献代码、修复问题和完善文档的朋友。

[![DD监控室CE 贡献者](https://contrib.rocks/image?repo=Lanpropro/DD_Monitor_CE)](https://github.com/Lanpropro/DD_Monitor_CE/graphs/contributors)

感谢 [Ding3L](https://github.com/Ding3L) 提出防熄屏需求并提供原始插件方案，功能已纳入软件本体。 [#327](https://github.com/Lanpropro/DD_Monitor_CE/issues/327)

想参与开发，请先阅读[贡献指南](CONTRIBUTING.md#第一次运行源码)。欢迎通过 [Issue](https://github.com/Lanpropro/DD_Monitor_CE/issues) 反馈问题，或提交 Pull Request 参与改进。

## 致谢与许可

本项目是 [DD监控室](https://gitee.com/zhimingshenjun/DD_Monitor_latest) 的二次开发版本，原作者为 [执明神君](https://space.bilibili.com/637783)。感谢 [blivedm](https://github.com/xfgryujk/blivedm) 的弹幕协议实现，以及 [BewlyCat](https://github.com/keleus/BewlyCat) 的界面设计参考。

项目采用 [GNU LGPL v2.1](LICENSE) 许可，第三方来源与声明见 [NOTICE](docs/NOTICE.md)。本项目为个人维护的第三方工具，与哔哩哔哩官方无关。
