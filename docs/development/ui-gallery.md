# Qt 控件截图与动效

> 类型：参考 ｜ 状态：维护中 ｜ 适用版本：1.1.x ｜ 更新：2026-12-29 ｜ 读者：插件作者、本体贡献者、设计与评审人员

[头像与按钮](#头像与按钮) · [搜索与选择](#搜索与选择) · [内容与反馈](#内容与反馈) · [页面与浮层](#页面与浮层) · [颜色与曲线](#颜色与曲线) · [动效演示](#动效演示)

按任务看图，再用图中的类名查[控件速查表](ui-contribution.md#控件速查)与[组件目录](ui-components.md#组件目录)。想看组合成页面的效果，直接跳到 [VUP 雷达宽窗与窄窗](../features/interface-design.md#整页示例)。

本页六组静态图由真实 Qt 控件在离屏环境以两倍分辨率组合绘制。标题、数据、头像和任务均为示例。菜单与对话框为了并排展示嵌入样板，实际窗口的锚点、遮挡、跨屏与键盘焦点需要另外验收。

## 头像与按钮

![头像与首字占位、纯图标和图文按钮、功能导航、工具栏、播放按钮与卡片](../assets/screenshots/design-atlas-actions.png)

| 看图找控件 | 在项目中怎么用 |
| --- | --- |
| `Avatar` | 左边有图，右边无图。两种状态都保留昵称和同样的头像空间。主播场景优先本人头像，示例中的项目标志用于工具入口 |
| `QToolButton`、`ActionButton` | 图标可单用，也可配动作名。用「打开监控室」之类的文案消除陌生图形的歧义。取消操作降低强调 |
| `NavigationButton`、`BarIconButton` | 前者用于导航和[工作区页头](../features/interface-design.md#工作区页头)，常态透明，悬停和键盘焦点分别反馈。后者用于紧凑工具，先核对支持的图标 |
| `TileButton` 系列 | 图中依次为 `PauseButton`、`VolumeButton`、`RefreshButton`、`DanmakuToggleButton` 和 `RecordingButton`。入口可用性和状态由播放业务决定 |
| `SettingsSurface` | 一组关联任务共用一张卡片。行末操作和任务同层，避免再给每行增加整块底板 |

[主体与动作的正反例](../features/interface-design.md#头像与操作图标) · [从宿主读取已加载头像](ui-contribution.md#头像与图文控件接入)

## 搜索与选择

![真实 Qt 搜索选择器。左侧展开带图片的主播列表，右侧输入电台，列表缩小但顶端原值未变](../assets/screenshots/design-atlas-search.png)

搜索「电台」时，顶部仍是原选择。按 Esc 保留原值，按 Enter 确认当前高亮项。先核对昵称、首字占位和实际头像，再试重名、无结果与键盘操作。

![开关、分段、下拉框、搜索选择器、字体选择与步进器的 Qt 对照](../assets/screenshots/design-atlas-select.png)

| 控件 | 适用条件与试用动作 |
| --- | --- |
| `ToggleSwitch` | 两个独立布尔偏好可以同时启用。鼠标与空格切换都应更新同一状态 |
| `SegmentedControl` | 互斥短选项适合并排，连续点按后只留最后一项。长文字或窄窗口改用选择器 |
| `SelectControl`、`SearchSelectControl` | 前者适合浏览，后者允许先缩小范围。选择项用稳定数据关联，搜索文字不覆盖已选值 |
| `FontSelectControl` | 选字体时同时给一段真实比例的预览文字，检查缺字和长名称 |
| `StepperControl` | 适合有单位、步长和上下限的输入。按住加减、手动输入、触及边界后检查结果 |

## 内容与反馈

![真实 Qt 页头、标题与提示、长文字省略、详情按钮、数值滑块和下载进度](../assets/screenshots/design-atlas-feedback.png)

- `page_header` 组合 `TitleLabel` 和 `HintLabel`。页头讲任务，说明讲条件，避免重复标题。
- `ElidedLabel` 允许过长标题省略，另提供完整文本。`DisclosureButton` 让用户在展开前看到摘要与方向。
- `SettingsSlider` 搭配 `SettingsValueLabel` 说明实时数值与单位。`SettingsProgressBar` 旁写明任务、进度和结束结果。只读进度无需模拟按压。

## 页面与浮层

![真实 Qt 页签、正文切换、快捷和播放菜单、停止录制确认对话框](../assets/screenshots/design-atlas-pages.png)

- `SlidingTabs` 组织平级页面，`SettingsStack` 承载切换的正文。标题、当前选择与返回位置要对应。
- `AnimatedMenu` 展示当前对象的操作。播放格内的 `PlaybackSettingsMenu` 还需要相应宿主与材质。菜单靠边时检查方向和 Esc 收起。
- `AnimatedDialog` 用于需要当场决定的操作。写出受影响的对象与后果，例如停止录制后已录片段是否保留。危险操作不要把破坏性选项设成误按回车就触发的默认动作。

## 颜色与曲线

![Qt 弹幕选色和缩放曲线。左侧可见颜色预览与色值，右侧可见控制点、坐标和重置](../assets/screenshots/design-atlas-advanced.png)

`ColorDialog` 可同时比对预览、预设与精确色值，取消后还原。`ScaleCurveControl` 让用户直接调整曲线，保留单位、端点与重置入口。用黑场、亮场和长文本验证弹幕可读性。

## 动效演示

三段 GIF 是 Qt 控件在示例页面上的离屏取样。每 10 毫秒取一帧，按 25 帧每秒编码，均以**四分之一速度**循环播放。方便检查方向和形变，实际手感请在原生控件库体验。不能播放时看上面的静态图和[开关分帧](../assets/screenshots/design-switch.png)。

### 开关、分段与加号

![开关滑动回弹，分段滑块切换，加号变为关闭按钮再反向恢复](../assets/screenshots/design-motion-controls.gif)

开关先响应，指示器跟随。分段示例显式启用滑动。关注栏的 `AddRoomButton` 顺时针转 45° 变成 ×，同一位置可表达收起。这里仅展示按钮，未打开真实添加面板。

### 设置切页

![观看偏好在播放、弹幕和提醒之间切换。顶部标题稳定，正文移入并显现](../assets/screenshots/design-motion-pages.gif)

观察 `SettingsStack` 的正文和页头。切换时原来的位置仍然容易找到，快速反向操作后检查是否留下旧内容。动图中的「观看偏好」是为演示制作的组合。

### 按钮反馈

![控件库按钮依次悬停、按下与释放。次操作浮现淡底，主操作变色，纯文本悬停变蓝](../assets/screenshots/design-motion-buttons.gif)

「刷新全部页面」「立即刷新」「加载全部」来自[控件库试样](../../dev/control_library/text_buttons.py)。依次看淡底、主要按钮与无底纯文本。按下时只缩小绘制，不挤动相邻操作。这里不触发业务刷新，也不演示提交后的等待。两种样式在[目录](../../dev/control_library/index.py)中标为 `prototype`，插件不能直接依赖这些试样类。

### 更多实装样例

- 逐项查找[场景与源码对照](../references/ui-control-coverage.md)，另有[设置与播放格长图](../references/ui-control-library-qt.png)、[头像和附加控件](../references/ui-control-library-qt-extra.png)、[应用场景截图](../references/ui-control-library-qt-application.png)。
- 下载完整仓库后可打开[离线控件图鉴](../references/ui-control-library.html)。在原生工具按[动效表](ui-contribution.md#动效对照表)中的中文名搜索，用同一组动作比较正常播放、中途反向和禁用动画。
- 提交新控件时标明实装、试样或设计示例。配图优先真实 Qt、可公开素材与无账号数据。用同尺寸截图展示默认、悬停、焦点、禁用和选中等相关状态。动态变化再附短演示。
