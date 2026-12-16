# 性能基准

从仓库根目录执行，需要开发依赖和 Windows 图形环境。

| 工具 | 测量范围 |
| --- | --- |
| [benchmark_notice_motion.py](benchmark_notice_motion.py) | 屏幕外连续三批、每批三张开播提醒。记录首绘、入退场进度、位置、收回时间与界面线程单核占用 |
| [benchmark_danmaku_frames.py](benchmark_danmaku_frames.py) | 可见四格弹幕绘制间隔与定时精度对照，会显示窗口 |
| [benchmark_video_danmaku_render.py](benchmark_video_danmaku_render.py) | 本地生成测试视频，对照 raster 与 Quick 的帧回调和进程 CPU 时间 |
| [OBS 窗口采集兼容](obs_danmaku/README.md) | 在已有视频子窗口上合成滚动文字，用 Windows 窗口采集逐格验证像素、跨屏与全屏，并对照原生绘制负载 |

```powershell
python dev/benchmarks/benchmark_notice_motion.py
python dev/benchmarks/benchmark_notice_motion.py --software-load
python dev/benchmarks/benchmark_danmaku_frames.py --seconds 3
python dev/benchmarks/benchmark_video_danmaku_render.py --backend quick --seconds 3
```

通知基准使用本地测试数据与 Windows 原生窗口，需要开启系统动画。每批先关闭首张，再关闭剩余两张。每个时间点以该批创建开始为零点，单位毫秒。软件负载选项连续绘制三张 SC，让界面线程保持忙碌，每批绘制约 5 毫秒后交还事件循环。用输出中的 `gui_cpu_percent` 检查单个线程的实际负载。该工具不会自行施加 GPU 压力，外部测量时用 `start` 和 `seconds` 对齐同机单调时钟。

这些工具测量 Qt 回调和进程工作量，不证明 DWM 的最终呈现帧率，也不替代真实直播验收。它们不在默认检查套件内。
