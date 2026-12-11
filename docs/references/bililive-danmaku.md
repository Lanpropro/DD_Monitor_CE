# 弹幕姬与直播切片工作流参考

> 类型：参考 ｜ 状态：维护中 ｜ 适用版本：不适用 ｜ 更新：2026-11-30 ｜ 读者：维护者、贡献者

## 切片作者的实际做法

据维护者提供的访谈截图，一位做 ASMR 切片的 UP 主会先看直播画面是否自带弹幕框，再决定怎么录。

| 输入画面 | 使用的录制工具 | 后期 |
| --- | --- | --- |
| 自带弹幕框 | 录播姬 | 通常用剪映 |
| 没有弹幕框 | OBS | 通常用剪映 |

这是一位作者自述的流程。截图未说明主播侧具体用的弹幕组件、OBS 场景来源和叠加方式、音轨设置或剪映导入参数。下文的弹幕姬仓库由维护者另行提供，作为弹幕展示参考。 [录播姬录制架构](bililive-recorder.md) · [OBS 场景与来源](https://obsproject.com/kb/Sources-Guide)

## 弹幕姬的实现

静态阅读 `copyliu/bililive_dm` 默认分支 `master` 的固定提交 `faa59638`。桌面端由 C#、WPF 和 .NET Framework 4.6.1 构成。相关源码可分成接收、展示和插件接口三个部分。 [上游源码快照](https://github.com/copyliu/bililive_dm/commit/faa59638fa42f534206863768ce20da3346e01c2) · [桌面项目配置](https://github.com/copyliu/bililive_dm/blob/faa59638fa42f534206863768ce20da3346e01c2/Bililive_dm/Bililive_dm.csproj#L56) · [官网](https://www.danmuji.org/)

| 模块 | 已核对的职责 |
| --- | --- |
| `BiliDMLib` | 接收 B 站直播间的消息，把弹幕等事件传给上层。普通接收器与开放平台接收器都接入同一个主窗口处理入口。 |
| `Bililive_dm` | 主窗口处理接收事件，按配置把消息送到侧边弹幕窗、桌面滚动弹幕或启用的插件。源码另有日志落盘入口。 |
| `BilibiliDM_PluginFramework` | 用 `DanmakuModel` 和 `DMPlugin` 给扩展提供消息类型、弹幕、连接和断开事件。 |

[B 站消息接收](https://github.com/copyliu/bililive_dm/blob/faa59638fa42f534206863768ce20da3346e01c2/BiliDMLib/DanmakuLoader.cs#L258) · [开放平台消息接收](https://github.com/copyliu/bililive_dm/blob/faa59638fa42f534206863768ce20da3346e01c2/BiliDMLib/OpenDanmakuLoader.cs#L213) · [消息分发](https://github.com/copyliu/bililive_dm/blob/faa59638fa42f534206863768ce20da3346e01c2/Bililive_dm/MainWindow.xaml.cs#L749) · [弹幕展示](https://github.com/copyliu/bililive_dm/blob/faa59638fa42f534206863768ce20da3346e01c2/Bililive_dm/MainWindow.xaml.cs#L1223) · [插件事件](https://github.com/copyliu/bililive_dm/blob/faa59638fa42f534206863768ce20da3346e01c2/BilibiliDM_PluginFramework/DMPlugin.cs#L74)

## 对 DD监控室CE 和 DDCut 的参考

- **按素材里的弹幕状态选择录制方式。** 如果弹幕框已合成进源画面，直接录流就会保留它。如果源画面没有弹幕框，而成片需要看到弹幕，就要另做画面合成，或把弹幕作为独立数据交给后期。整理素材时区分这两类，避免二次叠加。
- **复用同一房间的弹幕数据。** 弹幕姬的接收、渲染与插件事件是可分别参考的职责。本体已有按房间共享订阅及向录制会话转交消息的接口。将来若补带弹幕的切片输出，候选数据应沿用现有房间和会话边界，并随选区校对首条、末条弹幕时间和断流缺口。 [本体录制服务](../plugins.md#录制服务-v1配套开发接口)
- **把剪辑软件导入作为交付检查。** 若做这一工作流的后续验证，先用真实素材分别确认源画面自带弹幕和另行合成弹幕两类片段，再核对片段能否在剪映中导入、拖动和正常播放，确认音画同步及目标弹幕状态。访谈用于明确验证场景，当前记录的技术结论来自静态源码阅读。
