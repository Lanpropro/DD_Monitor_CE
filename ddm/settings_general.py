"""Settings general; owned page implementations with legacy exports in dialogs."""
import sys

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget
)
from . import theme
from .config import DEFAULT_SETTINGS, DEFAULT_VOLUME, DECODE_HINTS, DECODE_MODES, codec_settings
from .motion import AnimatedDialog
from .wall_replay_settings import DEFAULT_SPEEDS, replay_speeds
from .ui import ActionButton, SegmentedControl, SelectControl, SettingsSlider, SettingsValueLabel, StepperControl, ToggleSwitch, page_header as _page_head
from .settings_layout import SettingsColumns, SettingsSection, refresh_grid_item, section_grid, settle_page_columns
from .settings_pages import MENU_MANAGEMENT_PAGE_TITLE
from .bili import BILI_CODECS
from .streamer_defaults import entry_quality_choices, entry_quality_value


class CodecSettingsPanel(QWidget):
    changed = Signal(dict)

    def __init__(self, values: dict, parent=None, *, defaults=None, bili_enabled=True):
        super().__init__(parent)
        self._inherit = defaults is not None
        self._defaults = defaults
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)
        self.bili_codec = SelectControl(settings_popup=True)
        self.decode_mode = SelectControl(settings_popup=True)
        choices = (("bili_codec", "直播源格式", self.bili_codec,
                    self._source_choices()),
                   ("decode_mode", "本机解码方式", self.decode_mode, DECODE_MODES))
        for row, (key, title, combo, options) in enumerate(choices):
            label = QLabel(title)
            label.setBuddy(combo)
            combo.setAccessibleName(title)
            combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            grid.addWidget(label, row, 0)
            if defaults is not None:
                name = next((label for label, value in options if value == defaults[key]), "")
                combo.addItem(f"跟随全局（{name}）", "")
            for label, value in options:
                combo.addItem(label, value)
            combo.setCurrentIndex(max(0, combo.findData(values.get(key, ""))))
            grid.addWidget(combo, row, 1)
        layout.addLayout(grid)
        self.decode_hint = QLabel()
        self.decode_hint.setWordWrap(True)
        self.decode_hint.setObjectName("SettingsHint")
        layout.addWidget(self.decode_hint)
        self._update_decode_hint()
        self.decode_mode.currentIndexChanged.connect(self._update_decode_hint)
        self.hint = QLabel(
            "直播源格式决定接收的视频编码；本机解码方式决定用显卡还是 CPU 播放。\n"
            "B站切换前先探测直播源；未提供所选格式、未提供原画或探测失败时，保留当前格式。\n"
            "AV1 仅B站；其他平台选择 AV1 时依次尝试 HEVC、H.264；HEVC 不可用时回退 H.264。\n"
            "本机解码故障只影响当前窗口，自动回退 CPU；兼容硬解可手动选择。"
            if bili_enabled else
            "直播源格式由平台或插件提供。AV1 仅B站；此窗口选择 AV1 时依次尝试 HEVC、H.264。\n"
            "HEVC 不可用时回退 H.264；旧版插件使用兼容取流，实际编码以解码读数为准。\n"
            "本机解码方式可独立调整；解码故障只影响当前窗口，自动回退 CPU。")
        self.hint.setWordWrap(True)
        self.hint.setObjectName("SettingsHint")
        layout.addWidget(self.hint)
        for combo in (self.bili_codec, self.decode_mode):
            combo.currentIndexChanged.connect(lambda _index: self.changed.emit(self.values()))

    @staticmethod
    def _source_choices():
        return [(label, value) for value, label, _ in BILI_CODECS]

    def _update_decode_hint(self):
        mode = self.decode_mode.currentData()
        if not mode and self._defaults is not None:
            mode = self._defaults["decode_mode"]
        self.decode_hint.setText(DECODE_HINTS.get(mode, ""))

    def values(self) -> dict:
        return {key: combo.currentData() for key, combo in
                (("bili_codec", self.bili_codec), ("decode_mode", self.decode_mode))
                if not self._inherit or combo.currentData()}

    def set_defaults(self, defaults: dict) -> None:
        self._defaults = defaults
        for key, combo, options in (
                ("bili_codec", self.bili_codec, self._source_choices()),
                ("decode_mode", self.decode_mode, DECODE_MODES)):
            label = next(label for label, value in options if value == defaults[key])
            combo.setItemText(0, f"跟随全局（{label}）")
        self._update_decode_hint()

    def set_values(self, values: dict) -> None:
        for key, combo in (("bili_codec", self.bili_codec), ("decode_mode", self.decode_mode)):
            blocked = combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(values.get(key, ""))))
            combo.blockSignals(blocked)
        self._update_decode_hint()


class CodecSettingsDialog(AnimatedDialog):
    def __init__(self, values: dict, parent=None, *, defaults=None, bili_enabled=True,
                 status=None):
        super().__init__(parent)
        self.setWindowTitle("当前窗口编解码设置" if defaults is not None else "编解码设置")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)
        layout.addLayout(_page_head(self.windowTitle(),
            "修改后立即应用到此窗口，关闭后保留；切换时会重新连接直播。"
            if defaults is not None else "作为所有窗口的默认值，在外层设置中保存后生效。"))
        self.controls = CodecSettingsPanel(values, self, defaults=defaults,
                                            bili_enabled=bili_enabled)
        layout.addWidget(self.controls)
        if status is not None:
            self.status_label = QLabel()
            self.status_label.setWordWrap(True)
            self.status_label.setTextFormat(Qt.TextFormat.PlainText)
            self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(self.status_label)
            self._status_timer = QTimer(self)
            self._status_timer.setInterval(500)
            self._status_timer.timeout.connect(lambda: self.status_label.setText(status()))
            self.finished.connect(self._status_timer.stop)
            self.status_label.setText(status())
            self._status_timer.start()
        buttons = QHBoxLayout()
        if defaults is not None:
            reset = QPushButton("恢复跟随全局")
            reset.setObjectName("IconButton")
            reset.clicked.connect(self._reset_inheritance)
            buttons.addWidget(reset)
        else:
            cancel = QPushButton("取消")
            cancel.setObjectName("IconButton")
            cancel.clicked.connect(self.reject)
            buttons.addWidget(cancel)
        buttons.addStretch()
        close = QPushButton("关闭" if defaults is not None else "确定")
        close.setObjectName("PrimaryButton")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _reset_inheritance(self):
        for combo in (self.controls.bili_codec, self.controls.decode_mode):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.controls.changed.emit(self.controls.values())
        self.controls._update_decode_hint()


class GeneralSettingsPage(QWidget):
    """Keep one settings binding for the general, playback, wall and follow cards."""

    changed = Signal()

    ITEMS = [
        ("default_muted", "新建格子初始静音"),
        ("audio_follows_room", "交换时声音跟随主播"),
        ("danmaku_follows_room", "交换时画面弹幕跟随主播"),
        ("pane_danmaku_follows_room", "独立弹幕栏跟随主播"),
        ("free_layout_zoom_keep_ratio", "临时放大遵守比例锁定"),
        ("fullscreen_solo_audio", "全屏时独享声音"),
        ("volume_normalization", "音量均衡（减小直播间音量差异）"),
        ("keep_screen_awake", "防熄屏"),
        ("screenshot_clipboard", "自动复制到剪贴板"),
        ("screenshot_save_file", "同时保存到文件"),
        ("sidebar_auto_compact", "自动切换紧凑列表"),
        ("sidebar_compact_background", "紧凑关注卡片显示背景图（Banner／封面）"),
        ("preview_on_hover", "关注栏直播预览"),
        ("sidebar_platform_logos", "显示关注栏平台 Logo"),
        ("wall_seamless", "内部无边界"),
        ("wall_outer_seamless", "外部无边界"),
        ("in_tile_replacement", "画面内替换面板"),
        ("follow_dropped_room", "拖入链接时加入关注栏"),
        ("inherit_custom_grid_layout", "切入自定义网格时沿用原布局"),
        ("bili_live_catchup", "B 站直播默认开启自动追帧"),
        ("bili_smooth_switch", "无感切换"),
        ("show_custom_grid_drag_dashes", "显示自定义网格拖动虚线"),
        ("video_fit", "视频适应"),
    ]

    def __init__(self, settings: dict, parent=None, *, streamer_rooms=None):
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self._checks: dict[str, QCheckBox] = {}
        self._hidden_values = {
            "sidebar_card_mode": bool(settings.get("sidebar_card_mode", True)),
            "freeze_watch": True,
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        layout.addLayout(_page_head("常规", ""))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        row = 0
        grid.addWidget(QLabel("关注列表刷新间隔"), row, 0)
        self.poll_spin = QSpinBox()
        self.poll_spin.setRange(1, 30)
        self.poll_spin.setSuffix(" 分钟")
        self.poll_spin.setAlignment(Qt.AlignCenter)
        # 系统样式的上下箭头在深色下看不见，改用自己画的加减按钮
        self.poll_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.poll_spin.setFixedWidth(90)
        self.poll_spin.setValue(int(settings.get("poll_minutes", 1)))
        self.poll_spin.setAccessibleName('关注列表刷新间隔')
        self.poll_stepper = StepperControl(self.poll_spin)
        grid.addWidget(self.poll_stepper, row, 1, Qt.AlignRight)
        row += 1
        rows = {}
        for key, label in self.ITEMS:
            rows[key] = row
            if key == 'sidebar_platform_logos':
                box = QCheckBox(label)
                grid.addWidget(box, row, 0, 1, 2)
            else:
                from .ui import ToggleSwitch
                box = ToggleSwitch(label)
                title = QLabel(label)
                title.setWordWrap(True)
                if key == 'volume_normalization':
                    title.setWordWrap(False)
                title.setBuddy(box)
                toggle_row = QHBoxLayout()
                toggle_row.setContentsMargins(0, 6, 0, 6)
                toggle_row.addWidget(title, 0 if key == 'volume_normalization' else 1)
                toggle_row.addWidget(box)
                if key == 'volume_normalization':
                    toggle_row.setSpacing(12)
                    toggle_row.addStretch(1)
                grid.addLayout(toggle_row, row, 0, 1, 2)
            box.setChecked(bool(settings.get(key, DEFAULT_SETTINGS[key])))
            if key == "danmaku_follows_room":
                box.setToolTip("交换画面时，弹幕开关和独立样式随主播移动。关闭时，设置留在原格位。")
            if key == "pane_danmaku_follows_room":
                box.setToolTip("关闭后跟随格子。拖到空格时保留原主播和历史弹幕，原位置放入其他主播后再切换。单独选择「跟随主画面」的弹幕栏不受影响。")
            if key == "free_layout_zoom_keep_ratio":
                box.setToolTip("自由绘制时按住 Ctrl 拖动边角临时放大。关闭后允许临时改变锁定的比例。")
            if key == "volume_normalization":
                box.setToolTip("自动调整偏轻或偏响的声音；保存后应用于所有播放格子，仍可独立调节音量。")
            if key == "bili_live_catchup":
                tip = "缓冲积压时短暂加速。默认选择会跨重启保存，画面右键菜单可单独调整本场直播。"
                box.setToolTip(tip)
                title.setToolTip(tip)
            if key == "bili_smooth_switch":
                tip = ("B 站直播手动切换画质、全屏自动提升画质或刷新时，继续播放原直播流，等新画面就绪后再切换。"
                       "两路直播流会短暂同时占用带宽和解码资源。")
                box.setToolTip(tip)
                title.setToolTip(tip)
            if key == "keep_screen_awake":
                tip = "Windows 下，软件运行期间保持屏幕亮起并阻止空闲睡眠。"
                box.setToolTip(tip)
                title.setToolTip(tip)
                box.setEnabled(sys.platform == "win32")
            if key == "wall_seamless":
                box.setToolTip("移除相邻格子之间的间距")
            if key == "wall_outer_seamless":
                box.setToolTip("移除画面墙四周的留白，让画面贴近窗口和侧栏")
            if key == "in_tile_replacement":
                tip = "替换未开播或已下播的主播时，在画面附近直接选择关注主播。关闭后从侧栏打开添加面板。"
                box.setToolTip(tip)
                title.setToolTip(tip)
            if key == "follow_dropped_room":
                tip = "拖入直播间链接时，直接替换松手位置的画面。开启后同时加入本机关注栏，不影响平台关注。"
                box.setToolTip(tip)
                title.setToolTip(tip)
            if key == "inherit_custom_grid_layout":
                box.setToolTip("开启时尽量沿用原布局的格子形状；关闭时按顺序填入单格。手动保存的目标预设优先。")
            if key == "show_custom_grid_drag_dashes":
                tip = "关闭后，拖动时仍显示落点高亮和顶部提示。"
                box.setToolTip(tip)
                title.setToolTip(tip)
            if key == "video_fit":
                tip = "在格内完整显示 16:9 直播，原黑边处露出画面墙背景。"
                box.setToolTip(tip)
                title.setToolTip(tip)
            self._checks[key] = box
            if key == 'screenshot_save_file':
                self._snapshot_file_label = title
                copying = self._checks['screenshot_clipboard']
                copying.toggled.connect(self._sync_snapshot_file)
                self._sync_snapshot_file(copying.isChecked())
            if key == "sidebar_platform_logos":
                # Retain the saved master value and insertion anchor for plugin controls.
                box.hide()
            row += 1
            if key == "sidebar_auto_compact":
                grid.addWidget(QLabel("自动切换数量"), row, 0)
                self.compact_threshold_spin = QSpinBox()
                self.compact_threshold_spin.setRange(2, 200)
                self.compact_threshold_spin.setSuffix(" 个关注")
                self.compact_threshold_spin.setAlignment(Qt.AlignCenter)
                self.compact_threshold_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
                self.compact_threshold_spin.setFixedWidth(112)
                self.compact_threshold_spin.setValue(
                    int(settings.get("sidebar_compact_threshold", 18)))
                self.compact_threshold_spin.setAccessibleName('自动切换数量')
                self.compact_threshold_stepper = StepperControl(self.compact_threshold_spin)
                grid.addWidget(self.compact_threshold_stepper, row, 1, Qt.AlignRight)
                box.toggled.connect(self.compact_threshold_stepper.setEnabled)
                self.compact_threshold_stepper.setEnabled(box.isChecked())
                row += 1
        from .settings_codec_editor import InlineCodecEditor
        self.codec_editor = InlineCodecEditor(settings)
        self.codec_editor.setAccessibleName("编解码设置")
        volume_row = row
        grid.addWidget(QLabel("格子初始音量"), row, 0)
        volume_box = QHBoxLayout()
        volume_box.setSpacing(10)
        self.volume_slider = SettingsSlider()
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(int(settings.get("default_volume", DEFAULT_VOLUME)))
        self.volume_label = SettingsValueLabel(str(self.volume_slider.value()))
        # 直接连接接收控件，避免回调持有父页面并在退出时触发析构重入。
        self.volume_slider.valueChanged.connect(self.volume_label.setNum)
        volume_box.addWidget(self.volume_slider)
        volume_box.addWidget(self.volume_label)
        volume_box.insertStretch(0, 1)
        grid.addLayout(volume_box, row, 1)
        row += 1
        grid.addWidget(self.codec_editor, row, 0, 1, 2)
        row += 1
        from .audio_normalization_ui import AudioNormalizationEditor
        self.normalization_editor = AudioNormalizationEditor(settings.get('volume_normalization_curve'))
        grid.addWidget(self.normalization_editor, row, 0, 1, 2)

        quality_rows = range(row + 1, row + 6)
        default_row, split_row, main_row, secondary_row, hint_row = quality_rows
        split_label = QLabel('按主副画面分别设置')
        self.split_entry_quality = ToggleSwitch(split_label.text())
        self.split_entry_quality.setChecked(bool(settings.get('auto_quality', DEFAULT_SETTINGS['auto_quality'])))
        split_label.setBuddy(self.split_entry_quality)
        grid.addWidget(split_label, split_row, 0)
        grid.addWidget(self.split_entry_quality, split_row, 1, Qt.AlignRight)
        self.entry_quality_controls = {}
        for quality_row, key, title in (
                (default_row, 'entry_quality', '默认起播画质'),
                (main_row, 'main_entry_quality', '主画面起播画质'),
                (secondary_row, 'secondary_entry_quality', '副画面起播画质')):
            label = QLabel(title)
            label.setWordWrap(True)
            combo = SelectControl()
            combo.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
            combo.setAccessibleName(title)
            for value, text in entry_quality_choices(key):
                combo.addItem(text, value)
            combo.setCurrentIndex(combo.findData(entry_quality_value(settings, key)))
            label.setBuddy(combo)
            grid.addWidget(label, quality_row, 0)
            grid.addWidget(combo, quality_row, 1, Qt.AlignRight)
            self.entry_quality_controls[key] = combo
            if key != 'entry_quality':
                self.split_entry_quality.toggled.connect(combo.setEnabled)
                combo.setEnabled(self.split_entry_quality.isChecked())
        quality_hint = QLabel('双击加入、拖入或替换直播时生效。主播单独设置的画质优先。\n'
                              '使用平台默认画质时，支持自动画质的平台会按网络情况调档。')
        quality_hint.setObjectName('SettingsHint')
        quality_hint.setWordWrap(True)
        grid.addWidget(quality_hint, hint_row, 0, 1, 2)

        viewing_row = grid.rowCount()
        self._add_bili_viewing_controls(grid, viewing_row, settings, streamer_rooms)
        from .settings_categories import CategoryPage, InterfacePreferences, VolumeWheelSettings, WindowPreferences
        self.playback = CategoryPage('播放与声音', self)
        self.wall = CategoryPage('画面墙', self)
        self.following = SettingsColumns(self)
        self.following.hide()
        self.window_options = WindowPreferences(settings)
        self.interface = InterfacePreferences(settings)
        self.wheel = VolumeWheelSettings(settings)
        self.sections = section_grid(grid, (
            ('viewing', 'B 站直播', range(viewing_row, viewing_row + 5), False),
            ('snapshot', '直播快照', (rows['screenshot_clipboard'], rows['screenshot_save_file']), False),
            ('entry_quality', '直播起播画质', quality_rows, False),
            ('playback', '默认声音', (rows['default_muted'], volume_row, rows['fullscreen_solo_audio']), False),
            ('codecs', '播放与解码', (volume_row + 1, rows['bili_live_catchup'], rows['bili_smooth_switch']), False),
            ('normalization', '音量均衡', (rows['volume_normalization'], row), True),
            ('display', '画面显示', (rows['wall_seamless'], rows['wall_outer_seamless'], rows['video_fit']), False),
            ('exchange', '格子交换', (rows['audio_follows_room'], rows['danmaku_follows_room'],
                                     rows['pane_danmaku_follows_room'], rows['in_tile_replacement'],
                                     rows['follow_dropped_room']), False),
            ('custom', '自定义布局', (rows['inherit_custom_grid_layout'], rows['show_custom_grid_drag_dashes'],
                                       rows['free_layout_zoom_keep_ratio']), False),
            ('fullscreen', '全屏行为', (), False),
            ('following', '关注列表', (0, rows['sidebar_auto_compact'], rows['sidebar_auto_compact'] + 1), False),
            ('preview', '关注卡片与预览', (rows['preview_on_hover'], rows['sidebar_compact_background']), False),
        ), anchor=self._checks['sidebar_platform_logos'],
            extra_rows={rows['keep_screen_awake']: (self.window_options.grid, 3)}, destinations={
            'entry_quality': self.playback.sections, 'playback': self.playback.sections, 'codecs': self.playback.sections,
            'normalization': self.playback.sections, 'display': self.wall.sections,
            'exchange': self.wall.sections, 'custom': self.wall.sections, 'fullscreen': self.wall.sections,
            'following': self.following, 'preview': self.following,
        })
        # The staging grid has no parent. Showing the options there creates a top-level window.
        self.viewing_options.setVisible(self.bili_viewing_scope.value() == 'all')
        self.viewing_options.layoutChanged.connect(self._refresh_viewing_section, Qt.QueuedConnection)
        self.normalization_editor.layoutChanged.connect(self._refresh_normalization_section, Qt.QueuedConnection)
        self.sections.entries[:0] = [('close', self.window_options, False), ('interface', self.interface, False)]
        self.playback.sections.entries.insert(3, ('wheel', self.wheel, False))
        codecs = self.playback.sections.section('codecs').grid
        row = codecs.rowCount()
        self.replay_speeds = QLineEdit()
        self.replay_speeds.setAccessibleName('回放倍速档位')
        self.replay_speeds.setMaxLength(120)
        self.replay_speeds.setPlaceholderText(DEFAULT_SPEEDS)
        self._saved_speeds = DEFAULT_SPEEDS
        initial = settings.get('replay_speeds')
        self.replay_speeds.setText(initial if replay_speeds(initial) else DEFAULT_SPEEDS)
        self.replay_speed_hint = QLabel(objectName='SettingsHint')
        self.replay_speed_hint.setWordWrap(True)
        label = QLabel('回放倍速档位')
        label.setBuddy(self.replay_speeds)
        codecs.addWidget(label, row, 0)
        codecs.addWidget(self.replay_speeds, row, 1)
        codecs.addWidget(self.replay_speed_hint, row + 1, 0, 1, 2)
        self.replay_speeds.textChanged.connect(self._speed_hint)
        self.replay_speeds.editingFinished.connect(self._finish_speeds)
        self._finish_speeds()
        playback = self.wall.sections.section('fullscreen').grid
        close_label = QLabel("点击全屏右上角 × 时")
        close_label.setWordWrap(True)
        self.fullscreen_close_action = SegmentedControl(
            [('close_room', '关闭直播格'), ('exit_fullscreen', '仅退出全屏')],
            'exit_fullscreen' if settings.get('fullscreen_close_action') == 'exit_fullscreen' else 'close_room')
        self.fullscreen_close_action.buttons['close_room'].setToolTip('关闭直播格并退出全屏')
        self.fullscreen_close_action.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
        self.fullscreen_close_action.setAccessibleName(close_label.text())
        close_label.setBuddy(self.fullscreen_close_action)
        close_row = playback.rowCount()
        playback.addWidget(close_label, close_row, 0)
        playback.addWidget(self.fullscreen_close_action, close_row, 1, Qt.AlignRight)

        following = self.following.section('following').grid
        collapse_label = QLabel('全部展开后的收起方式')
        collapse_label.setWordWrap(True)
        collapse_value = settings.get('folder_collapse_mode', 'all')
        self.folder_collapse_mode = SegmentedControl(
            [('all', '全部收起'), ('previous', '恢复原状')],
            collapse_value if collapse_value in ('all', 'previous') else 'all')
        self.folder_collapse_mode.setAccessibleName(collapse_label.text())
        self.folder_collapse_mode.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
        self.folder_collapse_mode.buttons['all'].setToolTip('收起全部文件夹')
        self.folder_collapse_mode.buttons['previous'].setToolTip(
            '仅恢复本次全部展开前已收起的文件夹；没有可恢复记录时收起全部，切换选项保留本次记录')
        collapse_label.setBuddy(self.folder_collapse_mode.buttons['all'])
        collapse_row = following.rowCount()
        following.addWidget(collapse_label, collapse_row, 0)
        following.addWidget(self.folder_collapse_mode, collapse_row, 1, Qt.AlignRight)
        self.folder_collapse_hint = QLabel('恢复原状：仅收起本次全部展开前已收起的文件夹；无记录时收起全部。')
        self.folder_collapse_hint.setObjectName('SettingsHint')
        self.folder_collapse_hint.setWordWrap(True)
        following.addWidget(self.folder_collapse_hint, collapse_row + 1, 0, 1, 2)
        self.folder_collapse_mode.valueChanged.connect(self._show_folder_collapse_hint)
        self._show_folder_collapse_hint(self.folder_collapse_mode.value())
        for columns in (self.sections, self.playback.sections, self.wall.sections, self.following):
            for _key, card, _wide in columns.entries:
                card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
            columns._arrange()
        self.bilibili_logo = QCheckBox("显示 B 站 Logo")
        self.bilibili_logo.setChecked(bool(settings.get("sidebar_bilibili_logo", True)))
        self.sections._arrange()
        layout.addLayout(grid)
        layout.addStretch(1)
        from .settings_contributions import GeneralContributions
        self.contributions = GeneralContributions(self, grid)
        self.following.section('preview').grid.addWidget(self.bilibili_logo, 2, 0, 1, 2)
        self.contributions.collect()

    def _sync_snapshot_file(self, copying):
        save = self._checks['screenshot_save_file']
        if not copying:
            save.setChecked(True)
        self._snapshot_file_label.setEnabled(copying)
        save.setEnabled(copying)

    def _add_bili_viewing_controls(self, grid, row, settings, streamer_rooms):
        from .settings_viewing import ViewingOptions
        viewing_label = QLabel('B站亲密度任务')
        self.bili_viewing_report = ToggleSwitch(viewing_label.text())
        self.bili_viewing_report.setChecked(settings.get('bili_viewing_report') is True)
        viewing_label.setBuddy(self.bili_viewing_report)
        grid.addWidget(viewing_label, row, 0)
        grid.addWidget(self.bili_viewing_report, row, 1, Qt.AlignRight)

        scope_label = QLabel('观看时长上报范围')
        scope_label.setWordWrap(True)
        scope = 'all' if settings.get('bili_viewing_scope') == 'all' else 'main'
        self.bili_viewing_scope = SegmentedControl([('main', '主画面'), ('all', '全部')], scope)
        self.bili_viewing_scope.setAccessibleName(scope_label.text())
        self.bili_viewing_scope.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
        scope_label.setBuddy(self.bili_viewing_scope.buttons['main'])
        grid.addWidget(scope_label, row + 1, 0)
        grid.addWidget(self.bili_viewing_scope, row + 1, 1, Qt.AlignRight)

        limit_label = QLabel('自动停止上报')
        limit_label.setWordWrap(True)
        self.bili_viewing_stop_at_limit = ToggleSwitch(limit_label.text())
        self.bili_viewing_stop_at_limit.setChecked(settings.get('bili_viewing_stop_at_limit', True) is True)
        limit_label.setBuddy(self.bili_viewing_stop_at_limit)
        tip = 'B 站确认该主播免费亲密度已达上限时，停止上报观看时长。「全部」模式会跳到下一位，播放不受影响。'
        limit_label.setToolTip(tip)
        self.bili_viewing_stop_at_limit.setToolTip(tip)
        grid.addWidget(limit_label, row + 2, 0)
        grid.addWidget(self.bili_viewing_stop_at_limit, row + 2, 1, Qt.AlignRight)

        self.viewing_options = ViewingOptions(settings, streamer_rooms if streamer_rooms is not None else {})
        grid.addWidget(self.viewing_options, row + 3, 0, 1, 2)
        self.bili_viewing_scope.valueChanged.connect(self.viewing_options.set_scope)

        hint = QLabel('登录后按实际播放时长上报。悬停画面查看进度和成功上报次数。'
                      '进度由 B 站结算，点赞需手动点击。')
        hint.setObjectName('SettingsHint')
        hint.setWordWrap(True)
        grid.addWidget(hint, row + 4, 0, 1, 2)

    def _refresh_viewing_section(self):
        # The wrapped hint and its enclosing card cache heights independently.
        refresh_grid_item(self.sections.section('viewing').grid, self.viewing_options)
        self.sections.refresh_section('viewing')

    def _refresh_normalization_section(self):
        sections = self.playback.sections
        refresh_grid_item(sections.section('normalization').grid, self.normalization_editor)
        sections.refresh_section('normalization')

    def _show_folder_collapse_hint(self, mode):
        self.folder_collapse_hint.setVisible(mode == 'previous')

    def plugin_controls(self):
        return self.contributions.checks()

    def _speed_hint(self):
        valid = replay_speeds(self.replay_speeds.text())
        self.replay_speed_hint.setText(
            '用逗号或空格分隔，支持 0.25–4 倍，最多 10 档，始终保留 1 倍。' if valid else
            '请输入 0.25–4 之间的数字，最多两位小数。含 1 倍共 2–10 档，输入无效时保留原设置。')

    def _speed_value(self):
        rates = replay_speeds(self.replay_speeds.text())
        return ', '.join(f'{rate:g}' for rate in rates) or self._saved_speeds

    def _finish_speeds(self):
        self._saved_speeds = self._speed_value()
        self.replay_speeds.setText(self._saved_speeds)
        self._speed_hint()

    def reset(self, category=None) -> None:
        defaults = DEFAULT_SETTINGS

        def reset_checks(*keys):
            for key in keys:
                self._checks[key].setChecked(bool(defaults[key]))

        if category in (None, 'general'):
            self.interface.reset()
            self.window_options.reset()
            reset_checks('keep_screen_awake', 'screenshot_clipboard', 'screenshot_save_file')
            self.bili_viewing_report.setChecked(defaults['bili_viewing_report'])
            self.bili_viewing_scope.setValue(defaults['bili_viewing_scope'])
            self.bili_viewing_stop_at_limit.setChecked(defaults['bili_viewing_stop_at_limit'])
            self.viewing_options.restore(defaults)
        if category in (None, 'playback'):
            from .audio_normalization import normalize_curve
            reset_checks('default_muted', 'fullscreen_solo_audio', 'volume_normalization', 'bili_live_catchup',
                         'bili_smooth_switch')
            self.replay_speeds.setText(DEFAULT_SPEEDS)
            self._finish_speeds()
            self.normalization_editor.set_curve(normalize_curve())
            self.wheel.reset()
            self.codec_editor.set_values(codec_settings(defaults))
            self.volume_slider.setValue(defaults["default_volume"])
            self.split_entry_quality.setChecked(defaults['auto_quality'])
            for key, combo in self.entry_quality_controls.items():
                combo.setCurrentIndex(combo.findData(defaults[key]))
        if category in (None, 'wall'):
            reset_checks('wall_seamless', 'wall_outer_seamless', 'video_fit', 'audio_follows_room', 'danmaku_follows_room',
                         'inherit_custom_grid_layout', 'show_custom_grid_drag_dashes', 'in_tile_replacement',
                         'pane_danmaku_follows_room', 'free_layout_zoom_keep_ratio', 'follow_dropped_room')
            self.fullscreen_close_action.setValue(defaults["fullscreen_close_action"])
        if category in (None, 'streamer_defaults'):
            reset_checks('sidebar_auto_compact', 'sidebar_compact_background', 'preview_on_hover',
                         'sidebar_platform_logos')
            self.poll_spin.setValue(defaults["poll_minutes"])
            self.compact_threshold_spin.setValue(defaults["sidebar_compact_threshold"])
            self.folder_collapse_mode.setValue(defaults['folder_collapse_mode'])
            self.bilibili_logo.setChecked(defaults["sidebar_bilibili_logo"])
        if category is None:
            for key in self._hidden_values:
                self._hidden_values[key] = defaults[key]

    def values(self) -> dict:
        result = {
            **self._hidden_values, **self.interface.values(), **self.window_options.values(), **self.wheel.values(),
            **{key: combo.currentData() for key, combo in self.entry_quality_controls.items()},
            'auto_quality': self.split_entry_quality.isChecked(),
            "poll_minutes": int(self.poll_spin.value()),
            "default_volume": int(self.volume_slider.value()),
            "replay_speeds": self._speed_value(),
            "fullscreen_close_action": self.fullscreen_close_action.value(),
            "bili_viewing_report": self.bili_viewing_report.isChecked(),
            "bili_viewing_scope": self.bili_viewing_scope.value(),
            "bili_viewing_stop_at_limit": self.bili_viewing_stop_at_limit.isChecked(),
            **self.viewing_options.values(),
            "volume_normalization_curve": self.normalization_editor.values(),
            "sidebar_compact_threshold": int(self.compact_threshold_spin.value()),
            "folder_collapse_mode": self.folder_collapse_mode.value(),
            "sidebar_bilibili_logo": self.bilibili_logo.isChecked(),
            **self.codec_editor.values(),
        }
        for key, _label in self.ITEMS:
            result[key] = bool(self._checks[key].isChecked())
        return result


class TraySettingsPage(QWidget):
    def __init__(self, settings, parent=None, *, menu_plugins=None):
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)
        outer.addLayout(_page_head(MENU_MANAGEMENT_PAGE_TITLE, ""))
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(14)
        self.sections = SettingsColumns(content)
        layout.addWidget(self.sections)
        menu = SettingsSection('画面右键菜单')
        menu.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.sections.add_section('menu', menu, wide=True)
        from .input_menu_editor import InputMenuEditor
        from .tile_menu import PlaybackMenuEditor, TileMenuEditor
        from .tray_menu import TRAY_MENU_ITEMS, TrayMenuPreview, tray_menu_choices
        self.tile_menu = PlaybackMenuEditor(settings.get('tile_context_menu'), menu_plugins or {},
                                            scroll=self.scroll)
        tray = SettingsSection('托盘菜单')
        tray.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.sections.add_section('tray_menu', tray, wide=True)
        menu.grid.addWidget(self.tile_menu, 0, 0, 1, 2)
        audio_row = QWidget()
        audio_layout = QHBoxLayout(audio_row)
        audio_layout.setContentsMargins(40, 0, 8, 0)
        preview_audio_label = QLabel('分路音量')
        self.preview_audio = ToggleSwitch('在布局示意中控制分路音量')
        self.preview_audio.setChecked(bool(settings.get('tray_preview_audio', False)))
        self.preview_audio.setToolTip('点击直播格调节音量或静音。')
        preview_audio_label.setBuddy(self.preview_audio)
        audio_layout.addWidget(preview_audio_label, 1)
        audio_layout.addWidget(self.preview_audio)
        self.tray_menu = TileMenuEditor(settings.get('tray_context_menu'), items=TRAY_MENU_ITEMS,
                                       normalize=tray_menu_choices, preview_factory=TrayMenuPreview,
                                       row_detail=('layout_preview', audio_row))
        self.tray_menu.checks['toggle'].setToolTip('在托盘菜单中提供显示和隐藏窗口的入口。')
        QWidget.setTabOrder(self.tray_menu.checks['layout_preview'], self.preview_audio)
        tray.grid.addWidget(self.tray_menu, 0, 0, 1, 2)
        inputs = SettingsSection('输入框右键菜单')
        inputs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.sections.add_section('input_menu', inputs, wide=True)
        self.input_menu = InputMenuEditor(settings.get('input_context_menu'))
        inputs.grid.addWidget(self.input_menu, 0, 0, 1, 2)
        self.tile_menu.categories.resized.connect(self._settle_menu_groups)
        self.tile_menu.layoutChanged.connect(lambda: self._refresh_menu('menu'))
        for key, editor in (('tray_menu', self.tray_menu), ('input_menu', self.input_menu)):
            editor.layoutChanged.connect(lambda name=key: self._refresh_menu(name))
            editor.changed.connect(lambda name=key: self._refresh_menu(name))
        layout.addStretch(1)

    def _settle_menu_groups(self):
        # Release repaints the header immediately. Propagate the new row heights
        # before that paint can center it in the old, expanded card.
        self.tile_menu.categories.layout().activate()
        self.tile_menu.layout().activate()
        self.sections.refresh_section('menu')
        settle_page_columns(self)

    def _refresh_menu(self, key):
        # Wait for the editor's new size hints before rebuilding the card's layout item.
        QTimer.singleShot(0, self, lambda: self.sections.refresh_section(key))

    def values(self):
        return {"tray_preview_audio": self.preview_audio.isChecked(),
                "tile_context_menu": self.tile_menu.values(),
                "tray_context_menu": self.tray_menu.values(),
                "input_context_menu": self.input_menu.values()}

    def reset(self):
        from .config import DEFAULT_SETTINGS
        self.preview_audio.setChecked(DEFAULT_SETTINGS["tray_preview_audio"])
        self.tile_menu.set_choices(DEFAULT_SETTINGS['tile_context_menu'])
        self.tray_menu.set_choices(DEFAULT_SETTINGS['tray_context_menu'])
        self.input_menu.set_choices(DEFAULT_SETTINGS['input_context_menu'])
