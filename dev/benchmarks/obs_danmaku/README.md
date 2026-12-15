# Windows 窗口采集与 GPU 弹幕验证

此工具在隔离窗口中切换软件本体的「OBS 窗口采集兼容」，不更改用户配置。测试使用静音本地绿色视频和合成文字。窗口会显示在底层，双屏专项会移动和最大化测试窗口。采集范围限于测试主窗口，输出为数字，不保存屏幕内容。

## 运行

需要 Windows、支持 D3D11 的显卡、MSVC x64、含 C++/WinRT 的 Windows SDK、本体开发依赖、libmpv 和 FFmpeg。进入 x64 Native Tools 命令提示符，激活项目开发环境，从仓库根目录运行。使用自己编译的文件和独立的输出目录。

```bat
set "SRC=%CD%\dev\benchmarks\obs_danmaku"
set "OUT=%CD%\work\obs-gpu-probe"
if not exist "%OUT%" mkdir "%OUT%"
call dev\build_danmaku_composition.cmd
pushd "%OUT%"
cl /nologo /O2 /EHsc /std:c++20 /I"%WindowsSdkDir%Include\%WindowsSDKVersion%cppwinrt" "%SRC%\capture.cpp" /link windowsapp.lib user32.lib d3d11.lib dxgi.lib
popd
set "DDM_NO_SAVE=1"
set "DDM_CHECK_MODE=offline"
set "DDM_QTQUICK_DANMAKU=1"
set "QT_QPA_PLATFORM=windows"
set "LOCALAPPDATA=%OUT%\isolated"
set "PYTHONPATH=%CD%\work\deps;%CD%;%PYTHONPATH%"
python dev\checks\bootstrap.py "%SRC%\probe.py" "%OUT%" --side 2
python dev\checks\bootstrap.py "%SRC%\probe.py" "%OUT%" --side 2 --screens
for %N in (1 2 3 4) do python dev\checks\bootstrap.py "%SRC%\probe.py" "%OUT%" --side %N --benchmark
```

双屏专项需要两个显示器。普通模式核对每格视频、GPU 后端和弹幕，另查追加、过滤、悬停、暂停、恢复、模拟设备错误后回退和重新开启。双屏模式另查控件遮挡、相邻格裁剪、最大化、全屏及退出。每阶段在布局稳定后提交一批弹幕，采两帧验证绿色像素、品红文字像素和横坐标变化。关闭合成层后验证无测试文字残留。不会检测每一帧的瞬时闪烁。

## 测量边界

- [probe.py](probe.py) 通过宿主设置切换后端。[合成控制](../../../ddm/video_danmaku_composition.py) 跟踪每条弹幕的图像和运动变化，[原生层](../../../tools/danmaku_composition/layer.cpp) 在原视频 HWND 上用 D3D11 上传新纹理，交由 DirectComposition 滚动。开发版从 `work/danmaku-composition` 加载本机编译的 DLL，发布构建由同一提交的源代码生成。开启兼容时如果组件缺失、初始化或绘制失败，当前格回退到原生 CPU 绘制，关闭再开启可重试。
- [capture.cpp](capture.cpp) 通过 Windows Graphics Capture 观察测试主窗口。每格输出两组数字，每组依次为视频像素数、文字像素数和文字横坐标均值。这不替代 OBS 客户端的预览和录制验收。
- [load.py](load.py) 在采集辅助进程结束后测量已提交弹幕的滚动阶段，通过模拟初始化失败选择原生绘制。依次运行原生绘制、GPU 合成、GPU 合成、原生绘制，每段约 3 秒。每格最多 6 条。记录进程 CPU 时间占一个逻辑核心的百分比、界面线程每秒百万周期数、进程最忙 GPU 引擎的利用率。未计入 DWM、OBS、文字生成和初始上传。短期结果只能用于对照，不能推断真实直播或整机功耗。
