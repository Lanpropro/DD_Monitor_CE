# 插件接口

> 类型：参考 ｜ 状态：维护中 ｜ 适用版本：1.1.x ｜ 更新：2026-12-29 ｜ 读者：插件作者

`context.retain_media_source(factory, prepared)` 将插件已准备的二进制媒体读取器交给播放器，返回随机路径的本机回环 HTTP 地址。读取器实现 `read(size)`、幂等 `close()`，可选 `network_speed()`；`factory(cancelled)` 为录制等额外消费者创建独立读取器，不共享消费位置。插件负责协议、分片和复用，宿主负责 HTTP 交付及停止生命周期。播放器切档、停止或插件卸载时关闭读取器；取消后未使用的地址也会清理。该接口不读取账号配置。

`context.ffmpeg_executable()` 返回宿主录制功能所用的 FFmpeg 路径。平台的 `play_url`、`preview_url` 可声明 `cancelled` 回调，后台取流器会传入取消状态；旧签名保持兼容。回归入口为根 `run.cmd --check-media-sources`。

画面墙取流时，平台的 `play_url` 或 `play_url_for_codec` 也可以声明可选的
`on_ad_wait` 回调。插件在确认官网广告开始／结束时调用 `on_ad_wait(True/False)`，
宿主在当前请求的播放格显示／清除广告提示。插件继续按原流程等待官网播放器进入正片。
如官网显示广告剩余秒数，平台可额外声明 `on_ad_remaining`。在 `on_ad_wait(True)` 之后，
通过此回调传入官网当前显示的非负整数。读不到数字时传 `None` 恢复普通广告提示。
零秒仍显示广告提示，广告结束由 `on_ad_wait(False)` 通知。
如可取得官网当前广告的公开 HTTPS 媒体地址，另可声明 `on_ad_media` 并传入
`{"url": url, "position": seconds}`，其中位置是当前短片播放时间。广告源消失时传
`None`。宿主收到有效来源后显示「正常播放」，用户点击后在当前格播放正在进行的广告。

平台声明 `quality_options_are_exact = True` 时，取流失败后的画质菜单仍以 `room_quality_options` 返回的档位为准。返回空列表会清除旧菜单。旧配置中保存的「自动」在成功取流后显示为平台返回的实际档位，除非平台本身提供自动档。

## 插件设置、公共界面和快捷键（开发版）

先探测 `ui`、`shortcuts`、`tray`、`overlay`、`notice_groups`。除通知排队接口外，以下调用在 GUI 线程执行。旧宿主保留插件原有窗口与单条 notify。

```python
def install_tools(context):
    if not getattr(context, 'supports', lambda name: False)('ui'):
        return
    from PySide6.QtWidgets import QCheckBox
    ui = context.ui
    def page(parent):
        check = QCheckBox('显示提醒', parent)
        check.setChecked(context.setting('enabled', True))
        check.toggled.connect(lambda enabled: context.set_setting('enabled', enabled))
        return check
    ui.register_page('alerts', '提醒设置', page)
    def show():
        ui.open_page('alerts')
    ui.register_tray('alerts', '提醒设置', show)
    if not ui.shortcut_conflict('Ctrl+Alt+Y'):
        ui.register_shortcut('alerts', 'Ctrl+Alt+Y', show)
```

- 启动时注册后，设置 → 插件 → 已安装的对应卡片提供入口。`open_page(id)` 创建或唤起宿主设置窗口。工厂必须返回以传入对象为父对象的新 QWidget，关闭后再开会重新创建。托盘动作仅在系统托盘可用时显示。
- `ui.confirm(message)` 返回布尔值。`ui.input(message, default='')` 与 `ui.choose(message, choices)` 返回字符串或取消时的 None。`ui.progress(message)` 返回 0 到 100 的 QProgressDialog，在 GUI 线程 setValue，监听 canceled，结束时 close。窗口和动作随插件卸载清理。
- `shortcut_conflict(sequence, excluding=id)` 返回 host、冲突插件 ID 或 None。`rebind(id, sequence)` 改键，`unregister_shortcut(id)` 注销。仅支持单个 Qt 按键组合，冲突抛 ValueError。宿主设置后来占用时让位。绑定跟随全屏，不在文本输入框中触发。跨启动保留改键用插件自己的 setting/set_setting。
- `theme.changed` 给出 mode 和 light。材质变化监听 settings.changed 后用 settings_presentation() 读取。设置页自动跟随宿主材质。`context.wall.badge(tile, text)` 在格子右上角加角标，`overlay(tile, text)` 在格子顶部居中显示非交互文本。颜色和时长参数与 highlight 相同，每个插件每格每种装饰独立更新。
- `notify_card('导出中', key='clip', group='回放', progress=35, on_close=print)` 用 0 到 100 的整数更新进度。group 标注分组，`dismiss_notification(group='回放')` 一并撤回本插件该组通知。merge=True 要求 key，将相同键累计为一张计数卡片，普通同键更新只替换。键在插件内唯一，跨组复用也会替换。关闭回调最多执行一次，收到 hidden、dismissed、history_removed、replaced 或 suppressed。关闭横幅不影响历史操作，卸载后不再回调。

## 关注、主播状态与弹幕（开发版）

按 `rooms`、`danmaku` 探测能力。所有请求在 GUI 线程发起。旧宿主只处理已有的 danmaku.message 和 room.live，无法读取的值保持未知。

```python
def watch_room(context, room_id, receive):
    if not getattr(context, 'supports', lambda name: False)('danmaku'):
        return None
    state = context.rooms.watch(room_id, stats=True)
    token = context.subscribe('danmaku.message', receive, room_id=str(room_id))
    return state, token

def stop_watching(context, room_id, token):
    context.unsubscribe(token)
    context.rooms.unwatch(room_id)
```

- `context.rooms.follows()` 按本地关注顺序返回各平台快照。`groups()` 给出 id、name、type 和 rooms，含智能分组匹配。`info(room_id)` 查询关注、墙上或请求统计的房间，返回 platform、uname、title、face、cover_url、banner_url、area、area_name、live、live_start_ts、live_seconds、viewers、online、online_text、popularity、monitor、followed 和 group_id 等。未获得或无权读取的数据为 None，统计口径由平台决定。主播监控全量状态仍可读 `context.recording.monitoring_status()`。
- `room.changed` 仅在字段变化后派发 room_id 和 room，移出范围时 room 为 None。实时开播时长用 info 重读。`follows.changed` 提供 room_ids，可重读分组和顺序。
- `watch(room_id, chat=True, stats=False)` 支持关注或墙上房间、有效的 B 站数字房间号以及已注册平台能识别的房间号，同一插件重复调用更新要求。所有插件共享最多 32 个不同房间，超额抛 RuntimeError，不支持的来源或未知房间抛 ValueError。统计复用现有轮询，B 站已开播房间可在墙外请求统计。其他平台以状态接口实际提供的字段为准。
- `status(room_id)` 返回 watching、has_client、平台 status 和 video_enabled。客户端存在不保证已经连接。监听 danmaku.status，连接终止时仍有需求则延迟重连。用 `reconnect(room_id)` 补连缺失的客户端。`unwatch` 或卸载后释放该插件的需求，画面墙和其他订阅者的连接保留。
- danmaku.message 的 message.kind 为 danmaku（可省略）、gift、super_chat、super_chat_delete 或 guard。`blocked(room_id, event)` 使用宿主屏蔽规则，命中消息不会派发。`recent(room_id)` 只向当前订阅者返回共用缓存最近 180 秒内至多 50 条消息，读取时重新过滤。最后一份需求释放时清空。

## 画面墙与回放（开发版）

`wall`、`highlight`、`replay` 分别表示支持画面墙、限时高亮和回放。以下调用都在 GUI 线程执行。

```python
def review(context, room_id, timestamp):
    if not getattr(context, 'supports', lambda name: False)('replay'):
        return False
    wall = context.wall
    tile = wall.find(room_id)
    if tile is None:
        return False
    info = wall.replay(tile)
    if not any(a <= timestamp < b for a, b in info['ranges']):
        return False
    wall.highlight(tile, duration_ms=3000)
    return wall.replay(tile, 'seek', at=timestamp, cache_id=info['cache_id'])
```

- `context.wall.snapshot()` 返回 layout_id、逻辑像素 size 和 tiles。每格含 source_id、room_id、播放 session_id、rect（父控件坐标 x/y/宽/高）、visible、fullscreen、state、muted 和 channel。使用 `wall.changed`（布局、比例、全屏）及 tile 系列事件重新取快照。`find(room_id)` 找不到时返回 None。
- `place(room_id)` 接受本地关注的房间号，也可传入插件已解析的 RoomInfo（不自动关注），复用已有位置，没有空位返回 None。`control(tile, action)` 支持 focus、play、stop、reconnect、remove。移除需用户确认，录制、正在收尾或待采集时拒绝改变播放，纯回放缓存允许停止。换房、播放会话过期或已卸载抛 RuntimeError。布尔结果表示操作是否受理。`highlight(tile, color='#FFB340', duration_ms=3000)` 最长 60 秒，传 0 清除，换房或卸载自动清理。
- `replay(tile)` 给出 available、reason（no_cache、buffering、capture_failed、unindexed 或空串）、cache_id、ranges、gaps 与 state（live、playing、paused）。支持画面墙回看及本体即时缓存，打开后用户可随时点击格子回看按钮返回直播。第三方录制后端没有分段索引时无法定位。时间均为 Unix 秒，磁盘分段结束时间依据文件修改时间估算。即时回放使用完整录制分段，索引格式跟随宿主回看模块。区间左闭右开。
- `replay(tile, 'seek', offset=-15)` 按最新已完成分段末尾向前 15 秒定位。也可以传 at，不能同时使用。pause、resume、live 分别暂停、继续、退出回看并恢复直播声音。`replay(tile, 'export', at=start, end=stop, cache_id=token)` 导出与连续时间段相交的完整分段到录像目录的 replays 下。True 只表示已提交，完成结果见宿主通知。跨缺口和越界抛 ValueError，缓存变化抛 RuntimeError。旧宿主请保留手工回看入口。

## 公共接口版本与事件订阅（开发版）

`api_version` 为整数 1，`capabilities` 是能力名集合。运行时用 `supports(name)` 探测，未知能力或卸载后返回 False。正式旧版可以继续使用 `on_event`。

```python
def on_load(self, context):
    self.ctx = context
    self.token = None
    if getattr(context, 'supports', lambda name: False)('events'):
        self.token = context.subscribe('tile.playing', self.on_event, room_id='123')

def on_event(self, event, payload):
    if event == 'tile.playing' and str(payload['room']['room_id']) == '123':
        self.ctx.log('已播放')
```

同一事件第一次订阅后，本插件该事件改走指定回调，其他事件继续走旧钩子。同一回调和房间过滤条件重复注册返回原令牌。`context.unsubscribe(token)` 仅移除自己的订阅，全部移除后该事件保持静默。过滤按事件的 room_id 或 room.room_id 匹配，换房不会自动跟随。注册与退订在 GUI 线程进行，未知事件抛出 ValueError。回调中的宿主对象只读。

后台线程可以调用 `context.post_gui(lambda: refresh())`，返回 True 表示已入队。无 GUI、关闭或卸载时拒绝或丢弃，回调异常由宿主隔离。回调执行前应重新核对房间和会话。旧宿主缺少 post_gui 时使用插件自己的 Qt 排队信号。

## 本页导航

给插件增加页面、菜单或格内工具时，先看[本体与插件界面贡献指南](development/ui-contribution.md)和 [Qt 图鉴](development/ui-gallery.md)。涉及主播时优先展示头像和昵称，参考[图文选择器与缓存示例](development/ui-contribution.md#头像与图文控件接入)，再核对本页的接口和版本要求。

面向插件作者。建议先读[目录约定](#目录约定)和[最小插件](#最小插件)，再按需要查看事件、平台、发送、
菜单、格子控件、登录与录制服务。新增能力会标注“配套开发接口”，使用前先检查宿主是否提供对应字段或方法；
旧宿主忽略未知能力时，插件应保留降级路径。

## 搜索匹配（配套开发接口）

`from ddm.search import matches_query` 提供与本体共用的纯文本匹配：`matches_query(text, query)`支持中文、英文、数字、拼音全拼与首字母；空白分隔多个词按AND匹配，空查询返回真。底层 `matches_text(text, term)` 保留既有单项匹配语义。两者不修改数据、不查询账号资料、不访问网络；插件保留自己的检索字段、筛选与排序。

所有插件搜索框遵守[搜索框统一约定](development/ui-components.md#搜索框统一约定)。此接口已在当前开发源码实现，版本号本身不证明旧安装包已包含；插件应在配套要求中写明所需本体能力，缺接口时不能静默降为普通子串匹配。

## 本机互动记录（配套开发接口）

`context.local_bili_avatars(generation)` 在界面线程返回当前账号头像和按 B 站房间号字符串索引的关注列表头像，类型为 `(QPixmap | None, dict[str, QPixmap])`。只复用已加载的图像。代次不符、账号未确认或插件停用时返回 `(None, {})`。不要把 Qt 对象传给工作进程。 在添加选项及首次打开菜单前对 `ddm.ui.SelectControl` 设置 `setProperty("showItemIcons", True)`，可在当前值与下拉列表展示选项的 QIcon。

列表较长时可使用 `ddm.ui.SearchSelectControl(placeholder="搜索主播", empty_text="没有匹配的主播", show_icons=True)`。搜索匹配选项文字，回车确认，Esc 放弃搜索，重新打开时恢复完整列表。

`context.local_bili_account()` 返回本体已确认的 uid、uname、generation，未登录、登录失效或换号待确认时返回 None。`context.local_bili_rooms()` 合并左侧关注与当前画面墙的 B 站房间，followed、wall、playing 分别表示已关注、位于画面墙、正在可见播放。均不发起请求。

`context.register_local_interactions(callback)` 只订阅本机操作。插件可通过 `context.register_workspace_control` 单独注册功能栏入口，沿用用户的固定设置。仅订阅者在主线程收到本机已确认操作的字典副本，卸载时失效。字段为 uid、generation、room_id、ts（毫秒）和 kind。danmu 携带 text，like 携带 quantity，gift 携带 text（名称）、quantity 和 coins，sc 携带 text 和 coins。金额单位为金瓜子，背包为零。回调不得阻塞界面。插件需说明保存范围，不得从直播间公屏推测本机行为。

## 独立工作进程启动（配套开发接口）

`ddm.plugins.worker_command(__file__, 'worker_module')`返回程序路径和参数列表，供插件自己的`QProcess`使用；源码与打包EXE共用`--plugin-worker`入口。模块必须是插件目录内的单个Python模块，提供无参数`run()`，返回退出码。入口只建立相对导入包，不执行`plugin.py/on_load`、发现其他插件或初始化主窗口/账号配置。插件自行管理进程、界面、数据协议与退出清理，不跨进程传递Qt对象。

这是新增能力，使用前检查`hasattr(api, 'worker_command')`；旧本体可保留原实现。进程隔离不构成插件权限沙箱；只运行用户已安装并信任的插件源码。版本号本身不保证已包含此开发接口。

## 独立浏览器账号与关注（配套开发接口）

平台可声明 `playback_account` 管理监控室专属的官网播放会话。启用插件后，用户从侧栏账号菜单的「登录」或「登录其他平台」进入，在同一个登录窗口选择平台。已安装插件卡上的账号设置也可打开该平台页。打开账号页只查询状态，用户可在此发起登录、更换账号、取消等待和退出登录。

`status()` 快速返回 `guest`（访客）、`saved`（已保留，待官网确认）、`verified`（已登录）或 `expired`（已失效）。`begin_login()`、`logout()` 在后台运行，`cancel_login()` 可在界面线程快速调用。宿主只比较 `identity_generation` 的会话代次。完成登录、换号或退出后，代次变化会通知正在播放的画面，并派发 `account.playback_session_changed` 事件，载荷为 `platform`。平台插件可调用 `context.open_platform_account(kind)` 请求打开该账号页。

已确认登录的平台可通过 `display_account()` 返回当前账号用于显示的 `uname` 和 `uid`。后台重新确认身份或获取到显示信息时，可发出无参数 Qt 信号 `displayChanged` 更新账号栏。这个信号只触发界面刷新。

`context.account_browser_directory()` 提供当前插件在监控室数据目录内的浏览器资料位置。开启 `DDM_NO_SAVE=1` 时返回 `None`，插件自行建立并回收临时资料。旧宿主缺少这个接口时，腾讯插件按访客播放。

Windows 插件可提供 `begin_embedded_login(on_window, confirm_event, on_status)` 和 `owns_login_window(hwnd)` 来复用统一账号页。插件在后台启动专属官网登录窗口并回报其句柄，宿主在界面线程核验归属后挂载。用户点击「确认登录」后由插件确认官网状态；若状态未确认，插件可以用本次资料重新呈现窗口。取消或切换平台时释放本次窗口。

需要在切档时沿用官网页面的平台可以实现 `release_playback_session(owner)`，并让 `play_url` 或 `play_url_for_codec` 接收可选的 `playback_session` 关键字参数。主页为每个格子的当前房间分配标识，切档时沿用，停止或换房时释放。并行格使用独立标识。

平台可选提供`browser_login_url`、`browser_cookie_domains`、`browser_account_info(session, cancelled)`与`browser_follow_rooms(session, cancelled)`。
以下浏览器登录选择仅适用于已提供上述能力的平台；未提供`browser_login_url`的插件继续使用原有OAuth或网页登录入口。宿主提供可选接口不代表当前安装的海外插件已经接入。
宿主账号窗口在首次登录且本机已配置该平台的OAuth客户端时优先使用官方授权；未配置时提供无需开发者客户端的网页登录。已有OAuth或网页登录会话沿用原流程，网页登录页也保留OAuth高级入口。客户端配置损坏时仍可选择网页登录；离线检查不读取本机客户端配置。旧宿主忽略这些可选字段，继续使用原有OAuth能力。
YouTube和Twitch导入页提供“重新读取”，重新请求当前账号的关注；窗口内切换平台继续保留上次列表及勾选。YouTube订阅接口不返回开播状态，频道以`live_known=False`导入，由正常状态刷新流程补齐。
浏览器由`account_browser.py`以临时独立资料目录启动，支持本机Chrome或Edge。用户在普通窗口登录并关闭后，才通过同一临时资料目录的后台浏览器读取指定平台域的Cookie，不在登录页面启用调试，也不使用日常浏览器资料。HTTP(S)代理从当前进程传入登录浏览器，回环控制连接始终直连。完成或取消后释放本次进程与资料目录，持久登录仅沿用AccountStore的DPAPI存储。
工作线程拥有请求会话，平台通过`cancelled()`停止分页；只有完整成功才发布关注列表。`session.ddm_follow_progress(count)`为可选的已读取数量反馈。网络失败不等于登录失效；仅身份被明确拒绝时抛出既有`LoginRequiredError`并回到网页登录。
离线入口：根`run.cmd --check-browser-accounts`。本项只验证替身与会话边界，真实Google/Twitch登录、官网验证与订阅完整性仍需用户手动验收，不代表播放性能改善。

## 录制服务 v1（配套开发接口）

`Plugin.recording_settings_view(parent, controls)` 可提供完整的录制页内容。宿主采用首个返回 QWidget 的插件，并由原页面继续读取、重置和保存本体录制值。`controls` 提供已绑定状态的本体控件，以 `directory`、`browse`、`recording_enabled`、`lock_quality`、`min_free_stepper`、`format`、`codec`、`encoder`、`bitrate_stepper`、`fps`、`segment_stepper`、`replay_enabled`、`replay_scope`、`replay_max_stepper`、`replay_minutes_stepper` 为键。接管者须在返回的控件中安放这些输入，保证用户仍可编辑原设置。返回 `None` 时沿用下面的扩展方式。

`segment_stepper` 是自动分段开关和时长输入的组合控件，插件按原键放置这一个控件。

如果录制页提供 `parent.presentation_refresh_requested` 信号，插件保存界面选择后可调用其 `emit()`。宿主会保留当前本体录制值，重新调用录制页钩子并重建控件，原控件随后销毁。旧宿主将在下次打开设置时读取新的选择。

插件可覆盖 `Plugin.recording_settings(parent)`，返回一个由父级拥有的 Qt 控件，或返回 `None`。
本体在首次打开“设置 → 录制”时调用，按插件名放在本体参数下方的独立区域；可选 `Plugin.recording_settings_title` 指定区域标题。页面公开 `add_recording_mode(widget)`，用于在页首放置插件拥有的格子录制方式选择。独立设置进程也嵌入本体的同一页面，不在工作进程加载插件或账号。
插件控件通过自己的公开服务与持久化接口保存配置，不向本体 `settings()` 塞入私有字段；卸载时插件停止回调并禁用仍存活的控件，Qt 对象由页面销毁。

只接管录制参数编辑的插件可调用 `context.set_recording_settings_managed(enabled)`。本体保留原录制页，接管期间将字段显示为只读。该操作不更改录制后端、当前录制方式或会话。同一时刻允许一个插件持有接管权，插件卸载时宿主释放接管权。

接管期间，录制页顶部显示接管插件的名称。插件可实现 `Plugin.open_managed_recording_settings()`，提供直达插件录制设置的入口。本体关闭当前设置窗并处理待保存的修改后，才在界面线程调用此方法。旧宿主会忽略此可选钩子。

`context.create_recording_preferences_editor(parent)` 返回供插件自己的设置界面使用的本体录制参数编辑器。可以通过 `recording_controls()` 和 `use_recording_view(widget)` 安排其控件。编辑器仅在本插件持有接管权时自动保存本体录制字段，`flush()` 可立即提交，`refresh()` 重新读取本体参数，`save_error` 信号报告保存结果。切换接管权前可先刷新待保存的参数。
相关离线检查：`python dev/selfcheck_recording_plugin_settings.py`。

`context.recording` 在 GUI 线程提供 `api_version == 1` 的录制桥接；旧版本没有该属性。
默认沿用本体录制；功能插件可注册录制会话实现，播放后端不变。`options()` 返回录制目录、FFmpeg 路径及尚在导出的文件；
`sources()` 返回来源 ID、房间、会话 ID、状态和开始时间，不返回流 URL 或凭据。

`control(source_id, action, session_id=...)` 支持 `record`、`stop`、`buffer`、
`stop_buffer`、`save_replay`，沿用本体画质/设置流程。传入 `session_id` 时会核对当前会话，变化后拒绝旧操作；省略时不做会话代次校验。
主播监控的后台来源可通过 `sources()` 的 `recording_mode` 获取会话启动时的选项（`normal`、`clip`、`None` 表示沿用全局）。录制启停由主播监控管理。活动会话可另行提供 `active_recording_mode`。本体报告 `normal`，插件会话可通过其类的 `recording_mode` 标记实际输出方式。

`monitoring_status()` 返回与本体主播监控一致的状态快照，包含 `room_id`、`name`、`platform`、`state`、`display_room_id` 和 `live`。`live` 为 `True`（直播中）、`False`（未开播）或 `None`（未知）。插件兼容旧宿主时可先检查该方法和 `live` 字段是否存在。
`open_settings()` 打开本体录制设置。

`register_backend(RecordingSessionSubclass, enabled=True)` 将本体后续新建的录制/缓存会话交给插件，
沿用原按钮、画质控制、重连、磁盘空间和退出管理；同一时间仅允许一个插件拥有注册。
基类为 `ddm.recording.RecordingSession`，扩展 `parts_directory`、`segment_options`、
`update_review`、`save_recording` 和 `review_info`。`segment_seconds` 同时用于分段与缓存范围计算。
`export_input(parts, playlist)` 为本体快速保存提供稳定的 FFmpeg 输入参数，默认仍为 concat；
HLS 会话可生成含初始化段/断点的冻结 VOD 输入。`snapshot_info(parts)` 可补充 `index_format`
及 `segments`（含 `init` 路径）；宿主同时为媒体与初始化段建立租约，调用者不可将 fMP4 片段当独立 MP4。
`save_recording(parts)` 返回已有的持久录播入口时不重复合并或删除其原分段；返回 None 使用原导出。
`live_recording(source_id, session_id)` 返回插件已发布的可读索引及媒体范围，拒绝过期会话。
卸载恢复默认会话工厂，已开始的会话仍使用原实现正常收尾；会话不得依赖插件界面或有效 context。
`set_backend_enabled(bool)` 在已注册实现与本体原版之间互斥切换，有活动录制/缓存时拒绝切换；`enabled=False` 可在装载时直接保留本体录制。会话类的 `supports_replay=False` 禁止纯缓存、手动/自动即时重放；会话的 `recording_message(event, path)` 为开始、续录、持久保存提供对应通知。普通原版录制在插件拥有后端注册时保留房间信息与封面/头像旁路文件，供录像库检索，不改动未装载插件时的文件命名和输出。
此项是 v1 的新增能力，插件应检查方法是否存在；已发布版本号不保证包含该开发接口。

`select_backend(session_factory=None)` 在注册所有权内选择本体或插件会话类，有活动录制/缓存时拒绝更换；不传会话类表示本体。它允许插件提供同时输出本体文件和切片归档的会话类，不必另开一套取流或操作宿主私有状态。
可选的 `select_backend_for_new_sessions(session_factory=None)` 切换后续录制使用的会话类，保留已经开始的录制。旧后端的纯回放缓存会结束，避免升级为新录制时沿用旧方式。旧宿主可退回 `select_backend()`。
可选的 `register_background_clip_backend(RecordingSessionSubclass)` 由已注册后端的插件调用，用于主播监控中明确选择切片的后续会话。既有会话继续使用原实现。插件应检查宿主是否提供此方法。
`record_danmaku(room_id, message)` 在GUI线程向匹配房间、实现了该可选方法的录制会话转交弹幕副本。
录制会话可设置 `wants_danmaku = True`。本体为录制中的房间保持共享弹幕订阅，和画面及面板共用连接。仅缓存、停止录制和明确不支持直播弹幕的来源不产生订阅需求。
会话的 `recording_started()` 在纯缓存升级为录制时返回是否需重新建立输出分段，重启由本体管理；`recording_directories()` 返回需要核验剩余空间的目录，默认仅本体保存位置。
会话类可选字符串 `recording_directory` 提供实际录制目录；未提供时沿用本体目录，原画锁定入口也使用同一目录判断。
`review_parts()` 默认返回缓存及已封口分段，双输出会话可只返回切片分段用于插件快照；本体即时回放仍使用本体分段。
`additional_recordings()` 在完整保存后返回附加成品路径及错误文本，由本体通知；附加输出收尾先于本体分段为空的判断，避免一侧缺失阻断另一侧。

`snapshot(source_id, session_id)` 返回已封口分段列表、房间、会话及快照时间和 `lease`。
分段租约同时防止缓存裁剪与录制合并后的删除；调用者只能读取，不能修改原分段。
插件应在后台生成稳定本地副本，GUI 线程调用 `release(lease)`，不可长时间占用缓存。
活动尾段不在快照中；断流后媒体时间与墙钟时间不是无缝映射。

停用或关闭后拒绝新操作，`release`/`close` 仍可释放已有租约；装载失败与卸载会兜底释放。
插件自己的进程、线程与预览由插件 `on_unload` 收尾。当前本体先收尾录制、再发关闭事件及卸载插件，
因此插件不得依赖 `app.closing` 提前于本体录制收尾。

美化插件通过清单的 `skin` 字段或 `Plugin.skin` 提供素材。新版 `skin.version: 2` 支持分区底色、背景、按钮和图标，个人修改优先于美化包；旧版背景插件保持原有接管行为。包仍使用普通插件的安装、启停及卸载流程。格式与逐项测试步骤见 [皮肤与美化包](features/skins.md)。

不想塞进本体的功能放这里：录像、接抖音/YouTube/Twitch、发弹幕、给格子加菜单项。
插件是**普通 Python 代码**，和本体同进程运行，能力等价于本体代码 —— 只装自己看过源码的插件。

> 本页记录**已经实现**的插件接口。

## 目录约定

### 源码、模板与安装副本的边界

下文的运行时 `plugins_user/` 相对于当前数据目录。安装版默认位于当前用户的 AppData，便携版和源码版默认位于程序旁；在设置 → 数据与存储迁移数据后，插件安装、更新及保存在当前数据目录的私有文件跟随新目录。插件自行写到固定程序路径的额外文件不会因此改变保存位置，具体以插件说明和实现为准。仓库中的源码及模板位置保持不变。

通过软件安装 ZIP 时，每个插件自动生成 `.ddm-plugin-files.txt`，仅记录安装包中的文件；更新时保留旧记录并合并新版记录。主软件卸载时，勾选清除个人信息会按此记录删除插件文件，保留插件运行后生成或用户另行放入的未登记文件。尚无记录的旧插件仅清理入口和描述文件。

`plugins_user` 同时容纳开发资料和运行时安装目录，不能整目录提交、删除或复制进发布包。

| 路径 | 角色与维护位置 | Git 与发布边界 |
| --- | --- | --- |
| `plugins_user/_template_platform/` | 本仓库维护的平台插件开发模板 | 提交模板；不自动装载。开发新插件时复制到独立源码目录，修改 ID 和清单后再打包安装 |
| `plugins_user/match_sync/` | 比赛二路的本机安装副本 | Git 忽略；现行源码在[独立插件仓库](https://github.com/Lanpropro/DD_Monitor_Plugins/tree/match-sync-v1.7.0/plugins/match_sync)，在该仓库验证、打包和发布 |
| `plugins_user/domestic_live/`、`global_live/`、旧 `huya_watch/` | 独立仓库 DD_Monitor_Plugins 的本机安装副本 | Git 忽略；源码在独立仓库提交，ZIP 单独发布 |
| `plugins_user/.updates/`、`_danmaku_log/` | 更新暂存或旧插件保留的数据 | 本机资料，Git 忽略；不作为源码或模板 |
| 其他 `<插件ID>/` | 用户主动安装的运行时代码 | 不随本体源码提交；新增本机插件目录时核对忽略规则，避免误加入 Git |

本体源码仓库只保留上述已跟踪的开发模板；分离前的比赛二路 v1.3 源码可从本体 Git 历史追溯，现行开发以独立插件仓库为准。`dev/build_release.ps1` 生成的便携包排除整个 `plugins_user/*` 并创建空安装目录，EXE 包同样从空安装目录开始。插件 ZIP 由各自发布流程提供，不把开发模板或本机安装副本作为本体内置插件。

提交前使用 `git ls-files plugins_user` 检查已跟踪文件；用 `git check-ignore --no-index <安装副本路径>` 检查本机目录是否被忽略。`.gitignore` 只防止普通添加，不会自动备份已忽略的安装副本，也不能替代源码仓库提交。涉及插件修改时先确认所属源码位置，再按[贡献指南](../CONTRIBUTING.md)验证和提交。

### 运行时安装结构

旧内置插件 ID `danmaku_log` 已停用，其弹幕记录功能由本体提供。覆盖升级保留旧目录和数据，但不再加载该插件或显示其卡片。

```
plugins_user/
  <插件ID>/
    plugin.json      # 名称、说明和版本；设置页不执行代码即可显示
    plugin.py        # 必须存在，里面要有一个叫 plugin 的 Plugin 实例
```

- 新插件以 ZIP 导入，内部只能有一个顶层目录，目录名是插件 ID：小写英文字母开头，后续可含小写字母、数字和下划线。插件页支持将一个或多个插件包直接拖入；也接受内部包含相同 ZIP 结构的自解压 EXE，只读取归档内容，不运行 EXE。普通 EXE 安装程序不符合插件格式，不能导入。
- ZIP 中必须有 `<插件ID>/plugin.json` 和 `<插件ID>/plugin.py`，其他资源文件可放在同一目录下。`plugin.json` 格式如下：

```json
{"id": "my_plugin", "name": "我的插件", "description": "一句话说明", "version": "1.0"}
```

- `id` 必须与目录名一致；`name`、`description`、`version` 必须是非空字符串。设置页优先从清单读取卡片信息，启动时才导入 `plugin.py`、查找 `plugin` 实例并调用 `on_load`。
- 可选的 `repository` 用于「已安装」与「插件商店」卡片详情里的「打开对应仓库」按钮。填写 GitHub 的 `owner/repo`，或 GitHub、GitLab、Gitee、GitCode、Codeberg 上的 HTTPS 仓库根地址，例如 `https://gitlab.com/team/project`。不接受下载链接、账号凭据、查询参数或锚点。商店使用独立元数据时，同步填写该字段。缺少可确认的仓库时隐藏按钮。
- 可选的 `min_app_version` 声明最低本体版本。插件商店及在线更新按它检查兼容性，缺省按 `0.3` 处理；手动导入 ZIP 和启动装载不执行这一版本门槛检查。使用新增接口的插件仍应在 `on_load` 检查必要方法，给出兼容要求或降级路径，不能只依赖版本号。
- 旧插件没有 `plugin.json` 仍可从磁盘加载；新 ZIP 包必须有清单。装载不会覆盖同 ID 的已有插件，也不会当场执行代码，重启后生效。
- 以 `_` 或 `.` 开头的目录会被**跳过**（给模板和插件自己的数据用）。
- 装载失败的插件只会被跳过并在 stderr 打印原因，不会影响程序启动。

可在「设置 → 插件」点击「装载插件…」选择 ZIP，查看插件卡片、当前加载状态，并切换启用状态或删除插件。文件可访问时会立即安装或删除。已加载插件在本次进程中仍运行，重启后才会停止。关闭设置窗口会保留已安排的卸载。启用选择自动保存，在下次启动时生效。
删除时遇到文件占用，插件卡片会显示「待重启卸载」。点击「重启以应用」后，软件正常退出，在下次启动加载插件前自动继续删除。文件仍被占用时，软件会保留卸载任务、跳过加载该插件，并在卡片状态提示中显示原因。关闭占用文件的程序后再次重启即可继续。
手动导入只新增尚不存在的插件 ID；同 ID 的在线升级由商店暂存后重启应用，见[在线更新](online-updates.md#发布插件)。插件页的「删除」会删除整个插件目录、该插件的待应用更新和插件配置段，包括目录内未登记的自建数据；需要保留的内容应先备份。这与主软件卸载时按文件清单清理的范围不同。
插件安装、删除或启用选择改变后，插件页标题旁会显示「重启以应用」；点击前会等待尚未完成的设置保存，再正常收尾录制、插件与播放器并重新启动。仅更改启用选择并改回原样时，该按钮隐藏；文件已变更时仍需重启。源码运行和打包 EXE 均沿用当前程序入口。通用热重载暂不支持：现有插件可持有界面信号、线程和本机资源，接口尚不能保证彻底卸载。
也可直接在当前数据目录 `utils/config.json` 的 `plugins_enabled` 写入插件目录名数组，
不写或写 `null` 表示全部启用。

国内和海外直播扩展的源码及安装包在独立仓库
[DD_Monitor_Plugins](https://github.com/Lanpropro/DD_Monitor_Plugins) 维护。
从该仓库 Releases 下载单个插件 ZIP 后导入；软件仓库及新发布包不内置这两个扩展。
国内插件 ID 为 `domestic_live`，海外插件 ID 为 `global_live`。

### 平台关注导入

平台可选提供 `follow_login_url`（官方登录/关注页面）、`follow_cookie_domain`
（登录 Cookie 的站点域）和 `follow_rooms(session, cancelled)`。
本体的「导入关注」会展示已启用且支持此功能的平台；未提供能力的插件仍按原方式添加房间。
`follow_rooms` 在后台线程运行，返回普通房间字典列表，必须设置请求超时、检查每页
`cancelled()`、保留未开播主播，并在登录失效或数据不完整时抛出异常。
本体负责用户勾选、去重、保存关注和图片显示，不自动把导入结果加入播放格子。
抖音可选实现 `follow_accounts(session, cancelled)`，返回所有关注账号，包含
`anchor_uid`、`sec_uid` 和显示资料；无法确认房间时 `room_id` 为空，不猜测 UID 是房间号。
`resolve_follow_account(account, cancelled)` 仅用公开直播记录补齐房间资料，在列表出现后
由宿主的后台线程执行。单次补充最多运行约 30 秒（当前有超时的请求收尾后停止），
可手动停止或重试；打开缓存不自动请求。待识别的勾选账号单独保存在当前账号的加密缓存，
不会写入侧栏房间或播放器；下次识别成功后保留勾选，用户点击导入后才加入侧栏。
插件通过自身设置持久化固定房间与主播 UID 的对应关系，空响应不会删除已有映射。
登录浏览器按平台隔离并仅在主动导入时加载；Windows 登录 Cookie 用 DPAPI 加密保存于
`utils/accounts/<platform>.bin`，不会进入普通插件设置，也不传给取流及弹幕接口。
关闭导入窗口或软件会取消分页并等待当前有超时的请求收尾。
当前独立插件源码中，虎牙、斗鱼、抖音、Twitch 和 YouTube 均提供关注读取入口；实际可用范围取决于安装的插件版本及平台登录状态。抖音未识别房间按上述补充流程处理。

支持登录的平台另提供 `account_info(session, cancelled)`，返回 `uid/uname/face`。
可提供 `account_login_url` 指向独立官方登录页，登录与关注导入均使用此页面；
未提供时沿用 `follow_login_url`，关注接口的 Referer 仍由插件指定。
原 B 站账号按钮现为统一登录入口：未登录可选择平台，已登录菜单可继续登录其他平台。
账号栏优先展示 B 站，否则展示已登录且插件启用的其他平台，显示昵称、ID 和平台图标。
第三方账号信息与 Cookie 一起加密保存；启动恢复显示信息时不加载网页登录浏览器。
「退出登录」仅退出当前展示的账号，其余账号继续保留；关注导入仍需用户主动勾选。

安装 `domestic_live` 后，旧 `huya_watch` 的启用选择和插件设置自动迁移；
新旧目录共存时只加载并展示新插件，原有房间 ID、关注和格子暂存数据继续沿用。

内置的 Streamlink 依赖由宿主在启动期间准备。若根包导入中断，宿主丢弃该次新产生、失去根包的子模块，保留之前已有的模块。已识别的平台在执行入口前使用同一准备流程。预加载不运行插件入口或注册回调，后续正常加载也不会重放注册。持续缺失的依赖仍按导入失败报告。

## 最小插件

```python
from ddm import plugins as api


class MyPlugin(api.Plugin):
    def on_load(self, context: api.PluginContext) -> None:
        context.log("装载完成")

    def on_event(self, event: str, payload: dict) -> None:
        if event == api.EVENT_DANMAKU:
            print(payload["message"]["text"])


plugin = MyPlugin()
```

清单负责展示元数据；`plugin.py` 只需导出一个 `Plugin` 子类实例。

## 一、事件（只读地观察）

本体在关键时刻把状态播出去，插件只读，不要改 `payload` 里的对象。

| 事件 | payload | 用途 |
| --- | --- | --- |
| `app.started` | — | 界面已就绪 |
| `app.closing` | — | 本体录制已收尾，即将卸载插件 |
| `stream.resolved` | `source`（`StreamSource`）、`tile` | **录像**用的就是它 |
| `stream.failed` | `tile`、`reason`（在 `_on_resolve_failed` 里） | 取流失败 |
| `tile.playing` | `tile`、`room` | 这一路真的播起来了 |
| `tile.stopped` | `tile`、`room` | 格子播放已停止或正在换流，不等于房间下播 |
| `room.live` / `room.offline` | `tile`、`room` | 开播 / 下播 |
| `danmaku.message` | `room_id`、`message` | 弹幕、礼物、上舰、SC |
| `danmaku.status` | `room_id`、`status` | 弹幕连接状态文字 |
| `tile.added` / `tile.removed` | `tile`、`room` | 房间加入或移出画面墙，可能复用已有空格子 |
| `account.changed` | `platform`、`generation` | 账号身份变化，凭据另读快照 |
| `account.credentials_updated` | `platform`、`generation`、`fields` | 同一账号凭据字段变化，不含字段值 |
| `settings.changed` | `keys` | 本地或独立设置页保存后，按白名单发送变化的外观、材质、画面和通知选项名元组，不含值、账号、路径或插件配置 |

普通弹幕事件可提供字符串 `uid`（兼容 `user_id` / `author_id`）及 `uname`。本体在进入展示与 `danmaku.message` 订阅前按全局词条及平台用户规则过滤，并补充来源 `platform`、`room_id`；已屏蔽消息不向插件派发。平台由宿主房间标识确定，用户ID只在所属平台内比较，支持非数字ID；无ID时快捷屏蔽明确使用昵称。独立国内、海外插件的协议适配保留可用发送者ID，无需发送控件或账号登录即可屏蔽。

`StreamSource` 就是这一路的取流结果：

```python
StreamSource(room_id, url, quality, channel, headers, platform, uname, title)
```

`headers` 是拉这个地址**必须**带的请求头。B 站 app 通道的地址不能带 Referer、
web 通道必须带，弄反了 CDN 直接 403 —— 所以别自己猜，直接用这里给的。

录像的写法（复用已解析的地址与请求头，不用访问播放器对象）：

```python
import subprocess


def on_event(self, event, payload):
    if event != api.EVENT_STREAM_RESOLVED:
        return
    source = payload["source"]
    args = ["ffmpeg"]
    if source.headers:
        args += ["-headers", "".join(f"{name}: {value}\r\n"
                                    for name, value in source.headers.items())]
    filename = source.room_id.replace(":", "_") + ".flv"
    args += ["-i", source.url, "-c", "copy", filename]
    subprocess.Popen(args)
```

此例只展示取流参数；插件须保存子进程句柄，在停止或 `on_unload` 中收尾，并自行处理失败和重连。需要本体统一管理录制、缓存和退出时，使用前面的录制服务。

## 二、平台（让本体认识 B 站以外的站）

实现 `matches` / `room_info` / `play_url` 三个钩子并注册：

```python
class MyPlatform(api.Platform):
    kind = "douyin"
    label = "抖音"
    room_input_hint = "抖音直播间链接"  # 可选：添加窗口按装载平台显示

    def matches(self, room_id): ...      # 判断房间号是不是本平台
    def room_info(self, room_id): ...     # -> api.RoomInfo 或 None
    def play_url(self, room_id, quality=250): ...  # -> (url, 画质, 通道[, 请求头])
    def room_url(self, room_id): ...  # 可选：直播间 http(s) 网页地址；空串则不显示浏览器入口


class MyPlugin(api.Plugin):
    def on_load(self, context):
        context.register_platform(MyPlatform())
```

房间号写成 `<kind>:<房间号或链接>`（例如 `douyin:123456`），用来和 B 站的纯数字房间号区分。
完整骨架见 `plugins_user/_template_platform/plugin.py`。

### 格子播放与关注卡片

频道来源、列表解析、预设数据和图片资源由插件提供。宿主复用原生添加面板、列表筛选、关注文件夹和播放器。需要下面的频道列表接口时，可在加载前检查 `hasattr(api, 'RoomList')`。初版 v0.8 的 `Platform` 已能提供单个房间，但没有这个接口。

平台可以实现 `room_input_presets() -> list[RoomInfo]`。宿主在打开添加直播间面板时读取预设，此方法在界面线程运行，直接返回本地频道元数据。预设卡片使用稳定房间 ID，平台的 `matches`、`room_info` 和 `play_url` 应支持这些 ID。用户点选后，宿主按当前文件夹导入关注卡片；从空格打开时也只添加到关注。

提供多频道来源的平台可以实现可选的 `room_list(room_id, cancelled) -> api.RoomList`。宿主使用 `matches` 和 `normalize` 选择平台并标准化输入，在添加直播间的后台线程调用 `room_list`。插件应在解析和网络读取之间检查 `cancelled()`。宿主将 `RoomList.rooms` 中的 `RoomInfo` 显示在频道选择窗口，使用条目的 `extra['import_group']` 分组。用户确认后，`RoomList.store` 可在主线程接收已选房间 ID 并保存播放所需的数据。用 `choose=False` 返回唯一房间可沿用普通添加和上墙流程。文件导入的平台可通过 `room_input_file_filter` 声明 Qt 文件过滤器，例如 `播放列表 (*.example)`。文件选择和粘贴链接使用相同的归一化和解析流程。

已关注的频道由 `rooms_status(room_ids)` 和其他平台一起刷新。可以用 `extra['live_known'] = False` 表示尚未确认开播状态。平台设定 `live_from_playback` 后，宿主也会用原生播放器实际出画确认开播。需要从本地恢复旧卡片资料时，可实现 `restore_follow_rooms(rooms)`，在界面线程就地补齐名称和标题。

平台可以实现 `room_card_branding(room_id) -> dict`。宿主在创建和恢复关注卡片时于界面线程调用，只读取本地元数据。可用键为 `avatar_path`（包内头像图的绝对路径）、`badge_path`（包内平台角标图的绝对路径）、`badge_from_avatar`（复用 `RoomInfo.face` 加载的头像）和 `label`（角标提示与无障碍名称）。没有专属标识时返回空字典。此接口只影响关注卡片的图像，平台归属和播放仍使用原来的 `kind`。

将 `capture_first_playback_cover` 设为 `True` 可为缺少本地封面的关注卡片生成封面。宿主在画面墙进入正常视频播放时从当前播放器异步获取首张可用画面，保存到原有封面缓存。

添加时使用平台的 `normalize` 标准化输入，后台 `room_info` 构建关注卡片。
卡片拖入画面墙或右键“加入画面墙”后，后台 `play_url` 的结果交给 libmpv
格子播放；请求头随流地址传给播放器。可选 `room_quality_options` 返回
`[{"qn": 10000, "desc": "原画"}]`，未实现时沿用原有菜单。
画质由播放源决定时，返回单项 `[{"qn": 0, "desc": "源自适应"}]`。宿主在取到原生播放器报告的实际分辨率前显示这条说明，出画后显示宽高数值。两者均为只读。

需要按来源编码选流的平台可实现可选方法
`play_url_for_codec(room_id, quality=250, *, codec="avc")`，返回
`(url, actual_quality, platform_profile, headers, actual_codec)`。
非 B 站只会收到 `hevc` 或 `avc`，不会收到 `av1`；全局/单窗 AV1 偏好
在本体取流阶段转换为 HEVC → H.264，H.264 偏好只请求 H.264。
实现必须依据接口编码字段或 HLS CODECS 验证来源，不能仅修改 URL 或容器来宣称编码。
没有目标格式时抛 `api.StreamCodecUnavailable`；网络与登录异常保留原含义。
登录明确失效时停止编码轮换；HEVC 取流失败可尝试 H.264，全部失败仍回报取流错误。
平台通道名继续返回原 `kind`，请求头和画质属于实际选中的来源。
旧版 `play_url(room_id, quality)` 无需改签名；兼容路径不猜测实际编码，
播放后通过解码器读数展示格式。预览仍走 `preview_url`。

平台实现 `rooms_status` 供后台刷新，返回以带平台前缀的房间号为键的字典，
字段与 `RoomInfo.as_dict()` 一致。网络失败不能返回伪造的下播状态。
如果平台能确认该主播最近一次直播的时间，可在 `rooms_status` 的对应房间中提供 `last_live_ts`（Unix 秒）。
没有可靠历史时请省略该字段。当前场次计时 `live_start_ts`、预约时间和最近观看时间都不能代替它。
关注页的「范围」按本机自然日计算近 7、30 或 90 天，包含今天。当前正在直播或本机在区间内见过直播时，优先排除「未见开播」。
没有平台历史时，只有每天至少一次明确状态且未见直播才匹配「未见开播」。轮询间隔或关机期间可能漏记。
无法判断当前状态时，请提供 `live_known=False`，该次结果不计入本机有效观测。

平台可通过 `RoomInfo.extra['display_room_id']` 及状态字典提供显示用房间号（字符串），
供关注栏与画中画选择器搜索；该字段随平台房间资料保存，不能替换播放与弹幕使用的 `room_id`。
抖音平台若能取得主播个人资料头图，可通过 `RoomInfo.extra['banner_url']` 或状态字典的
`banner_url` 提供图片地址；紧凑卡片和主播相关通知优先使用它，缺失或下载失败时裁切直播封面。
虎牙、斗鱼等传统直播平台始终使用封面；平台标识沿用现有 Logo。
平台请求必须有超时；本体分别处理平台与 B 站房间，不会把前缀房间号传给
B 站取流、在线人数或弹幕接口。宿主通过平台可选的 `preview_url` 和 `danmaku_client` 接入悬停预览与弹幕；具体能力由已安装插件提供。

平台弹幕客户端可提供可选的 `local_echo = Signal(dict)`。官网确认受理且返回精确消息 ID 后，
用此信号发送 `kind="danmaku"`、`self_sent=True` 和 `uid`、`uname`、`text`、`message_id`。
宿主只在当前订阅的弹幕栏和画面显示，沿用屏蔽设置。真实广播仍通过 `message` 发送，
即使已回显也会进入回看和 `EVENT_DANMAKU`。客户端应给本人广播标记 `self_sent=True`。
同一订阅内按发送者和消息 ID 去重显示。抖音广播保留外层 `message_id` 与内层
`common_message_id`，任一均可匹配回执。两个 ID 均以十进制字符串传递。

点播等非直播媒体可在格子房间字典中声明
`room[api.ROOM_SUPPORTS_LIVE_DANMAKU] = False`（字段名 `supports_live_danmaku`）。
本体据此排除弹幕栏来源候选、自动选择、直接指定和拖放，并停止对应实时弹幕订阅。
未声明的既有直播房间继续可选，包括尚未开播的房间；不按 `live=False` 一概排除。
此能力仅限制实时直播弹幕来源，不控制插件按视频时间轴提供的历史弹幕。

卡片基本资料与格子位置随配置保存，启动时状态为待刷新，后台恢复播放。
禁用或删除插件后保留关注与位置，在格子提示启用插件。
国内直播平台安装在 `plugins_user/domestic_live`，支持虎牙、斗鱼和抖音；
海外直播平台安装在 `plugins_user/global_live`，支持 Twitch 和 YouTube。
使用与验收步骤见独立插件仓库中各插件的 README。

同一个 `kind` 注册两次会直接报错 —— 静默覆盖会让两家插件互相打架，不如当场炸出来。

## 三、发弹幕

B 站弹幕的接收、显示和发送，以及表情与礼物界面，均随本体提供。其他平台可继续使用以下旧式发送器接口：

```python
class MySender(api.DanmakuSender):
    def available(self):
        return True, ""                 # (能不能发, 不能发的原因)

    def send(self, room_id, text):
        return True, "已发送"            # (成功?, 给用户看的说明)


class MyPlugin(api.Plugin):
    def on_load(self, context):
        context.register_danmaku_sender(MySender())
```

## 四、格子右键菜单

```python
def tile_actions(self, tile):
    return [("开始录制", lambda: start(tile.room))]
```

返回 `(显示文字, 回调)` 的列表。回调在界面线程同步执行，普通 Python 异常由本体捕获并打印到 stderr。
在「设置 → 菜单管理 → 画面右键菜单」中可按插件开关、排序，也可在插件内单独隐藏或移动动作。
菜单文字会变化或有重名时，建议返回 `(显示文字, 回调, 稳定动作 ID)`，例如 `("开始录制", start, "record")`。同一插件内 ID 应唯一，开关状态变化时沿用同一 ID。旧格式按显示文字和同名出现顺序识别。
本体会在打开设置时向有房间的格子查询可用动作。`tile_actions` 应仅生成菜单项，把实际操作放在回调中。

## 五、插件自己的配置

```python
context.setting("show_badge", True)           # 读
context.set_setting("show_badge", False)     # 写，并通知本体落盘
```

存在当前数据目录 `utils/config.json` 的 `plugins.<目录名>` 段下，由本体的保存回调落盘。源码版或便携版默认在程序旁，安装版及迁移后的目录见前面的目录约定。

### 剪辑字幕复用同传模型

活动的 `ddcut_replay` 插件可在界面线程调用 `context.live_translation_model_paths()` 获取同传已保存的本地路径快照。可能包含 `setup_directory`、`model_dir`、`python`、`local_model` 和 `local_server`。不提供密钥、服务地址或其他配置。调用方须检查文件是否可用。其他插件或已停用的上下文获得空字典，旧宿主可用 `getattr` 判断接口是否存在。

## 边界与保证

- **回调与线程**：生命周期、界面注册、配置读写、凭据和录制桥接在 GUI 线程使用；事件在派发线程同步执行，管理器不自动创建后台线程。平台的 `room_info`、`rooms_status`、取流及关注读取由宿主工作线程调用，`matches`、`normalize` 等同步查询应快速返回。耗时任务由插件自行管理；`post_gui`、`notify`、`notify_card`、`dismiss_notification`、`request_login` 是下文明确允许工作线程调用的接口。
- **普通异常隔离**：`on_load`、`on_event`、`tile_actions`、菜单回调中的普通 Python 异常由本体捕获。此机制不能隔离主线程阻塞、原生库崩溃或插件进程权限。
- **装载顺序**：清单声明 `replaces` 的插件先装载，两组内部各按目录名排序。同一个平台被两个插件注册会报错。
- **卸载**：实际退出时先收尾本体录制，再发 `app.closing`、调 `on_unload()`，然后存配置、释放播放器；隐藏到托盘不卸载插件。
  插件起的线程要在这里停掉，否则 Qt 退出时会崩。
- **插件不是沙箱**：它拿到的是真实窗口对象和进程权限。这是刻意的取舍 ——
  录像、抓别的平台这类事本来就需要完整的网络和文件访问。

## 格子内控件扩展

只适用于单一平台的控件可先检查 context.register_platform_tile_control 是否可调用，再传入平台 ID、控件 ID、工厂和 priority。工厂在格子首次收到 platform 匹配的房间时创建控件，创建后仍收到所有切换通知，须自行处理离开平台时的隐藏与取消。卸载前一直未匹配的工厂不会执行。旧版宿主和通用控件使用以下原接口。

插件可调用 `context.register_tile_control("controls", factory, priority=100)`。
`factory(TileControlContext)` 返回 `ddm.plugins.TileControl`；其中 `parent` 是本体管理的
容器，`room` 是房间副本，`invalidate_layout()` 请求重新分配底栏空间。
`TileControl(widget, minimum_width=90, preferred_width=240)` 可覆盖
`set_room(room)`、`interaction_active()` 和 `shutdown()`。每个格子（包括初始空格子）
只构造一次；每次房间赋值均通知。插件自行隐藏不支持房间的 widget，本体独立隐藏宽度
不足的容器。优先级高的先分配，优先级相同时保持注册顺序。
不支持的房间无需重新注册，移除格子或卸载时 `shutdown()` 只调用一次。
注册在 `on_load` 成功之后生效；不要修改格子私有布局或包裹本体方法。

需要独立时间轴时，在工厂返回前用 `hasattr(TileControl, 'timeline')` 探测支持。
将一个固定高度的独立 `QWidget` 赋给 `control.timeline`（例如高 22 像素，最多一行 36 像素）。
宿主接管时间轴的父子关系、显隐和释放，在底栏按钮上方横向铺满，两侧各留 6 像素。
插件自行设置时间轴的可用状态，拖动时让 `interaction_active()` 返回真。
插件显示或隐藏主控件后调用 `invalidate_layout()`。主控件主动隐藏时收回整行。
多个时间轴按注册优先级选一个。格子至少 320 × 140 时，即使下方主控件放不下，时间轴仍可显示。
小于该尺寸、画中画或本体回看模式下隐藏时间轴和对应的主控件。
用 `not control.timeline.isHidden()` 判断时间轴是否分配到空间，底栏自动收起时仍可更新进度。

录制相关的紧凑按钮可在 `TileControl` 子类中设置
`placement = 'before_recording'`，进入弹幕设置与录制按钮之间的底栏区域。
可覆盖 `shortcut_sequence()` 返回单次按键的 `QKeySequence`，并在
`activate_shortcut()` 中复用按钮的操作。快捷键作用于鼠标所在格子或当前全屏格，
输入框有焦点时交回文本输入。仅当前可用、且有底栏空间的控件参与匹配。

播放控件的圆角弹窗可通过 `getattr(ddm.ui, 'paint_playback_popup', None)` 探测材质绘制入口。
支持时，在透明弹窗的 `paintEvent` 中传入 `(popup, painter, rect, radius)` 绘制底板，并设置
`playbackGlassPopup` 属性为 `True`，让弹窗在宿主修改毛玻璃设置时重绘。弹窗应保留所属窗口的
Qt 父子关系。旧宿主使用插件自己的底板绘制。

带设置控件的锚定菜单可以探测 `ddm.ui.PlaybackSettingsMenu`，将它用作 `QMenu` 基类，构造时传入
弹窗的 Qt 父控件以及 `settings_owner=context.window`。本体负责在显示时应用系统毛玻璃和底色不透明度，
并在可见时响应本体的材质设置变更。菜单中覆盖底板的容器需要使用透明背景。旧宿主可继续使用 `QMenu`。

## 格子字幕覆盖层

插件可在 GUI 线程调用以下接口，在当前播放格上显示宿主管理的独立字幕，不需要把文本写入弹幕列表或访问播放器内部状态：

```python
context.set_tile_caption(
    tile,
    original="原文",
    translated="译文",
    style={"mode": "both", "lines": 2, "opacity": 65,
           "width": 80, "height": 18, "font_size": 24},
    visible=True,
    on_style_changed=lambda tile, style: save_caption_preferences(tile, style),
)
context.clear_tile_caption(tile)
```

`mode` 支持 `both`、`original`、`translation`；`lines` 为 1–4；`opacity` 为 0–100；`width` 为视频宽度的 20%–100%；`height` 为可用高度的 8%–45%；`font_size` 为 10–64 px。字体过大时宿主按当前字幕框高度安全截断。黑色背景按每行实际文字宽度绘制，不覆盖整个字幕框。

样式另支持 `x`、`y`（0–100，分别表示字幕框在剩余横向／纵向可移动空间中的位置，默认 50／100）及 `locked`（默认 False）。未锁定时拖动文字区域移动、拖动右下角缩放，双击恢复位置与大小；右键可锁定、切换原文／译文、调整字号或复位。锁定后鼠标穿透，插件应在自己的面板或格子菜单提供解锁入口。位置随视频大小及播放栏安全区域归一化，不保存绝对屏幕坐标。

`on_style_changed` 是可选的 GUI 线程回调 `(tile, style_dict)`，只在用户完成手势或点击快捷操作时触发，正文不进入样式。插件自行保存偏好并在下一次写字幕时带回；宿主不复制插件设置。回调随所有者接管、清除或卸载断开，旧所有者不能收到新字幕编辑。旧宿主可能不接受此关键字，可省略它回退到静态覆盖层。

`context.create_caption_preview(parent)` 返回使用同一渲染器和手势的嵌入式设置预览，提供 `set_style(dict)` 和 `styleChanged(dict)`；预览始终可操作，保留传入的真实锁定偏好，不创建 native 浮窗。`context.room_presentation(tile)` 返回房间 ID、名称及与画中画选择器相同的缓存头像 `pixmap`，无网络或截图操作；插件可用它构建房间多选界面。

职责边界：`video_caption.py` 拥有当前字幕与样式、绘制和 native 层级；`caption_geometry.py` 计算归一化安全位置；`caption_interaction.py` 处理编辑手势与快捷菜单；`caption_toolbar.py` 将图标快捷栏居中放在字幕框上方，背景跟随字幕的黑底透明度；`caption_preview.py` 复用真实渲染组件并桥接预览参数；`plugin_types.py` 维护回调所有权与公开预览／房间展示入口。预览与实际字幕通过映射交换值，不共享可变控件状态。

未锁定字幕悬停时显示图标栏，提供显示内容、字号、位置复位和锁定；鼠标离开字幕及工具栏后收起。工具栏跟随字幕并限制在视频安全区域，清除、隐藏和销毁字幕时一并回收。锁定后仍从格子右键或设置页解锁。

字幕覆盖层不进入弹幕队列，显示状态与 `video_danmaku.set_enabled()` 独立；关闭弹幕不关闭字幕，清除字幕后再开启弹幕也不会恢复字幕。视频源本身包含的字幕仍由视频播放，与插件字幕开关无关。

本体冻结构建显式保留 `tarfile` 和 `bz2`，供独立插件在用户确认后准备 `.tar.bz2` 模型；只提供标准库能力，模型选择、下载、校验及同意流程仍由插件自身负责，导入 ZIP 不执行插件安装逻辑。

字幕使用宿主的独立覆盖层，位于视频、弹幕和醒目留言之上；全屏显示，画中画隐藏。播放栏显示或收起时，字幕安全区域随可用画面高度调整。字幕不会进入 `VideoDanmaku` 的弹幕轨道，真实弹幕仍可经过字幕区域；清除字幕不会停止插件任务。

`set_tile_caption()` 返回 `False` 表示当前宿主不支持覆盖层，插件应回退到自己的独立字幕窗。字幕正文不写入宿主日志或插件设置。

需要把译文与直播内容对齐时，可调用 `context.begin_caption_playback(tile, source, url)`。传入这格最近一次 `stream.resolved` 的原始 `StreamSource` 和已就绪的 `http://127.0.0.1:端口/路径` 音画中继。此入口仅替换该格播放器的输入，录制等消费者仍使用原始来源。插件负责中继的缓存、时间戳和关闭。

返回的租约通过 `position()` 给出中继容器时间轴上的音频播放秒数，尚未播放、暂停或等待缓存时返回 `None`。`active` 表示此租约是否仍拥有该格。换源、停止和卸载会释放租约。停用同步时调用 `close()` 以恢复普通播放。已被替换的租约可安全重复关闭。每格仅能有一个租约，原来源失效或发生冲突时抛出 `RuntimeError`。

租约的 `update_metrics(mapping)` 可提供 `speech_pts`、`first_zh_error_ms`、`final_zh_error_ms`、`source_error_ms`、`segment_id`、`shown`、`total`、`delay_seconds`。宿主只接受这些字段的有限数值。MCP 的 `get_state` 在该格 `caption_playback` 中返回这些指标和 `position`。

字幕所有者由 PluginManager 维护，公开接口位于 `plugin_types.py`。失活上下文不能再写入字幕，但可以清除仍属于自己的字幕；不会清除后续由其他上下文接管的内容。装载失败、卸载、格子换房和关闭均清理相应字幕。

## 登录快照与交互状态

`context.credentials(platform)` 返回 `CredentialSnapshot(platform, generation, values)`，
未注册的平台返回 `None`。`values` 为独立只读映射，快照 repr 不输出密钥。
`account.changed` 事件只包含 `platform`、`generation`；读取新快照获取当前凭据。
本体目前为 `bilibili` 提供 `SESSDATA`、`bili_jct`、`buvid3`，继续使用本体登录入口。
工作线程使用事先捕获的副本，不得在线程中访问这些 GUI 接口。

发现设备标识后，可在 GUI 线程调用
`context.update_credentials("bilibili", {"buvid3": value}, expected_generation=generation)`。
旧账号代次返回 `False`；未知字段或不支持的更新抛出 `ValueError`。
本体仅在设备 Cookie 为空时接收并持久化，保留后来登录取得的设备身份。
此更新不推进账号代次；`account.credentials_updated` 仅包含平台、代次与字段名列表。
禁止把凭据写入插件设置或日志。

控件的 `interaction_active()` 可为编辑焦点、输入法组合、打开的弹窗返回 `True`，
本体据此保持全屏控件可见（包括指针离开格子时），并暂缓播放器快捷键，
即使指针位于其他格子。隐藏或禁用的控件不参与查询。

## 通知与登录入口

`context.notify(message, *, rooms=(), kind="info", on_click=None) -> bool`
将通知排入 GUI 线程，沿用主窗口上方的通知栏。`kind` 支持 `info`、`warning`、`live`；
`rooms` 是房间字典序列，调用时复制，用于展示头像。需要让用户识别失败房间时，
插件应同时把捕获的房间名和房间号写入 `message`，不依赖后来已切换的格子状态。
`on_click` 是可选无参函数，点击会先关闭通知再执行它；异常由本体隔离。

`context.request_login(platform, *, reauthenticate=False) -> bool`
通过本体已有的登录界面登录指定平台，`reauthenticate=True` 直接进入重新验证流程。
调用总是排入 GUI 队列，因此可安全地在通知点击动作中调用，不会让模态登录窗口
嵌入通知的鼠标回调。网络错误、余额不足或权限不足不应自动要求重新登录；
仅当接口明确拒绝凭据或账号尚未登录时提供该动作。

```python
context.notify("【示例主播（房间 120）】发送失败：登录失效，点击重新登录",
               rooms=({"room_id": "120", "uname": "示例主播"},), kind="warning",
               on_click=lambda: context.request_login("bilibili", reauthenticate=True))
```

这两个接口允许工作线程调用，返回 `True` 表示已接受排队，不保证窗口稍后仍可显示。
没有窗口或相应能力时返回 `False`；插件装载失败、管理器卸载、主窗口关闭或 Qt 对象
销毁后，待处理调用和保留的点击动作均失效。插件仍须自行检查请求的账号、房间和
控件生命周期，过滤已经过期的后台结果；无需访问本体私有通知字段或登录字段。

### 带操作按钮的通知卡片（开发中）

同一条提醒需要“回看”和“详情”等多个操作时，可让本体显示卡片。用 `callable(getattr(context, "notify_card", None))` 探测支持情况，旧版仍可调用 `notify`。

```python
def show_burst(context, room, count, replay, details):
    """room 是事件发生时的房间快照，replay 和 details 是绑定该事件的无参回调。"""
    name = room.get("uname") or str(room["room_id"])
    message = f"30 秒内收到 {count} 条弹幕"
    card = getattr(context, "notify_card", None)
    if not callable(card):
        return context.notify(f"高能雷达 · {name} · {message}，点击回看",
                              rooms=(room,), on_click=replay)
    return card(message, title="高能雷达", subtitle=name, rooms=(room,),
                actions=(("回看爆点", replay), ("查看详情", details)),
                key=f"burst:{room['room_id']}", position="bottom_right",
                duration_ms=3000, background_opacity=0.85)


def hide_burst(context, room_id):
    dismiss = getattr(context, "dismiss_notification", None)
    return callable(dismiss) and dismiss(f"burst:{room_id}", history=False)
```

`context.notify_card(message, *, title='', subtitle='', rooms=(), kind='info', actions=(), key=None, position='top_left', duration_ms=None, banner=True, history=True, max_visible=3, icon='', background_opacity=1.0, progress=None, group=None, merge=False, on_close=None) -> bool`

| 参数 | 行为 |
| --- | --- |
| `title`、`subtitle`、`message` | 标题留空时使用插件名或 ID。副标题与正文按纯文本显示。长内容在横幅上省略，开启历史记录后可在通知中心查看完整正文。 |
| `rooms`、`kind` | 与 `notify` 相同。房间信息用于展示，点击不会自动跳转到房间。 |
| `actions` | 最多两组 `(按钮文字, 无参回调)`。点击正文执行第一个操作，没有操作时不跳转。 |
| `key` | 同一插件内用相同非空字符串更新原卡片，如示例中每个房间只保留最新爆点。省略时每次独立创建。更新会替换操作，按下后卡片发生更新时，松开不会误触新操作。 |
| `position`、`max_visible` | 在窗口四角选择 `top_left`、`top_right`、`bottom_left` 或 `bottom_right`。同一插件在同一角最多同时显示 1～5 张，超出时收起最早的横幅。 |
| `duration_ms` | 省略时沿用本体同类通知时长。可指定 500～60000 毫秒或用 `0` 常驻。用户的常驻设置优先。 |
| `banner`、`history` | 分别控制横幅和通知中心记录，至少开启一项。横幅遵守本体的通知开关和全屏隐藏设置。 |
| `icon` | 插件目录内的 PNG 相对路径，文件不超过 64 KiB，宽高各不超过 512 像素。加载失败时回退到默认显示。 |
| `background_opacity` | 横幅底板不透明度为 0.4～1.0，文字与按钮不随底板变淡。 |

`context.dismiss_notification(key=None, *, history=True, group=None) -> bool` 撤下本插件指定键的卡片，省略键时撤下本插件的全部卡片。默认一并移除通知中心记录，传 `history=False` 只收起横幅，如上例的 `hide_burst`。

这两个接口均可在工作线程调用，返回 `True` 表示请求已排入 GUI 队列。插件卸载后，未处理的请求和按钮回调失效。

## 内置 B 站直播互动

在本体账号界面登录 B 站后，可从直播格或对应弹幕栏使用弹幕输入、表情和礼物。礼物和表情面板跟随「设置 → 外观」的毛玻璃与底色不透明度。
当前主播提供充电表情时，可在表情面板查看。已解锁的表情可以点选，发送前会重新核对当前账号与房间的权限，发送结果以 B 站返回为准。
表情面板用白色闪电标识充电表情。「设置 → 弹幕」的预览会实时更新字体、字号和表情大小。「显示弹幕栏字号滑块」默认关闭，开启后在弹幕栏顶部显示滑块。表情大小可设为 25% 至 400%，同时用于弹幕栏和画面弹幕。「联动调整」默认开启，两类表情共用上方比例，关闭后恢复 Unicode emoji 和 B 站默认表情的独立比例。
两类表情使用相同的字号基准。弹幕栏预览分别使用装扮表情「贴贴」和默认表情分类中的「[dog]」。素材来自 B 站图床的 [「贴贴」原图](https://i0.hdslb.com/bfs/garb/83047f97169d8e85ebc7fb507148a5b04ec43e74.png) 和 [「[dog]」原图](https://i0.hdslb.com/bfs/live/4428c84e694fbf4e0ef6c06e958d9352c3582740.png)。

新版宿主自动使用内置实现，磁盘上保留原 `bili_live` 插件目录及表情排序数据以便回退。插件商店仅面向仍独立分发的功能。
内置实现位于 `ddm/bili_interaction/`，源自 DD_Monitor_Plugins 的 `bili_live`，作者 reon-nynes，迁移基线为包含弹窗材质接入的提交 `eac153e`，沿用 LGPL-2.1。

### 控件居中与宽度预算

格子把全部可用控件放进一个居中的扩展区域，按优先级、注册顺序分配宽度。
使用弹幕布局时，弹幕栏对应房间的扩展区域移到弹幕栏下方，使用该栏的可用宽度；其他格子保留各自底栏控件。切回普通布局或进入单格全屏时恢复原位置。移动复用同一控件，不重新创建输入框或清除草稿；不支持当前房间时隐藏发送区域。
该区域最多为 `min(520, max(300, int(tile_width * 0.45)))` 逻辑像素；
空间不足时收窄并限制在现有播放器按钮之间，低优先级控件的最小宽度放不下时隐藏。
200 像素等窄格优先保留音量、录制及全屏入口；插件不能依赖其控件始终可见。
`preferred_width` 是多控件分配时的偏好，单个控件可以扩展到区域上限。
控件自行改变可用性、可见性或宽度声明后，调用 `invalidate_layout()`。
B 站互动由本体提供，其他平台的互动能力通过插件扩展。

格子控件可实现 `TileControl.focus_input()`，聚焦自己的输入并返回 `True`；默认返回 `False`。本体弹幕输入快捷键按优先级向可见且启用的控件请求聚焦，不访问平台专用输入框。`interaction_active()` 应覆盖输入焦点与浮窗交互，以保护全屏控制条。

画面弹幕与弹幕栏均通过左键单击打开透明底的横向“复制 / +1”悬浮功能栏。画面弹幕悬停时仅暂停该条，不再自动弹出；弹幕栏消息悬停时显示圆角高亮，功能栏打开期间保留高亮。“+1”复用实现了 `focus_input()` 的发送控件：在该控件内找到唯一的、同一窗口下可编辑的 `QLineEdit`，填写原文并派发 Enter，继续使用插件既有的登录、发送中状态和协议检查。不会直接请求平台发送接口，也不会把礼物或其他弹窗中的输入框当作发送入口。布局空间不足而隐藏的发送区仍可复用；插件隐藏或禁用自身控件时不可用。功能栏保存打开时的房间号，切房后不发送；超过输入框长度限制时不截断发送。

独立表情消息（`dm_type=1`）保留 `emoticon_unique`，通过可选的 `TileControl.repeat_message(event)` 发送。控件应复用自己的表情发送流程及登录、忙碌检查，并返回是否已受理；默认返回 `False`。本体在调用前检查房间是否仍相同及控件是否可用。缺少表情编号或插件未实现该接口时禁用表情“+1”，不退回发送描述文本；复制仍使用原文本，混合文字的行内表情继续走普通文字发送。

## 从资源管理器打开文件（配套开发接口）

插件可在 `Plugin` 上声明小写后缀元组 `document_suffixes = ('.ddcut',)`，并实现 `open_document(self, path)`。Windows 打开命令使用 `--open-file "%1"`，文件名是单独的参数。宿主在主窗口就绪后，将存在的文件路径以 `pathlib.Path` 传给第一个匹配的已启用插件。插件应先校验文件，再切换工作区。异常由本体显示，文件路径不会通过事件广播给其他插件。

源码开发版普通启动允许多开，同一用户、同一数据目录的文件请求由首个实例接收。打包版沿用单实例通道。插件负责提供文件关联的启用与取消入口，旧宿主可用 `hasattr(api.Plugin, 'document_suffixes')` 判断是否支持。

## 独立工作区入口（配套开发接口）

`context.register_workspace_control(control_id, tool_button, priority=0)` 将插件的 `QToolButton` 注册到可搜索的功能中心，返回是否有可用侧栏。无界面宿主返回 False，插件可保留旧入口；没有插件时仍可从功能中心进入插件商店。

按钮的 QAction、选中状态和点击行为继续由插件负责。宿主管理按钮顺序、图标主题以及展开/收起/竖屏的位置；竖屏入口跟随顶部横栏，不改动原账号/布局/设置区域。注册期间宿主接管按钮的父控件与图标呈现，使用透明底的图标；不可自行挪动已注册按钮。

独立工具窗口可用按钮的勾选状态表示打开或关闭。各入口的勾选状态独立，打开或关闭工具窗口时保留当前中央功能页及导航选中状态。需要占用中央内容区的插件通过 `context.show_workspace()` 请求切换，由宿主管理中央页互斥。

使用稳定的插件内 ID，以 priority 升序排列。同一 owner/ID 重复注册会拒绝；停用后拒绝新注册。`unregister_workspace_control(control_id)` 在插件收尾时注销并延迟释放按钮，卸载或装载失败也会按插件归属兜底清理。

插件可在已注册按钮上设置布尔属性 `workspaceRunning` 并调用 `update()`，表示功能实际运行中。功能栏和功能中心保留插件按钮或 QAction 提供的原始图标及颜色。宿主在按压/悬停变换之后，在按钮右上角单独绘制 7px 绿色圆点；该状态独立于菜单展开、选中和焦点，停止时设置 False。插件仍持有实际业务状态，宿主只绘制指示，不触发后台任务。侧栏图标按按钮屏幕的设备像素比请求，避免高 DPI 下先生成小图再放大。

插件可在注册前将按钮的 `dockMotion` 设为 `slide-in-left`，鼠标移入时在图标背后绘制向右掠过的短线，图标保持原位。键盘操作和关闭系统动画时不播放线条动效。


横屏时全局按钮使用独立的 48px 功能轨，关注卡片区域保留原宽度。首次按优先级固定前两个插件，用户可按需取消或固定任意数量的已注册功能；固定区超出可用高度时可滚动查看，功能中心仍支持搜索和滚动。固定偏好保存在 `ui.workspace_pins`，取消全部固定也会保留。功能中心中的操作调用原按钮，不复制插件逻辑或停止后台任务。竖屏时，功能中心右侧按固定顺序显示能完整放下的插件图标，不挤占常驻工具。其余入口仍可从功能中心打开。缩放窗口和切换方向不会改写固定偏好。

关注管理集中在标题的“＋”与“更多”菜单；布局、画中画、通知、外观、设置移入功能轨，账号入口仍在关注区底部。关注支持直播中筛选和卡片／列表切换；收起后保留原有头像窄栏及功能轨。

### 嵌入主界面的功能页

`context.show_workspace(widget, manages_content=False, pause_wall_playback=False, supports_portrait=False)` 将 QWidget 嵌入主内容区并替换画面墙显示，返回是否成功。功能页必须使用普通 QWidget 而非独立窗口；返回/关闭页面恢复原内容的可见状态，后台任务由插件管理，不能因返回而取消。播放型功能页可设置 `pause_wall_playback=True`，在显示期间暂停画面墙观看，退出后恢复。录制继续进行，保留的播放器在功能页显示期间静音。

竖屏打开接管中央内容区的插件页时，宿主默认先询问是否切换到横屏。取消时保留当前页面和窗口方向，调用返回 `False`，插件应停止后续启动操作。已适配竖屏的页面可传入 `supports_portrait=True`，兼容旧宿主时应先检查参数支持情况。独立工具窗口、普通弹窗和关注栏扩展页不经过此入口。

如果插件需要等按钮绘制完再加载页面，可在收到请求时保存只读的 `context.workspace_revision`。实际加载前再次读取，数值变化表示已有更新的中央页面打开过，应放弃旧请求。旧版本体没有这个属性，插件可用 `getattr(context, "workspace_revision", None)` 兼容。

在 `context.show_workspace()` 成功后，插件可以按自己的开关调用 `context.collapse_workspace_follow()`，把关注栏收起到头像栏。只有当前内嵌工作区的所属插件可调用此操作。关闭工作区时保留关注栏当前状态，用户可使用宿主控件展开。兼容旧宿主的插件可用 `getattr` 检查接口。

`context.settings_presentation()` 返回本体设置页的材质和滚轮偏好快照。复用 `SettingsWindow` 的插件可以在显示或重新激活时调用 `set_material(values)` 和 `input_focus.set_wheel_speed(values['settings_wheel_speed'])`。设置窗口的 `skinPart` 使用 `settings` 可沿用当前皮肤的设置窗口配色。宿主返回的是可独立使用的字典，插件可自行安排分类和卡片布局。

`context.create_workspace_player(video_widget)` 在 GUI 线程为功能页的 QWidget 创建本体原生播放器。插件在视频承载控件显示后使用 `play(url, profile, headers=None)` 开始播放，通过 `stateChanged` 接收 `connecting`、`buffering`、`playing`、`frozen` 和 `error` 等状态。`set_muted(bool)` 控制声音。页面关闭或插件卸载时调用 `release()` 释放播放资源，重新播放时可创建新的播放器。旧宿主需先检查此方法是否存在。

需要在直播缓存内微调偏移的功能页可传 `live_rewind=True` 保留最近的已播放数据。`cached_seek_ranges()` 返回可跳转区间，`seek_cached(seconds)` 仅接受当前缓存内的目标位置。`playback_timing()` 返回主画面当前媒体位置及可用时长，`play(..., options=decode_media_options(mode))` 可沿用本体的解码模式。

播放器的 `playback_timing()` 返回当前播放秒数和可定位的媒体时长。未知值返回 `None`。可定位时 `seek_to(seconds)` 请求跳到指定播放位置。

`context.create_plugin_widget(plugin_id, capability, parent, **options)` 在 GUI 线程调用已启用插件的 `create_embedded_widget(capability, parent, caller, **options)`。各提供方定义能力名称和选项。提供方缺失或不支持该能力时返回 `None`。提供的控件以调用方传入的容器为父对象，调用方在关闭页面时负责关闭并释放控件。

`context.workspace_background_mask()` 返回本体生效的背景蒙版强度（0 到 100）。关闭蒙版时返回 0。功能页可监听 `context.workspace_background_changed` 更新蒙版强度，无背景控制器时该信号为 `None`。可同时监听 `theme.signals().changed` 更新蒙版颜色。

`context.workspace_background_image()` 返回当前静态背景的 `QImage` 副本。无静态背景时返回空图像，可与 `workspace_background_changed` 配合更新功能页材质。

使用本体 `Tile` 的功能页可以将 `roomDropOnly` 动态属性设为 `True`，保留关注卡片拖放并关闭空状态的添加按钮和右键菜单。

同一时刻只显示一个中央功能页。`show_workspace()` 切换时会先关闭上一页，原有 QAction 和关闭信号随之同步。若上一页拒绝关闭，则保留该页并返回 `False`。自行管理内容显隐的页面（如比赛二路）使用 `manages_content=True`，复用宿主的布局和互斥流程，并继续管理自己的播放、嵌入和收尾。页随主内容区调整大小，主窗口临时隐藏后仍保持当前页，插件卸载时恢复画面墙。

左侧关注图标会正常关闭当前功能页并返回画面墙；若页面在 `closeEvent` 中拒绝关闭，则保留页面及其选中图标。只在关注栏中搜索或浏览不会退出功能页，导航选中状态跟随实际显示的内容。关闭页面不应取消插件的后台任务。

再次点击当前功能页对应的功能栏入口，或在功能中心再次选中该入口，会走同一关闭流程。其他插件按钮继续触发原有动作。

## 独立平台替代组合包（配套0.7.3开发接口）

清单可声明`platforms`提供的平台种类、`replaces`被替代的组合插件ID，以及`inherit_settings`允许继承的设置键；`replaces_platforms`声明旧公开组合包含的平台，用于兼容没有迁移接口的旧包。只有安装器生成文件清单的完整包会接管平台；源码入口模板不会触发迁移。

`context.platform_replaced(kind)`返回当前组合插件的平台是否已由安装的独立包接管，包含独立包被关闭的情况。旧组合入口应跳过这些平台，避免重复注册及关闭后反弹。一个组合包全部平台均有独立包时，宿主跳过组合装载并隐藏其目录项，但保留旧目录和设置。

首次迁移深复制声明的设置并继承旧启用状态，既有新设置优先；后续保存的独立禁用选择不会被旧组合重新启用。平台kind、房间ID及账号存储键保持不变。安装器先建立新设置项，保留安装后立即取消启用的选择。加载失败会清理本次注册的平台，避免留下无主数据。

迁移协调位于`plugin_replacements.py`，插件生命周期和状态仍由原所有者管理。专项`python dev/selfcheck_plugin_replacements.py`只使用临时插件与内存设置。回滚需移除独立包或恢复插件备份；仅关闭独立包会继续阻止组合包提供该平台。

旧公开组合包没有平台接管接口时，宿主等待其原有平台的完整替代组，或提示先更新兼容组合包；部分安装保留旧组，避免重复注册和丢失剩余平台。新增且不属于旧组的平台可以并存。

商店下载线程只验证和安装文件；设置继承、启用及保存由安装完成的主线程回调执行，避免后台任务改写界面所持状态。安装后立即关闭平台的选择同样保留到重启。

## 关注侧栏页面（开发接口）

`context.register_sidebar_page(page_id, widget, title=..., icon=...)` 在展开的左侧关注栏添加一个插件页面入口，返回是否注册成功；无窗口宿主返回 `False`。使用前检查接口是否存在，版本号不保证包含此开发接口。`unregister_sidebar_page(page_id)` 撤掉该入口。可选 `on_filter(text)` 接收共享搜索框的查询；本体保存并恢复关注与各插件页的搜索词，不修改关注标题或上方控件结构，只切换下方内容。

提供可选回调 `on_refresh()` 后，选中该页时，关注栏刷新按钮只调用这个回调。插件通过 `context.set_sidebar_page_refreshing(page_id, busy)` 报告请求的开始与结束。各页分别记录刷新状态，切回关注时恢复直播刷新的进度和提示。未提供回调的页面沿用关注刷新。兼容旧宿主时，先检查 `set_sidebar_page_refreshing` 是否可用，再传入 `on_refresh`。

本体 `sidebar_pages` 持有所属插件、入口和当前页，负责关注/插件页切换、收起/横栏回退及插件卸载时的所有权清理；页面注册后成为 Sidebar 子控件，注销后隐藏并解除父对象，由插件负责停止请求、定时器和删除。页面内容和本地排序由插件唯一持有，不写入本体直播关注集合。该接口不替换中央工作区，也不改变画面墙拖放协议。


## 侧栏卡片拖影（开发接口）

`context.start_sidebar_drag(source, mime, pixmap, hotspot, global_pos, on_finished=callback)` 复用关注卡片的应用内拖动会话，先显示拖影再返回True；忙碌或无GUI时返回False。插件可在True返回后隐藏原位。该路径不进入Windows OLE；需要跨应用拖放的功能继续自行使用原生拖动。使用前检查方法是否存在。

源控件持有MIME直到回调；`on_finished`在放下或取消、释放输入捕获和会话状态后调用一次（源对象仍有效时）。`cancel_sidebar_drag()`只取消当前插件拥有的会话；页面注销、插件卸载或源控件隐藏会取消并释放鼠标/键盘。若source为QAbstractScrollArea，会话滚轮/位置采样使用该控件。平台视频协议与列表排序仍由插件处理。
