# Windows 窗口采集与 GPU 弹幕验证

此工具仅用于开发验证。软件本体不会加载这里的 DLL，也不更改用户的兼容开关。测试使用隔离配置、静音本地绿色视频和合成文字。窗口会显示在底层，双屏专项会移动和最大化测试窗口。采集范围限于测试主窗口，输出为数字，不保存屏幕内容。

## 运行

需要 Windows、支持 D3D11 的显卡、MSVC x64、含 C++/WinRT 的 Windows SDK、本体开发依赖、libmpv 和 FFmpeg。进入 x64 Native Tools 命令提示符，激活项目开发环境，从仓库根目录运行。使用自己编译的文件和独立的输出目录。

```bat
set "SRC=%CD%\dev\benchmarks\obs_danmaku"
set "OUT=%CD%\work\obs-gpu-probe"
if not exist "%OUT%" mkdir "%OUT%"
pushd "%OUT%"
cl /nologo /O2 /LD /EHsc /std:c++17 "%SRC%\layer.cpp" /link dcomp.lib d3d11.lib dxgi.lib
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

双屏专项需要两个显示器。普通模式核对每格视频和弹幕，双屏模式另查控件遮挡、相邻格裁剪、最大化、全屏及退出。每阶段在布局稳定后提交一批弹幕，采两帧验证绿色像素、品红文字像素和横坐标变化。关闭合成层后验证无测试文字残留。不会检测每一帧的瞬时闪烁。

## 测量边界

- [probe.py](probe.py) 复用宿主播放器、轨道分配和文字栅格化，阻止测试进程创建独立 Quick 窗口。[composition.py](composition.py) 将同一批位图与轨道位置交给 [layer.cpp](layer.cpp)，每格绑定原视频 HWND，用 D3D11 上传纹理并提交 DirectComposition 位移动画。测试只用不透明弹幕，未接入持续消息增删、设备丢失恢复和运行时自动回退。
- [capture.cpp](capture.cpp) 通过 Windows Graphics Capture 观察测试主窗口。每格输出两组数字，每组依次为视频像素数、文字像素数和文字横坐标均值。这不替代 OBS 客户端的预览和录制验收。
- [load.py](load.py) 在采集辅助进程结束后测量已提交弹幕的滚动阶段，依次运行原生绘制、GPU 合成、GPU 合成、原生绘制，每段约 3 秒。每格最多 6 条。记录进程 CPU 时间占一个逻辑核心的百分比、界面线程每秒百万周期数、进程最忙 GPU 引擎的利用率。未计入 DWM、OBS、文字生成和初始上传。短期结果只能用于对照，不能推断真实直播或整机功耗。
