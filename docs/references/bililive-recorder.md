# 录播姬录制架构参考

> 类型：参考 ｜ 状态：维护中 ｜ 适用版本：不适用 ｜ 更新：2026-11-30 ｜ 读者：维护者、贡献者

录播姬（BililiveRecorder）是以 B 站直播为主的独立录制工具。它的主要特点是在标准录制中解析并修复直播 FLV，再把数据写入文件。DD监控室CE 已有 FFmpeg 录制和基于分段的回放，更适合借鉴它对断流、时间戳和文件可读状态的处理。本文核对了官方资料与默认分支 `dev` 的固定提交 `7c223ae0`，验证范围为静态源码阅读。 [项目仓库](https://github.com/BililiveRecorder/BililiveRecorder) · [源码快照](https://github.com/BililiveRecorder/BililiveRecorder/commit/7c223ae0ca32fe96201d18b6558ad066f8082844) · [官方录制模式](https://rec.danmuji.org/user/modes/)

## 架构与技术栈

| 模块 | 职责 |
| --- | --- |
| `Core` | 管理多个房间。每个 `Room` 持有当前录制任务，决定开播、停止和重试。任务工厂按配置建立标准录制或原始数据录制任务。 |
| `Flv` | 将直播数据解析为 FLV 标签组，在管线内执行时间戳调整、头部处理、重复数据去除等规则，再由写入器按规则结果落盘。 |
| `WPF`、`Cli`、`Web` | Windows 桌面、跨平台命令行和 Web 管理入口复用同一套核心。所读提交的 WPF 使用 .NET Framework 4.7.2，CLI 与 ASP.NET Core Web 使用 .NET 10，FLV 库使用 .NET Standard 2.0。 |
| `ToolBox` | 本地 FLV 分析与修复复用 FLV 模块。桌面工具箱的转封装另用 FFmpeg，标准录制由项目自身的 FLV 管线完成。 |

[模块关系（解决方案）](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.sln) · [录制任务工厂](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recording/RecordTaskFactory.cs) · [核心框架配置](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/BililiveRecorder.Core.csproj) · [桌面项目](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.WPF/BililiveRecorder.WPF.csproj) · [CLI 项目](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Cli/BililiveRecorder.Cli.csproj) · [Web 项目](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Web/BililiveRecorder.Web.csproj) · [FLV 库](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Flv/BililiveRecorder.Flv.csproj) · [工具箱与 FFmpeg](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/README.md#feature)

## 一次录制怎样运行

1. **取流。** `RecordTaskBase` 按房间偏好选择可用编码和画质，向直播地址发起 HTTP 请求，只等响应头便开始读取响应流。每次新建录制任务走自己的取流流程，房间层负责是否继续录制。 [取流与连接](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recording/RecordTaskBase.cs#L287) · [房间重试](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Room.cs#L356)
2. **标准录制。** 网络读取和标签处理通过 `System.IO.Pipelines` 衔接。处理规则可以修正时间戳跳变、处理新音视频头、消除重复数据或要求切段。按时间、大小或手动触发切段。写入器随数据写入回写 FLV 的时长和关键帧位置，录制期间也允许播放器读取文件。画面在这条链路中保持源编码。 [标准录制任务](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recording/StandardRecordTask.cs#L95) · [自动分段](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recording/StandardRecordTask.cs#L276) · [规则顺序](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Flv/Pipeline/IProcessingPipelineBuilderExtensions.cs#L31) · [写入与索引](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Flv/Writer/FlvProcessingContextWriter.cs#L235)
3. **异常收尾与续录。** 规则可要求断开。任务结束时清理读写器并发出结束事件。房间仍在直播且允许自动录制时，可以刷新房间信息后新建任务，启动失败另走延时重试。标准解析遇到不支持的编码异常时，可以标记下次使用原始数据模式，后者直接写入收到的字节，不做解析或按时间和大小切段。 [标准录制收尾](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recording/StandardRecordTask.cs#L167) · [录制结束与重连](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Room.cs#L563) · [原始数据模式源码](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recording/RawDataRecordTask.cs#L56)
4. **文件与弹幕关联。** 录制会话和文件分别有开始／结束事件。同一会话可以产生多个文件，启用弹幕录制时按同名 XML 与视频文件关联。Webhook 文档另说明异步通知可能乱序。 [会话和文件事件](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Recorder.cs#L49) · [弹幕文件关联](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/BililiveRecorder.Core/Room.cs#L503) · [Webhook 文档](https://rec.danmuji.org/reference/webhook/)

## 对 DD监控室CE 和 DDCut 的参考

本体已有 `CaptureControl`、`RecordingManager` 和 FFmpeg 录制，默认复制源编码，再按录制配置封装。宿主也已有会话 ID、已封口分段快照和租约，插件可提供本地 HLS 可读索引。 [本体录制架构](../architecture/overview.md#7-关键数据流) · [录制参数](../../ddm/recording_output.py) · [录制服务 v1](../plugins.md#录制服务-v1配套开发接口)

| 场景 | 可借鉴的处理与验证 |
| --- | --- |
| 断流后续录 | 把取流失败、录制中断、前段封口和新任务启动分开记录。验证主动停止后不会重启，断流前已完成的片段仍能打开，恢复后清单能标出缺口。保留媒体时间与墙钟时间各自的含义。 |
| 时间戳回退或编码头变化 | 用离线样本覆盖时间戳归零／跳跃、编码参数变化、断流前后各段可解码和音画同步。再用真实问题房间核验。录播姬的修复规则面向 FLV 标签，不直接适用于本体 HLS 或 fMP4。 |
| 边录边看和切片 | 区分「正在写」「分段已封口」「索引已发布」「成品已落盘」。DDCut 仍通过现有索引和租约读取稳定片段，活跃尾段按现有规则处理。若以后补充关键帧定位，可用已可读的媒体范围标出快速切片的实际可落刀点。 |
| 文件级旁路数据 | 视频分段、弹幕和诊断都按会话／分段关联。切段或续录时验证弹幕不会重复写入或串到旧文件，发布和后处理以文件封口状态为准。 |

与 [biliup 录制与切片参考](biliup-recording.md) 互补。B 站 HLS、场次归档和素材引用关系仍以 biliup 作为对应参考。本次未运行录播姬、未进行实播或兼容性测试，也未引入上游代码。上游仓库附 GPL v3 许可证，本体仓库附 LGPL v2.1 许可证，直接复用代码需另行核对许可。 [录播姬许可证](https://github.com/BililiveRecorder/BililiveRecorder/blob/7c223ae0ca32fe96201d18b6558ad066f8082844/LICENSE) · [本体许可证](../../LICENSE)
