# 本体与插件界面贡献指南

> 类型：指南 ｜ 状态：维护中 ｜ 适用版本：1.1.x ｜ 更新：2026-12-29 ｜ 读者：插件作者、本体贡献者、评审者

准备提交界面 PR 时，先选入口，再找现成控件，最后验证状态与退出路径。需要解释布局、配色和取舍时，见[界面设计](../features/interface-design.md)。

## 本页导航

[选择接入方式](#选择接入方式) · [获取控件库](#获取控件库) · [看图选控件](ui-gallery.md) · [控件速查](#控件速查) · [工作区页头](#工作区页头按钮) · [主播头像](#头像与图文控件接入) · [接入示例](#接入示例) · [动效对照表](#动效对照表) · [提交前验收](#提交前验收)

## 选择接入方式

| 要贡献的功能 | 本体 PR | 独立插件 |
| --- | --- | --- |
| 一项偏好 | 在所属设置模块中复用现有表单、保存入口 | 用 `context.setting` / `set_setting` 管理插件自己的值 |
| 当前房间的一次操作 | 优先扩展现有格内菜单 | 先看 `tile_actions(tile)`。返回文字和回调，长任务不要阻塞菜单回调 |
| 常驻的格内工具 | 由格子分配底栏空间、处理房间切换 | 用 `register_tile_control`。单一平台可探测 `register_platform_tile_control` |
| 搜索、挑选内容 | 复用现有关注栏及筛选行为 | 用 `register_sidebar_page` 和 `on_filter`。注销后插件负责清理页面 |
| 需要完整页面的任务 | 复用中央内容区的切换与返回 | 功能中心入口用 `register_workspace_control`。显示页面用 `show_workspace`，分别检查返回值 |

**本体**从 `develop` 开功能分支。视觉控件放在所属 UI 模块，业务协调放到对应功能模块。不要把播放器、账号和持久化逻辑放进通用按钮。

**插件**在[独立插件仓库](https://github.com/Lanpropro/DD_Monitor_Plugins)的 `plugins/<插件ID>/` 开发。新平台从[本体模板](../../plugins_user/_template_platform)复制到独立目录。先读[插件接口](../plugins.md)，核对最低宿主版本和公开能力。本地安装副本仅用于联调。跨仓改动分别注明依赖、合入顺序和旧宿主行为。

### 获取控件库

**完整源码中已经包含控件库和动效实验室。** 开发插件无需另找控件压缩包，也无需从已安装的 EXE 提取资源。在 [本体 develop 分支](https://github.com/Lanpropro/DD_Monitor_CE/tree/develop)下载完整源码，联调时再核对目标宿主版本。

| 目的 | 从哪里开始 |
| --- | --- |
| 只看效果 | 打开 [Qt 截图和慢放 GIF](ui-gallery.md)，不需要启动程序 |
| 在浏览器里试交互 | 本地打开 [ui-control-library.html](../references/ui-control-library.html)。保留相邻的 JS、CSS、图片与子目录，单存 HTML 会丢失资源 |
| 看真实控件、对照参数和源码 | 按下面的两个 Windows 入口打开工具。其实现位于 [dev/control_library](../../dev/control_library) 和 [dev/motion_lab](../../dev/motion_lab) |
| 在插件里复用 | 从目标宿主的 [ddm.ui](../../ddm/ui/__init__.py) 导入可用控件。不要把整份 `ddm`、`dev`、控件库或宿主配置打进插件 ZIP |
| 提交新的设计 | 先查现有控件及[参考记录](../references/ui-control-library-draft.md)。PR 中附必要的截图或短动图，注明新增依赖与许可。只有开发工具本身有改动时，才随对应 PR 提交工具变更 |

安装版用户在宿主中使用插件即可。原生预览工具是源码开发入口，具体控件与能力按目标宿主检查。网页中的交互是设计对照，不能据此判断宿主已经导出某个类。

### 先看实物

在已完成[源码环境准备](../../CONTRIBUTING.md#第一次运行源码)的 Windows 项目根目录分别运行以下命令。

```powershell
.\控件库.cmd
.\动效实验室.cmd
```

两个入口打开同一套 Qt 工具的不同视图。前者查看控件、图标和实际使用位置，后者比较动效。命令行等价入口为 `.\run.cmd --control-library` 和 `.\run.cmd --motion-lab`。

例如要给插件选画质，先在控件库找「直播源格式」和「本机解码方式」，试试三个短选项与一串长选项分别占多宽。再用方向键切换，按 Esc 取消下拉。最后在真实插件页检查弹窗位置和焦点。

| 看到的内容 | 如何判断能否使用 |
| --- | --- |
| [公共导出](../../ddm/ui/__init__.py)中的通用控件 | 确认目标宿主确实包含该导出，再从 `ddm.ui` 导入。旧宿主缺少必要能力时说明升级要求 |
| 播放、账号、导航等业务组件 | 先查[宿主边界](../architecture/ui-boundaries.md)。导出了类也可能需要专用上下文、信号或播放器 |
| [控件库索引](../../dev/control_library/index.py)中的参考和试样 | 例如「纯文本按钮」标记为 `prototype`。可比较外观和操作，不要从 `dev` 导入或把试样随插件打包 |

## 控件速查

按图选择 [头像与按钮](ui-gallery.md#头像与按钮) · [搜索与选择](ui-gallery.md#搜索与选择) · [内容与反馈](ui-gallery.md#内容与反馈) · [页面与浮层](ui-gallery.md#页面与浮层) · [颜色与曲线](ui-gallery.md#颜色与曲线)。

下表中的本体控件和辅助函数从 `ddm.ui` 导入，Qt 原生的 `QToolButton` 从 `PySide6.QtWidgets` 导入。图中从上到下依次是 `ToggleSwitch`、`SegmentedControl`、`SelectControl`、`StepperControl` 和 `SettingsSlider`。底部的下载任务将 `SettingsProgressBar` 与取消操作放在一起。

![Qt 控件速查，左深色右浅色，包括开关、分段、下拉、步进、滑块和进度](../assets/screenshots/design-controls.png)

| 用户意图 | 推荐入口 | 选择与接线 |
| --- | --- | --- |
| 识别主播、确认选择 | `Avatar`、`circular_pixmap` | 头像旁保留昵称，重名补房间号。看[接入示例](#头像与图文控件接入)与[整页效果](../features/interface-design.md#整页示例) |
| 触发一次操作 | `ActionButton` | 用「刷新列表」「取消下载」等动作名。点击后如果需要等待，显示进度并防止重复提交 |
| 开启或关闭 | `ToggleSwitch` | 用 `toggled(bool)`。构造参数提供无障碍名称，可见行标题另放。一次性操作不要做成开关 |
| 少量互斥选项 | `SegmentedControl` | 传一组稳定的字符串键和显示名。读 `value()`，监听 `valueChanged(str)`。窄窗容不下时考虑下拉 |
| 长列表或可搜索选项 | `SelectControl`、`SearchSelectControl`、`FontSelectControl` | 选项数据与显示名分开。弹层搜索和高亮不等于确认选择。Esc 取消后检查原选项 |
| 精确步进或连续调节 | `StepperControl`、`SettingsSlider`、`SettingsValueLabel` | 步进器包裹现有数值编辑器。滑块旁显示值与单位。昂贵操作避免在每次移动时重建整页 |
| 标题、补充说明、长名称 | `TitleLabel`、`HintLabel`、`ElidedLabel`、`page_header` | 长说明换行，长名称可省略并提供全文。关键信息不只放悬停提示 |
| 卡片、详情、进度 | `SettingsSurface`、`DisclosureButton`、`SettingsProgressBar` | 纯色卡片按需设置 `settingsSolid`。进度条旁另写任务名、进度或失败原因 |
| 选色、缩放曲线 | `ColorDialog`、`ScaleCurveControl` | 区分预览和确认。取消时恢复原值。曲线计算沿用宿主规则 |
| 工具栏、导航、播放 | `BarIconButton`、`NavigationButton`、`TileButton` 系列 | 先核对支持的图标种类和业务依赖。插件功能中心按契约提交带透明底图标的 `QToolButton` |
| 菜单与切页 | `AnimatedMenu`、`AnimatedDialog`、`SlidingTabs`、`SettingsStack` | 根据 Qt 宿主选择。播放格锚定菜单另查 `PlaybackSettingsMenu` 能力 |

更多控件、实现文件、图标归属与材质用法见[共用界面组件](ui-components.md)。已有图标先查同功能按钮，新增图标需核实许可、保留来源，在浅色、深色和禁用态下辨认轮廓。纯图标按钮提供可访问名称和工具提示。

## 接入示例

### 本体和插件都能复用的表单

下面是一个可以放进现有 Qt 页面的筛选行。调用方传入保存函数，适用于目标宿主已提供 `SegmentedControl` 的情况。界面使用稳定键，文案可以改变。

```python
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget
from ddm.ui import SegmentedControl


def build_filter_row(parent, initial, on_change):
    options = [('all', '全部'), ('live', '直播中'), ('offline', '未开播')]
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(QLabel('直播状态', row))
    layout.addStretch()
    value = next((key for key, _ in options if key == initial), 'all')
    choice = SegmentedControl(options, value, row)
    choice.setAccessibleName('直播状态')
    choice.valueChanged.connect(on_change)
    layout.addWidget(choice)
    return row
```

本体页面把自身的状态更新函数作为 `on_change` 传入。插件页面可在已取得 `context`、`page` 和页面布局 `layout` 的 GUI 线程中这样接线。

```python
row = build_filter_row(
    page,
    context.setting('status_filter', 'all'),
    lambda value: context.set_setting('status_filter', value),
)
layout.addWidget(row)
```

示例只保存筛选偏好，实际列表仍由页面根据选项更新。初始化先设值、后连接，避免打开页面就写配置。后续用代码同步值也可能触发信号。只想还原界面时可用 `QSignalBlocker` 包住对应控件。让页面销毁时释放相关回调。

有搜索框时复用 `ddm.search.matches_query(text, query)`。覆盖中文、全拼、首字母、英文与数字 ID、多词组合、空查询和零结果。检查原有分类、排序与选中项。不要对弹幕正文、昵称编辑或 URL 做拼音转换。见[搜索框约定](ui-components.md#搜索框统一约定)。

### 工作区页头按钮

按[页头状态对照图](../features/interface-design.md#工作区页头)，在工作区的标题右侧放置两个 `ddm.ui.NavigationButton`。这里的 `header` 是已有的水平布局，`self` 是工作区页面，`open_settings` 负责打开已注册的设置页。

```python
from ddm.ui import NavigationButton

settings = NavigationButton('显示设置', 'settings', self)
settings.clicked.connect(self.open_settings)
header.addWidget(settings)

close = NavigationButton('返回画面墙', 'close', self)
close.clicked.connect(self.close)
header.addWidget(close)
```

构造时的文字会同时用作工具提示和可访问名称。保留控件默认的点击区、透明背景、悬停反馈和键盘焦点。避免额外套用 `IconButton` 样式或再绘制一层圆框。独立设置窗口由宿主提供标题栏和关闭键。

验收时先悬停、移开，再用 Tab 和 Shift+Tab 往返切换焦点。空格打开设置，关掉设置后仍能操作当前页面。空格触发细叉时应只关闭工作区并恢复画面墙。

### 头像与图文控件接入

**先判断用户在认谁，再判断他要做什么。** 主播行、通知、下拉选择和已选摘要优先复用头像，旁边保留昵称。常见工具可只放图标，关键操作用「图标＋文字」。同名、缺图及批量操作见[图文正反例](../features/interface-design.md#头像与操作图标)。

![有头像的搜索列表。输入电台后只剩匹配项，当前值保持不变](../assets/screenshots/design-atlas-search.png)

| 手里已有的数据 | 怎样接入 |
| --- | --- |
| 当前格子 | 支持时调用 `context.room_presentation(tile)`，读取房间信息与缓存的 `pixmap`。房间变化时重新绑定 |
| B 站关注列表 | 在 GUI 线程按需取一次 `context.local_bili_account()`，用本次 `generation` 调用 `context.local_bili_avatars`。返回头像表按**房间号字符串**索引。只包含宿主已加载的图像 |
| 插件自己的多平台列表 | 按平台和房间标识查自己的可用图像。平台角标表达来源，主播头像表达身份。平台关注卡片品牌可查 `room_card_branding` |
| 功能中心入口 | 按[插件接口](../plugins.md)提交带透明底图标的 `QToolButton`，保留提示与无障碍名称。图标来自插件自己的合规资源，卸载时注销入口 |

下面的函数适用于已提供 `Avatar` 与图文搜索的宿主。调用方传入小型 B 站候选列表，每项为 `(房间号, 显示名)`，重名时在显示名里补充可辨认的信息。模板中的 `context` 指当前插件上下文。

```python
from PySide6.QtGui import QIcon
from ddm.ui import Avatar, SearchSelectControl


def build_room_picker(parent, context, rooms):
    picker = SearchSelectControl(parent, placeholder='搜索主播', show_icons=True)
    picker.setAccessibleName('选择直播间')
    get_account = getattr(context, 'local_bili_account', None)
    get_faces = getattr(context, 'local_bili_avatars', None)
    account = get_account() if callable(get_account) else None
    faces = {}
    if account and callable(get_faces):
        _, faces = get_faces(account['generation'])

    for index, (room_id, name) in enumerate(rooms):
        key = str(room_id)
        label = name or f'房间 {key}'
        face = Avatar(label, index, size=32, parent=picker)
        face.hide()
        if key in faces:
            face.set_pixmap_image(faces[key])
        picker.addItem(QIcon(face.grab()), label, key)
        face.deleteLater()
    return picker
```

`Avatar` 默认显示首字，空图会保留现有内容。示例为每个候选创建独立占位，取图后释放。取值读 `picker.currentData()`，避免按昵称或筛选后的行号操作。短列表用 `SelectControl` 时，在添加选项和第一次打开之前设置 `setProperty('showItemIcons', True)`。图标加文字用 `addItem(QIcon, 显示名, 稳定标识)`。图文搜索能力缺失时按最低版本说明处理，缺少头像快照接口仍可显示首字。

**大名册不要为每行创建控件。** 例如 VUP 雷达有数千行时，用列表模型保存标识和状态，由视图委托绘制可见行。先显示占位，复用快照，图像到达后只更新相关行。不要在滚动、绘制或每一行中重复读取整份头像表，也不要为补图按整份名册请求平台。头像加载与开播轮询分开。

- 换账号后丢弃旧快照和已生成的图标，重新构建候选。复用行换人时先换回正确的占位。给已有头像传空图无法清除上一位的图像。
- 异步结果返回时核对账号代次、平台、房间标识和本次请求，失效就忽略。Qt 图像与界面更新留在 GUI 线程。卸载后不再访问旧上下文。
- 给纯图标按钮设置 `setToolTip` 和 `setAccessibleName`。例如「复制房号」明确复制对象，头像仅用于识别时由所在行提供可访问名称。避免在每个头像上重复创建相同的点击目标。

详见[本体头像实现](../../ddm/avatar_widgets.py)、[选择器](../../ddm/ui/select.py)与[插件上下文](../../ddm/plugin_types.py)。

### 插件放进格子后

以「某平台独有的字幕选项」为例。只需偶尔操作时先用菜单。确需常驻时，沿用[格子内控件扩展](../plugins.md#格子内控件扩展)，依次检查以下环节。

1. 工厂用 `TileControlContext.parent` 挂载控件，返回 `TileControl` 并声明最小、期望宽度。空间不足由宿主决定是否隐藏容器。
2. 每次 `set_room(room)` 先解除旧房间的监听和计时。空格或平台不匹配就隐藏。显隐改变后调用 `invalidate_layout()`。不要按换台次数重复注册。
3. 后台取数据，回到 GUI 线程再画。检查请求是否仍属于当前房间和本次加载。快速从 A 切到 B 又回到 A，第一次 A 的旧结果也不能覆盖新请求。
4. 交互期间按需报告 `interaction_active()`。移除格子或卸载时通过 `shutdown()` 停止回调。不要在卸载后继续调用旧 `context`。

中央工作区则用 `context.show_workspace(page)`。用户取消横屏切换、接口不可用或调用返回 `False` 时停止本次进入流程。退出页面与取消后台任务应区分处理。支持竖屏后才声明对应参数。详见[嵌入主界面的功能页](../plugins.md#嵌入主界面的功能页)。

## 动效对照表

先看[真实 Qt 慢放与试样](ui-gallery.md#动效演示)，再到实验室按下表的**中文名称**查找。参数是[默认配置](../../ddm/motion_profile.py)中的参考值，随源码更新。插件优先使用已有控件的行为，不依赖实验室配置文件，也不直接修改全局动画参数。

| 实验室样例 | 默认参考 | 实现与观察点 |
| --- | --- | --- |
| 播放控件按压 | 120 ms、缩至 97% | 只改变绘制，移出后释放不应触发动作 |
| 添加按钮旋转 | 160 ms、45° | 「关注」旁的＋转为 ×。反向时从当前角度继续，关闭后还原 |
| 设置神灯 | 开 220 ms、关 208 ms | 从入口展开并原路收回，检查首尾帧与真实窗口的交接。动画时长不含启动等待 |
| 醒目留言抽屉 | 200 ms | 打开后主体仍可定位，关闭后焦点与输入可继续使用 |
| 开关回弹 | 250 ms | `ToggleSwitch`。鼠标与键盘得到同一个值。动作中途隐藏后不应留下半开的开关 |
| 滑动分段 | 响应时间 500 ms、阻尼比 0.84 | `SegmentedControl`。滑动默认关闭。开启后使用弹簧参数，实际停稳时长会变。连续选三项只保留最后的选择 |
| 设置切页 | 150 ms、位移 8 | `SettingsStack.show_page(index, animate=True)`。只让内容过渡。检查快速连点、键盘切页与滚轮 |
| 标签切换 | 160 ms、位移 16 | `SlidingTabs`。检查指示器和内容是否指向同一页 |
| 对话框上移、菜单入场 | 均 160 ms，位移分别为 20、8 | `AnimatedDialog`、`AnimatedMenu`。靠近屏幕边缘时检查菜单方向，关闭后不留透明拦截层 |
| 主题波纹 | 360 ms | 宿主负责切换。换色后刷新自绘内容，不重建播放器 |
| 布局预设、格内替换 | 展开／收起分别为 200／160 ms、140／100 ms | 对照相应宿主面板。检查在展开一半时收回，原按钮仍可用 |
| 画面换位试样 | 仅实验室 | 观察不同响应与阻尼的手感。不能据此判定真实视频换位已采用相同动效 |

![Qt 开关单击与空格切换的分帧对照](../assets/screenshots/design-switch.png)

分别观察正常完成、中途反向操作、关闭系统动画这三种情况。检查最终值、焦点、滚动位置与点击区域。涉及本体内置动效时对照[窗口与页面](../../ddm/motion.py)、[选择控件](../../ddm/ui/selection.py)和[实验室目录](../../dev/motion_lab/catalog.py)。实验室参数只用于对照，开发版的本机调参不能证明发布包使用了同一组值。

## 提交前验收

| 场景 | 检查方法 | 应看到的结果 |
| --- | --- | --- |
| 外观与布局 | 切换深浅色与横竖屏，在 100%／150%／200% 缩放下检查窄窗和长名称 | 文字清晰，焦点可见，内容不重叠，浮层不越屏 |
| 身份与图片 | 同名、无图、慢图、切换账号、快速滚动、改变排序、批量选择 | 头像和目标一致，首字占位不挤动行高。纯图标可读，批量操作能复核人数与对象 |
| 输入与动效 | 鼠标按下后移出再松开，用 Tab、空格、方向键、Esc 操作，关闭动画后连续切换 | 没有误触或重复写入，退出后可继续操作 |
| 数据与退出 | 空列表、加载中、失败重试、切房、切页、卸载后旧请求返回 | 结果不串房，任务状态有归属，退出后没有残留窗口或回调 |
| 播放相关 | 原生窗口、画中画、跨屏、进入及退出全屏 | 控件仍可操作，视频和声音按原约定继续或恢复 |

按实际改动选测。先完成[贡献指南的最小检查](../../CONTRIBUTING.md#提交前最小检查)，再按[验证指南](testing.md)补专项。例如共用控件可运行 `python dev/run_checks.py --script selfcheck_ui_components`。实验室改动用 `.\run.cmd --check-motion-lab` 同时检查原生动效和控件库。纯文档运行 `python dev/selfcheck_documents.py`，无需启动主程序。

独立插件在插件仓库按其贡献指南运行 `python tools/build_plugins.py` 和 `python tests/check_packages.py --host ../DD_Monitor_CE`，注明所测宿主版本。实际产品从本体根目录 [run.cmd](../../run.cmd) 验收。试样、离屏回归、原生窗口与真实播放分别记录。涉及卡顿时附上实际操作阶段与耗时依据。

### 可复制到 PR 的说明

```text
用户要完成的任务与入口：
作用范围（格子／房间／插件／全局）：
复用的控件、图标与动效样例：
头像与图标来源、同名与缺图处理、纯图标的可访问名称：
选择的对象、数量与操作后果如何在界面中确认：
新增控件的原因或与原行为的差异：
状态归属、返回路径、旧请求与卸载处理：
最低宿主能力、旧版行为、相关仓库及合入顺序：
复现步骤、预期结果与实际结果：
检查命令、环境、截图或短录屏：
未覆盖的场景与待确认项：
```

删除不适用的行。图片与录屏使用独立测试数据，遮去账号、弹幕隐私、密钥和本机路径。视觉问题附同尺寸的前后对照。时序问题写明从哪一步开始、哪一步结束。
