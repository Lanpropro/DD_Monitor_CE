"""Danmaku settings presentation; the page owns controls, previews and saved values."""
from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QSizePolicy, QSpinBox, QVBoxLayout, QWidget
from . import config, theme
from .danmaku_emoticon_preview import DanmakuEmoticonPreview
from .danmaku_focus import SETTING as FOCUS_SETTING
from .settings_danmaku_focus import FocusSettings
from .danmaku_level_filter import SETTING as BILI_LEVEL_SETTING
from .settings_danmaku_levels import DanmakuLevelsEditor
from .super_chat_model import (
    DEFAULT_COLLAPSE_DELAY, MAX_DRAWER_COLUMNS, MAX_DRAWER_COLUMN_WIDTH, MAX_SC_DISPLAY_DURATION,
    MIN_DRAWER_COLUMN_WIDTH, SC_DURATION_DEFAULTS, SC_HISTORY_LIMIT, drawer_column_width,
    drawer_columns, drawer_entry_limit, format_price, sc_duration_overrides, super_chat_palette,
)
from .super_chat_preview import SuperChatPlacementPreview
from .ui import (ActionButton, FontSelectControl, ScaleCurveControl, SegmentedControl, SettingsSlider,
                 SelectControl, SettingsValueLabel, StepperControl, ToggleSwitch, page_header)
from .settings_layout import SettingsColumns, SettingsSection


def _hint(text):
    label = QLabel(text)
    label.setObjectName('SettingsHint')
    label.setWordWrap(True)
    return label


class _DanmakuColumns(SettingsColumns):
    def _arrange(self):
        super()._arrange()
        if self.columns != 2 or not any(key == 'danmaku_drag' for key, _, _ in self.entries):
            return
        # Stack short cards beside the font preview. Single column keeps reading order.
        side = QVBoxLayout()
        side.setSpacing(self.grid.verticalSpacing())
        for key in ('bili_send', 'danmaku_mix', 'danmaku_float', 'danmaku_drag'):
            card = self.section(key)
            self.grid.removeWidget(card)
            side.addWidget(card)
        side.addStretch(1)
        self.grid.addLayout(side, 0, 1)
        curve = self.section('danmaku_curve')
        self.grid.removeWidget(curve)
        self.grid.addWidget(curve, 1, 0, 1, 2, Qt.AlignTop)


class DanmakuSettingsPage(QWidget):
    """Shared fonts/filtering plus independent video/panel SC placement."""
    def __init__(self, settings: dict, parent=None, *, streamer_rooms=None):
        super().__init__(parent)
        self.setObjectName('SettingsPage')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QScrollArea
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        layout.addLayout(page_header('弹幕', ''))
        self.sections = _DanmakuColumns(content)
        layout.addWidget(self.sections)

        font = SettingsSection('弹幕字体与记录', self.sections)
        font.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        grid = font.grid
        grid.setColumnStretch(0, 1)
        theme.danmaku_font_family()  # Register the bundled font before enumerating the choices.
        self.font_box = FontSelectControl()
        self.font_box.insertItem(0, '默认')
        self.font_box.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH)
        self.font_box.setAccessibleName('弹幕字体')
        font_label = QLabel('弹幕字体')
        font_hint = '字体共用于弹幕格和画面弹幕。'
        font_label.setToolTip(font_hint)

        def update_font_tooltip(family):
            description = ('默认弹幕栏使用微软雅黑 UI，画面弹幕使用思源黑体。'
                           if self.font_box.currentIndex() == 0 else family)
            self.font_box.setToolTip(f'{description}\n{font_hint}')

        family = str(settings.get('danmaku_font') or '')
        if family:
            self.font_box.setCurrentFont(QFont(family))
        else:
            self.font_box.setCurrentIndex(0)
        update_font_tooltip(self.font_box.currentText())
        self.font_box.currentTextChanged.connect(update_font_tooltip)
        grid.addWidget(font_label, 0, 0)
        grid.addWidget(self.font_box, 0, 1, Qt.AlignRight)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 32)
        self.size_spin.setSuffix(' px')
        self.size_spin.setValue(int(settings.get('danmaku_font_size', 13)))
        self.size_spin.setAccessibleName('弹幕格字号')
        self.size_spin.setToolTip('仅控制弹幕栏字号。')
        self.size_stepper = StepperControl(self.size_spin)
        size_label = QLabel('弹幕格字号')
        size_label.setToolTip(self.size_spin.toolTip())
        grid.addWidget(size_label, 1, 0)
        grid.addWidget(self.size_stepper, 1, 1, Qt.AlignRight)
        slider_label = QLabel('显示弹幕栏字号滑块')
        self.font_slider_visible = ToggleSwitch(slider_label.text())
        self.font_slider_visible.setChecked(settings.get('danmaku_font_slider_visible') is True)
        slider_label.setBuddy(self.font_slider_visible)
        grid.addWidget(slider_label, 2, 0)
        grid.addWidget(self.font_slider_visible, 2, 1, Qt.AlignRight)
        guard_label = QLabel('显示 B 站舰队标识')
        self.show_guard_badges = ToggleSwitch(guard_label.text())
        self.show_guard_badges.setChecked(settings.get('danmaku_show_guard_badges', True) is True)
        guard_label.setBuddy(self.show_guard_badges)
        hint = '在粉丝牌左侧显示本直播间的舰长、提督或总督标识。关闭后仍显示粉丝牌和等级。'
        guard_label.setToolTip(hint)
        self.show_guard_badges.setToolTip(hint)
        grid.addWidget(guard_label, 3, 0)
        grid.addWidget(self.show_guard_badges, 3, 1, Qt.AlignRight)
        self.keep_spin = QSpinBox()
        self.keep_spin.setRange(50, 10000)
        self.keep_spin.setSingleStep(50)
        self.keep_spin.setSuffix(' 条')
        self.keep_spin.setValue(int(settings.get('danmaku_max_blocks', 3000)))
        self.keep_spin.setAccessibleName('最多保留弹幕')
        self.keep_spin.setToolTip('超过保留上限后移除最早的内容。')
        self.keep_stepper = StepperControl(self.keep_spin)
        keep_label = QLabel('最多保留')
        keep_label.setToolTip(self.keep_spin.toolTip())
        grid.addWidget(keep_label, 4, 0)
        grid.addWidget(self.keep_stepper, 4, 1, Qt.AlignRight)
        self.history_enabled = ToggleSwitch('进入直播间时加载历史弹幕')
        self.history_enabled.setChecked(settings.get('bili_danmaku_history_enabled', True) is True)
        self.history_count = SelectControl()
        self.history_count.setAccessibleName('历史弹幕数量')
        self.history_count.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH)
        for count in config.BILI_DANMAKU_HISTORY_COUNTS:
            self.history_count.addItem(f'{count} 条' if count else '全部', count)
        self.history_count.setCurrentIndex(self.history_count.findData(config.bili_danmaku_history_count(settings)))
        self.history_divider = ToggleSwitch('显示历史弹幕分隔线')
        self.history_divider.setChecked(settings.get('bili_danmaku_history_divider', True) is True)
        history_hint = '仅在弹幕栏显示。未登录 B 站时可能没有历史弹幕，实际条数以平台返回为准。'
        for row, control in enumerate((self.history_enabled, self.history_count, self.history_divider), 5):
            label = QLabel(control.accessibleName())
            label.setWordWrap(True)
            label.setBuddy(control)
            label.setToolTip(history_hint)
            control.setToolTip(history_hint)
            grid.addWidget(label, row, 0)
            grid.addWidget(control, row, 1, Qt.AlignRight)
            if control is not self.history_enabled:
                control.setEnabled(self.history_enabled.isChecked())
                self.history_enabled.toggled.connect(control.setEnabled)

        self.emoticon_scale_spins = {}
        scales = config.danmaku_emoticon_scale_values(settings)
        for row, key, scale, name, hint in zip(
                (8, 10), config.DANMAKU_EMOTICON_SCALE_KEYS, scales,
                ('表情大小', 'Emoji 和类 Emoji 表情大小'),
                ('调整普通图片表情，应用于弹幕栏和画面弹幕。',
                 '调整 Unicode emoji 和 B 站默认表情，应用于弹幕栏和画面弹幕。')):
            label = QLabel(name)
            label.setWordWrap(True)
            label.setToolTip(hint)
            spin = QSpinBox()
            spin.setAccessibleName(name)
            spin.setToolTip(hint)
            spin.setRange(*config.DANMAKU_EMOTICON_SCALE_RANGE)
            spin.setSingleStep(5)
            spin.setSuffix('%')
            spin.setValue(scale)
            self.emoticon_scale_spins[key] = spin
            grid.addWidget(label, row, 0)
            grid.addWidget(StepperControl(spin), row, 1, Qt.AlignRight)
        general, emoji = self.emoticon_scale_spins.values()
        emoji_label = grid.itemAtPosition(10, 0).widget()
        emoji_stepper = emoji.parentWidget()
        link_label = QLabel('联动调整')
        link_hint = '开启时跟随「表情大小」，关闭后恢复 Emoji 的独立设置。'
        self.emoticon_scales_linked = ToggleSwitch(link_label.text())
        self.emoticon_scales_linked.setChecked(settings.get('danmaku_emoticon_scales_linked', True) is True)
        self.emoticon_scales_linked.setToolTip(link_hint)
        link_label.setToolTip(link_hint)
        link_label.setBuddy(self.emoticon_scales_linked)

        self.emoticon_preview = DanmakuEmoticonPreview()
        self.emoticon_preview.set_font_slider_visible(self.font_slider_visible.isChecked())
        self.font_slider_visible.toggled.connect(self.emoticon_preview.set_font_slider_visible)
        self.emoticon_preview.fontSizeChanged.connect(self.size_spin.setValue)

        def refresh_emoticon_preview():
            general_scale = general.value()
            emoji_scale = general_scale if self.emoticon_scales_linked.isChecked() else emoji.value()
            self.emoticon_preview.apply_style(self._selected_font_family(), self.size_spin.value(),
                                              emoticon_scales=(general_scale, emoji_scale),
                                              show_guard_badges=self.show_guard_badges.isChecked())

        def refresh_preview_layout():
            self.sections.refresh_section('font_filter')

        def update_link(checked):
            emoji_label.setVisible(not checked)
            emoji_stepper.setVisible(not checked)
            refresh_emoticon_preview()
            refresh_preview_layout()

        self.font_box.currentFontChanged.connect(refresh_emoticon_preview)
        self.show_guard_badges.toggled.connect(refresh_emoticon_preview)
        for spin in (self.size_spin, general, emoji):
            spin.valueChanged.connect(refresh_emoticon_preview)
        grid.addWidget(link_label, 9, 0)
        grid.addWidget(self.emoticon_scales_linked, 9, 1, Qt.AlignRight)
        grid.addWidget(self.emoticon_preview, 11, 0, 1, 2)
        self.sections.add_section('font_filter', font)
        self.emoticon_preview.heightChanged.connect(refresh_preview_layout, Qt.QueuedConnection)
        self.emoticon_scales_linked.toggled.connect(update_link)
        update_link(self.emoticon_scales_linked.isChecked())
        send = SettingsSection('B 站弹幕发送', self.sections)
        send.grid.setColumnStretch(0, 1)
        send.grid.setColumnStretch(1, 0)
        medal_label = QLabel('发送前自动佩戴本房粉丝牌')
        medal_label.setWordWrap(True)
        self.bili_auto_wear_medal = ToggleSwitch(medal_label.text())
        self.bili_auto_wear_medal.setChecked(settings.get('bili_auto_wear_medal') is True)
        medal_label.setBuddy(self.bili_auto_wear_medal)
        send.grid.addWidget(medal_label, 0, 0)
        send.grid.addWidget(self.bili_auto_wear_medal, 0, 1, Qt.AlignRight)
        send.grid.addWidget(_hint('换牌对整个 B 站账号生效，发送后保留新牌。\n'
                                  '本房无牌时照常发送。换牌失败时保留输入并提示。'), 1, 0, 1, 2)
        self.sections.add_section('bili_send', send)
        mixed = SettingsSection('混合弹幕', self.sections)
        mixed.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        mixed.grid.setColumnStretch(0, 1)
        mixed.grid.setColumnStretch(1, 0)
        self.mix_switches = {}
        for row, (key, text) in enumerate((
                ('danmaku_mix_show_avatar', '显示消息来源的主播头像'),
                ('danmaku_mix_color_names', '按来源为发言者昵称着色'))):
            label = QLabel(text)
            label.setWordWrap(True)
            switch = ToggleSwitch(text)
            switch.setChecked(settings.get(key, config.DEFAULT_SETTINGS[key]) is True)
            label.setBuddy(switch)
            mixed.grid.addWidget(label, row, 0)
            mixed.grid.addWidget(switch, row, 1, Qt.AlignRight)
            self.mix_switches[key] = switch
        self.sections.add_section('danmaku_mix', mixed)
        floating = SettingsSection('弹幕浮窗', self.sections)
        floating.grid.setColumnStretch(0, 1)
        floating.grid.setColumnStretch(1, 0)
        self.float_cell_mode = SegmentedControl((('reserve', '保留收回按钮'), ('reuse', '用于直播画面')),
            'reuse' if settings.get('danmaku_float_reuse_cell', False) else 'reserve')
        label = QLabel('浮出后原格子')
        self.float_cell_mode.setAccessibleName(label.text())
        floating.grid.addWidget(label, 0, 0)
        floating.grid.addWidget(self.float_cell_mode, 0, 1, Qt.AlignRight)
        keep_label = QLabel('关闭后保留直播格')
        self.float_keep_video_slots = ToggleSwitch()
        self.float_keep_video_slots.setAccessibleName(keep_label.text())
        self.float_keep_video_slots.setChecked(bool(settings.get('danmaku_float_keep_video_slots', False)))
        keep_hint = _hint('开启后，关闭浮窗时空格也会保留为直播格。已有直播的格子始终保留。')
        floating.grid.addWidget(keep_label, 1, 0)
        floating.grid.addWidget(self.float_keep_video_slots, 1, 1, Qt.AlignRight)
        floating.grid.addWidget(keep_hint, 2, 0, 1, 2)

        def sync_float_close_option(mode):
            reuses_cell = mode == 'reuse'
            keep_label.setEnabled(reuses_cell)
            self.float_keep_video_slots.setEnabled(reuses_cell)
            keep_hint.setVisible(reuses_cell)

        self.float_cell_mode.valueChanged.connect(sync_float_close_option)
        sync_float_close_option(self.float_cell_mode.value())
        glass_enabled, opacity = config.danmaku_float_material(settings)
        glass_label = QLabel('浮窗毛玻璃')
        self.float_glass = ToggleSwitch(glass_label.text())
        self.float_glass.setChecked(glass_enabled)
        floating.grid.addWidget(glass_label, 3, 0)
        floating.grid.addWidget(self.float_glass, 3, 1, Qt.AlignRight)
        opacity_label = QLabel('浮窗底色不透明度')
        self.float_glass_opacity = SettingsSlider()
        self.float_glass_opacity.setRange(0, 100)
        self.float_glass_opacity.setValue(opacity)
        self.float_glass_opacity.setAccessibleName(opacity_label.text())
        opacity_value = SettingsValueLabel(f'{opacity}%')
        self.float_glass_opacity.valueChanged.connect(lambda value: opacity_value.setText(f'{value}%'))
        opacity_controls = QHBoxLayout()
        opacity_controls.addWidget(self.float_glass_opacity, 1)
        opacity_controls.addWidget(opacity_value)
        floating.grid.addWidget(opacity_label, 4, 0)
        floating.grid.addLayout(opacity_controls, 4, 1, Qt.AlignRight)
        for widget in (opacity_label, self.float_glass_opacity, opacity_value):
            widget.setEnabled(glass_enabled)
            self.float_glass.toggled.connect(widget.setEnabled)
        send_label = QLabel('浮窗弹幕发送栏')
        send_label.setWordWrap(True)
        self.float_send_bar = ToggleSwitch(send_label.text())
        self.float_send_bar.setChecked(settings.get('danmaku_float_send_bar') is True)
        self.float_send_bar.setToolTip('在浮窗中单独输入和发送弹幕，画面底栏的输入框仍可使用。')
        send_label.setBuddy(self.float_send_bar)
        floating.grid.addWidget(send_label, 5, 0)
        floating.grid.addWidget(self.float_send_bar, 5, 1, Qt.AlignRight)
        drag = SettingsSection('画面拖入弹幕栏', self.sections)
        self.drag_unlinked = SegmentedControl((('source', '关联主播'), ('swap', '交换位置')),
            'swap' if settings.get('danmaku_drag_unlinked_swap', False) else 'source')
        self.drag_linked = SegmentedControl((('source', '更换主播'), ('swap', '交换位置')),
            'swap' if settings.get('danmaku_drag_linked_swap', False) else 'source')
        for row, (text, control) in enumerate((('未关联主播时', self.drag_unlinked),
                                               ('已关联主播时', self.drag_linked))):
            control.setAccessibleName(text)
            control.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
            drag.grid.addWidget(QLabel(text), row, 0)
            drag.grid.addWidget(control, row, 1, Qt.AlignRight)
        blocking = SettingsSection('屏蔽管理', self.sections)
        self.blocking_columns = SettingsColumns(blocking, respect_preference=False)
        word_panel, user_panel = QWidget(self.blocking_columns), QWidget(self.blocking_columns)
        word_layout, user_layout = QVBoxLayout(word_panel), QVBoxLayout(user_panel)
        for box in (word_layout, user_layout):
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(12)
        word_layout.addWidget(QLabel('屏蔽词'))
        self.block_edit = QPlainTextEdit()
        self.block_edit.setObjectName('BlockWords')
        self.block_edit.setAccessibleName('弹幕屏蔽词，每行一个')
        self.block_edit.setPlaceholderText('每行输入一个屏蔽词')
        self.block_edit.setPlainText('\n'.join(settings.get('danmaku_block_words') or []))
        self.block_edit.setFixedHeight(150)
        word_layout.addWidget(self.block_edit)
        word_layout.addWidget(_hint('各平台共用，包含屏蔽词的普通弹幕不显示，匹配时忽略大小写；可在弹幕左键菜单中快速添加。'))
        word_layout.addStretch(1)
        user_layout.addWidget(QLabel('屏蔽用户'))
        from .settings_danmaku_blocking import BlockedUsersEditor
        self.blocked_users = BlockedUsersEditor(settings.get('danmaku_blocked_users'), user_panel)
        self.blocked_users.layout().removeWidget(self.blocked_users.details)
        self.blocking_details_title = QLabel('屏蔽用户详情')
        self.blocking_details_title.hide()
        word_layout.insertWidget(word_layout.count() - 1, self.blocking_details_title)
        word_layout.insertWidget(word_layout.count() - 1, self.blocked_users.details)
        self.blocked_users.list.itemSelectionChanged.connect(self._refresh_blocking_layout)
        user_layout.addWidget(self.blocked_users)
        user_layout.addWidget(_hint('屏蔽在该平台所有房间生效；弹幕未提供 ID 时按昵称匹配，同名用户也会被屏蔽。'))
        user_layout.addStretch(1)
        self.blocking_columns.add_section('words', word_panel)
        self.blocking_columns.add_section('users', user_panel)
        blocking.grid.addWidget(self.blocking_columns, 0, 0, 1, 2)
        self.bili_levels = DanmakuLevelsEditor(settings.get(BILI_LEVEL_SETTING), streamer_rooms, scroll=self.scroll)
        blocking.grid.addWidget(self.bili_levels, 1, 0, 1, 2)

        placement = SettingsSection('醒目留言（SC）', self.sections)
        self.sc_columns = SettingsColumns(placement, respect_preference=False)
        self.sc_parameters, self.sc_preview = QWidget(self.sc_columns), QWidget(self.sc_columns)
        display = QWidget(self.sc_parameters)
        display.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        grid = QGridLayout(display)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)
        self.super_chat_enabled = ToggleSwitch('显示醒目留言')
        self.super_chat_enabled.setChecked(bool(settings.get('super_chat_enabled', True)))
        label = QLabel('显示醒目留言')
        label.setBuddy(self.super_chat_enabled)
        grid.addWidget(label, 0, 0)
        grid.addWidget(self.super_chat_enabled, 0, 1, Qt.AlignRight)
        self.super_chat_collapse_delay = QSpinBox()
        self.super_chat_collapse_delay.setRange(1, 60)
        self.super_chat_collapse_delay.setSuffix(' 秒')
        self.super_chat_collapse_delay.setAccessibleName('SC 自动折叠时间')
        self.super_chat_collapse_delay.setValue(int(settings.get('super_chat_collapse_delay', DEFAULT_COLLAPSE_DELAY)))
        self.super_chat_collapse_stepper = StepperControl(self.super_chat_collapse_delay)
        grid.addWidget(QLabel('自动折叠'), 1, 0)
        grid.addWidget(self.super_chat_collapse_stepper, 1, 1, Qt.AlignRight)
        grid.addWidget(_hint('显示开关和自动折叠共用于画面与弹幕栏。位置、大小和不透明度可按布局分别调整。'), 2, 0, 1, 2)

        self.super_chat_opacity = SettingsSlider()
        self.super_chat_opacity.setRange(10, 100)
        self.super_chat_opacity.setValue(int(settings.get('super_chat_opacity', 80)))
        self.super_chat_opacity.setAccessibleName('SC 当前布局不透明度')
        value = self._sc_opacity_value = SettingsValueLabel(f'{self.super_chat_opacity.value()}%')
        self.super_chat_opacity.valueChanged.connect(lambda amount: value.setText(f'{amount}%'))
        opacity = QHBoxLayout()
        opacity.addStretch(1)
        opacity.addWidget(self.super_chat_opacity)
        opacity.addWidget(value)
        opacity_label = QLabel('不透明度（当前布局）')
        opacity_label.setWordWrap(True)
        grid.addWidget(opacity_label, 3, 0)
        grid.addLayout(opacity, 3, 1, Qt.AlignRight)

        parameters, preview = QVBoxLayout(self.sc_parameters), QVBoxLayout(self.sc_preview)
        for box in (parameters, preview):
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(12)
        parameters.addWidget(display)
        row = QHBoxLayout()
        scale_label = QLabel('大小（当前布局）')
        scale_label.setWordWrap(True)
        row.addWidget(scale_label, 1)
        self.super_chat_scale = SettingsSlider()
        self.super_chat_scale.setRange(75, 200)
        self.super_chat_scale.setValue(int(settings.get('super_chat_scale', 100)))
        self.super_chat_scale.setAccessibleName('SC 当前布局大小')
        scale_value = self._sc_scale_value = SettingsValueLabel(f'{self.super_chat_scale.value()}%')
        self.super_chat_scale.valueChanged.connect(lambda amount: scale_value.setText(f'{amount}%'))
        row.addWidget(self.super_chat_scale)
        row.addWidget(scale_value)
        parameters.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel('SC 随画面缩放'), 1)
        self.super_chat_scale_with_video = ToggleSwitch('SC 随画面缩放')
        self.super_chat_scale_with_video.setChecked(bool(settings.get('super_chat_scale_with_video', False)))
        row.addWidget(self.super_chat_scale_with_video)
        parameters.addLayout(row)
        parameters.addWidget(_hint('以 720 px 高的画面为基准缩放，正文保留可读字号。小格子先显示紧凑标题，点击后向下展开；内容超出格子时在卡片内滚动。'))
        self.super_chat_scale_curve = ScaleCurveControl(settings.get('super_chat_scale_curve'),
                                                       strength=int(settings.get('super_chat_scale_strength', 35)))
        self.super_chat_scale_curve.setEnabled(self.super_chat_scale_with_video.isChecked())
        self.super_chat_scale_with_video.toggled.connect(self.super_chat_scale_curve.setEnabled)
        parameters.addWidget(self.super_chat_scale_curve)
        parameters.addStretch(1)
        self.super_chat_layout_control = SegmentedControl((('video', '画面布局'), ('panel', '弹幕栏布局')))
        self.super_chat_layout_control.setFixedWidth(260)
        self.super_chat_preview_layout = self.super_chat_layout_control.group
        for index, button in enumerate(self.super_chat_layout_control.buttons.values()):
            self.super_chat_preview_layout.setId(button, index)
        preview.addWidget(self.super_chat_layout_control, 0, Qt.AlignRight)
        self.super_chat_placement = SuperChatPlacementPreview()
        self.super_chat_placement.apply_settings(settings)
        self.super_chat_placement.scale_curve = self.super_chat_scale_curve.curve()
        self.super_chat_layout_control.valueChanged.connect(self._sc_layout_changed)
        self.super_chat_opacity.valueChanged.connect(self.super_chat_placement.set_opacity)
        self.super_chat_placement.changed.connect(self._sc_placement_changed)
        self.super_chat_scale.valueChanged.connect(self._sc_scale_changed)
        self.super_chat_scale_with_video.toggled.connect(self._sc_video_scale_changed)
        self.super_chat_scale_curve.curveChanged.connect(self._sc_curve_changed)
        preview.addWidget(self.super_chat_placement)
        row = QHBoxLayout()
        label = QLabel('同步画面与弹幕栏的 SC 位置')
        label.setWordWrap(True)
        row.addWidget(label, 1)
        self.super_chat_position_sync = ToggleSwitch('同步画面与弹幕栏的 SC 位置')
        self.super_chat_position_sync.setChecked(self.super_chat_placement.position_sync)
        self.super_chat_position_sync.setToolTip('开启时以当前选中的布局位置为准；关闭后可分别调整')
        self.super_chat_position_sync.toggled.connect(self.super_chat_placement.set_position_sync)
        row.addWidget(self.super_chat_position_sync)
        preview.addLayout(row)
        preview.addStretch(1)
        self.sc_columns.add_section('parameters', self.sc_parameters)
        self.sc_columns.add_section('preview', self.sc_preview)
        placement.grid.addWidget(self.sc_columns, 0, 0, 1, 2)

        self.video_danmaku_scale_curve = ScaleCurveControl(settings.get('video_danmaku_scale_curve'),
                                                          strength=int(settings.get('video_danmaku_scale_strength', 35)))
        reset_curve = self.video_danmaku_scale_curve.reset_button
        self.video_danmaku_scale_curve.layout().removeWidget(reset_curve)
        self.video_danmaku_scale_curve.setMinimumHeight(0)
        reset_curve.setText('返回默认')
        reset_curve.setToolTip('恢复默认曲线')
        video = SettingsSection('画面弹幕', self.sections, heading_action=reset_curve)
        self.video_columns = SettingsColumns(video, respect_preference=False)
        self.video_parameters, self.video_preview = QWidget(self.video_columns), QWidget(self.video_columns)
        parameters, preview = QVBoxLayout(self.video_parameters), QVBoxLayout(self.video_preview)
        for box in (parameters, preview):
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(12)
        row = QHBoxLayout()
        row.addWidget(QLabel('弹幕随画面缩放'), 1)
        self.video_danmaku_scale = ToggleSwitch('弹幕随画面缩放')
        self.video_danmaku_scale.setChecked(bool(settings.get('video_danmaku_scale', True)))
        row.addWidget(self.video_danmaku_scale)
        parameters.addLayout(row)
        parameters.addWidget(_hint('随画面高度调整弹幕大小。关闭后保留曲线。'))
        capture_row = QHBoxLayout()
        capture_label = QLabel('OBS 窗口采集兼容')
        self.obs_capture = ToggleSwitch(capture_label.text())
        self.obs_capture.setChecked(settings.get('danmaku_obs_capture') is True)
        capture_label.setBuddy(self.obs_capture)
        capture_row.addWidget(capture_label, 1)
        capture_row.addWidget(self.obs_capture)
        parameters.addLayout(capture_row)
        parameters.addWidget(_hint('让 OBS 采到滚动弹幕。优先用 GPU 合成，失败时自动改用 CPU 绘制。'))
        parameters.addStretch(1)
        self.video_danmaku_scale_curve.setEnabled(self.video_danmaku_scale.isChecked())
        self.video_danmaku_scale.toggled.connect(self.video_danmaku_scale_curve.setEnabled)
        preview.addWidget(self.video_danmaku_scale_curve)
        self.video_columns.add_section('parameters', self.video_parameters)
        self.video_columns.add_section('curve', self.video_preview)
        video.grid.addWidget(self.video_columns, 0, 0, 1, 2)
        self.sections.add_section('danmaku_curve', video)
        self.sections.add_section('danmaku_float', floating)
        # Recalculate the stacked card's height when the extra explanation appears.
        self.float_cell_mode.valueChanged.connect(self.sections._arrange)
        self.video_columns.columnCountChanged.connect(self._refresh_video_curve_layout, Qt.QueuedConnection)
        self.sections.add_section('danmaku_drag', drag)
        self.sections.add_section('blocking', blocking, wide=True)
        self._level_layout_timer = QTimer(self, singleShot=True)
        self._level_layout_timer.timeout.connect(self._refresh_level_layout)
        self.bili_levels.layoutChanged.connect(self._schedule_level_layout)
        self.bili_levels.profileAdded.connect(
            lambda card: QTimer.singleShot(0, card, lambda: self.scroll.ensureWidgetVisible(card, 0, 12)))
        self.focus_rules = FocusSettings(settings.get(FOCUS_SETTING), streamer_rooms)
        self.sections.add_section('focus', self.focus_rules, wide=True)
        self.focus_rules.layoutChanged.connect(self._refresh_focus_layout, Qt.QueuedConnection)
        self.sections.add_section('sc_placement', placement, wide=True)
        self.sections.add_section('sc_drawer', self._create_sc_drawer_section(settings))
        self.sections.add_section('sc_duration', self._create_sc_duration_section(settings))
        self.sections._arrange()
        layout.addStretch(1)

    def _refresh_focus_layout(self):
        self.sections.refresh_section('focus')

    def _refresh_video_curve_layout(self):
        # The outer grid can retain the card height from before its contents reflowed.
        self.sections.refresh_section('danmaku_curve')

    def _create_sc_drawer_section(self, settings):
        section = SettingsSection('SC 抽屉', self.sections)
        section.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        grid = section.grid
        self.sc_drawer_enabled = ToggleSwitch('启用 SC 抽屉')
        self.sc_drawer_enabled.setChecked(settings.get('super_chat_drawer_enabled', True) is True)
        drawer_label = QLabel('启用 SC 抽屉')
        drawer_label.setBuddy(self.sc_drawer_enabled)
        grid.addWidget(drawer_label, 0, 0)
        grid.addWidget(self.sc_drawer_enabled, 0, 1, Qt.AlignRight)

        self.sc_drawer_columns = SelectControl()
        self.sc_drawer_columns.setAccessibleName('SC 抽屉最大列数')
        self.sc_drawer_columns.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
        for columns in range(1, MAX_DRAWER_COLUMNS + 1):
            self.sc_drawer_columns.addItem(f'{columns} 列', columns)
        self.sc_drawer_columns.setCurrentIndex(drawer_columns(settings.get('super_chat_drawer_columns')) - 1)
        self.sc_drawer_columns.setEnabled(self.sc_drawer_enabled.isChecked())
        self.sc_drawer_enabled.toggled.connect(self.sc_drawer_columns.setEnabled)
        columns_label = QLabel('最大列数')
        columns_label.setBuddy(self.sc_drawer_columns)
        grid.addWidget(columns_label, 1, 0)
        grid.addWidget(self.sc_drawer_columns, 1, 1, Qt.AlignRight)

        self.sc_drawer_column_width = QSpinBox()
        self.sc_drawer_column_width.setAccessibleName('SC 抽屉每列最小宽度')
        self.sc_drawer_column_width.setRange(MIN_DRAWER_COLUMN_WIDTH, MAX_DRAWER_COLUMN_WIDTH)
        self.sc_drawer_column_width.setSuffix(' px')
        self.sc_drawer_column_width.setValue(drawer_column_width(settings.get('super_chat_drawer_column_width')))
        width_label = QLabel('每列最小宽度')
        width_label.setBuddy(self.sc_drawer_column_width)
        width_stepper = StepperControl(self.sc_drawer_column_width)
        width_stepper.setEnabled(self.sc_drawer_enabled.isChecked())
        self.sc_drawer_enabled.toggled.connect(width_stepper.setEnabled)
        grid.addWidget(width_label, 2, 0)
        grid.addWidget(width_stepper, 2, 1, Qt.AlignRight)

        self.sc_drawer_entry_limit = QSpinBox()
        self.sc_drawer_entry_limit.setAccessibleName('SC 抽屉最多显示条数')
        self.sc_drawer_entry_limit.setRange(1, SC_HISTORY_LIMIT)
        self.sc_drawer_entry_limit.setSuffix(' 条')
        self.sc_drawer_entry_limit.setValue(drawer_entry_limit(settings.get('super_chat_drawer_entry_limit')))
        limit_label = QLabel('最多显示')
        limit_label.setBuddy(self.sc_drawer_entry_limit)
        limit_stepper = StepperControl(self.sc_drawer_entry_limit)
        limit_stepper.setEnabled(self.sc_drawer_enabled.isChecked())
        self.sc_drawer_enabled.toggled.connect(limit_stepper.setEnabled)
        grid.addWidget(limit_label, 3, 0)
        grid.addWidget(limit_stepper, 3, 1, Qt.AlignRight)
        history_label = QLabel('仅展开时保留过期 SC')
        self.sc_drawer_keep_expired_only_open = ToggleSwitch(history_label.text())
        self.sc_drawer_keep_expired_only_open.setChecked(
            settings.get('super_chat_drawer_keep_expired_only_open') is True)
        self.sc_drawer_keep_expired_only_open.setEnabled(self.sc_drawer_enabled.isChecked())
        self.sc_drawer_enabled.toggled.connect(self.sc_drawer_keep_expired_only_open.setEnabled)
        history_label.setBuddy(self.sc_drawer_keep_expired_only_open)
        history_hint = '收起同一直播间的最后一个抽屉时，清除该直播间的过期 SC。'
        history_label.setToolTip(history_hint)
        self.sc_drawer_keep_expired_only_open.setToolTip(history_hint)
        grid.addWidget(history_label, 4, 0)
        grid.addWidget(self.sc_drawer_keep_expired_only_open, 4, 1, Qt.AlignRight)
        grid.addWidget(_hint('每个直播间按最近收到的 SC 展示，正在展示和已过期的合计。退出软件后清空。'), 5, 0, 1, 2)
        grid.addWidget(_hint('点击或下拖弹幕栏顶部的 SC 按钮展开。双击底边，或上拖到底后松手，即可收起。栏宽不足时自动减列。'), 6, 0, 1, 2)
        return section

    def _create_sc_duration_section(self, settings):
        self.sc_duration_reset = ActionButton('恢复预设')
        self.sc_duration_reset.setAccessibleName('恢复 SC 显示时长预设')
        self.sc_duration_reset.setToolTip('恢复所有金额档位的预设时长')
        self.sc_duration_reset.clicked.connect(self._reset_sc_durations)
        section = SettingsSection('SC 显示时长', self.sections, heading_action=self.sc_duration_reset)
        section.grid.addWidget(_hint('按金额档位调整本机显示时长，从留言开始展示时算起。使用预设值时跟随 B 站到期时间。'),
                               0, 0, 1, 2)
        self.sc_duration_spins = {}
        overrides = sc_duration_overrides(settings.get('super_chat_duration_overrides'))
        for row, (price, duration) in enumerate(SC_DURATION_DEFAULTS.items(), start=1):
            label = QLabel(f'{format_price(price)} 档')
            palette = super_chat_palette(price)
            header, body = palette['background_color'], palette['background_bottom_color']
            swatch = QFrame()
            swatch.setObjectName('SCDurationSwatch')
            swatch.setFixedSize(16, 12)
            swatch.setStyleSheet(
                'QFrame#SCDurationSwatch {'
                f'border: 1px solid {body}; border-radius: 3px;'
                'background: qlineargradient(x1:0, y1:0, x2:0, y2:1,'
                f'stop:0 {header}, stop:0.44 {header}, stop:0.45 {body}, stop:1 {body});'
                '}'
            )
            tier_label = QHBoxLayout()
            tier_label.setSpacing(6)
            tier_label.addWidget(swatch, 0, Qt.AlignVCenter)
            tier_label.addWidget(label)
            spin = self.sc_duration_spins[price] = QSpinBox()
            spin.setRange(1, MAX_SC_DISPLAY_DURATION)
            spin.setSuffix(' 秒')
            spin.setValue(overrides.get(str(price), duration))
            spin.setAccessibleName(f'{label.text()} SC 显示时长')
            spin.setToolTip(f'B 站预设 {duration} 秒')
            label.setBuddy(spin)
            section.grid.addLayout(tier_label, row, 0)
            section.grid.addWidget(StepperControl(spin), row, 1, Qt.AlignRight)
        return section

    def _reset_sc_durations(self):
        for price, spin in self.sc_duration_spins.items():
            spin.setValue(SC_DURATION_DEFAULTS[price])

    def _schedule_level_layout(self):
        self.scroll.setUpdatesEnabled(False)
        self._level_layout_timer.start(0)

    def _refresh_level_layout(self):
        # The editor's height constraint must settle before its enclosing grid is measured.
        try:
            self.bili_levels.layout().activate()
            self.sections.section('blocking').grid.invalidate()
            self.sections.refresh_section('blocking')
            # Settle the page layout and scroll range before showing the next frame.
            self.scroll.widget().layout().activate()
            QCoreApplication.sendEvent(self.scroll, QEvent(QEvent.Type.LayoutRequest))
        finally:
            self.scroll.setUpdatesEnabled(True)

    def _refresh_blocking_layout(self):
        self.blocking_details_title.setVisible(bool(self.blocked_users.list.selectedItems()))
        self.blocking_columns.refresh_section('words')
        self.blocking_columns.refresh_section('users')
        self.sections.refresh_section('blocking')

    def sync_blocking(self, values):
        if 'danmaku_block_words' in values:
            self.block_edit.setPlainText('\n'.join(values['danmaku_block_words'] or []))
        if 'danmaku_blocked_users' in values:
            self.blocked_users.set_users(values['danmaku_blocked_users'])
        if FOCUS_SETTING in values:
            self.focus_rules.set_rules(values[FOCUS_SETTING])
        if BILI_LEVEL_SETTING in values:
            self.bili_levels.set_rules(values[BILI_LEVEL_SETTING])

    def _sc_placement_changed(self, values):
        self._sync_sc_controls()
        self.super_chat_position_sync.setChecked(values['super_chat_position_sync'])

    def _sc_layout_changed(self, mode):
        self.super_chat_placement.set_layout_mode(1 if mode == 'panel' else 0)
        self._sync_sc_controls()

    def _sync_sc_controls(self):
        self.super_chat_scale.blockSignals(True)
        self.super_chat_opacity.blockSignals(True)
        self.super_chat_scale.setValue(self.super_chat_placement.scale)
        self.super_chat_opacity.setValue(self.super_chat_placement.opacity)
        self._sc_scale_value.setText(f'{self.super_chat_placement.scale}%')
        self._sc_opacity_value.setText(f'{self.super_chat_placement.opacity}%')
        self.super_chat_scale.blockSignals(False)
        self.super_chat_opacity.blockSignals(False)

    def _sc_scale_changed(self, value):
        self.super_chat_placement.set_scale(value)
        self.super_chat_placement.update()

    def _sc_video_scale_changed(self, checked):
        self.super_chat_placement.scale_with_video = checked
        self.super_chat_placement.update()

    def _sc_curve_changed(self, points):
        self.super_chat_placement.scale_curve = points
        self.super_chat_placement.update()

    def reset(self) -> None:
        from . import config as config_module

        self.font_box.setCurrentIndex(0)
        self.size_spin.setValue(int(config_module.DEFAULT_SETTINGS["danmaku_font_size"]))
        self.font_slider_visible.setChecked(config_module.DEFAULT_SETTINGS["danmaku_font_slider_visible"])
        self.show_guard_badges.setChecked(config_module.DEFAULT_SETTINGS["danmaku_show_guard_badges"])
        self.bili_auto_wear_medal.setChecked(config_module.DEFAULT_SETTINGS['bili_auto_wear_medal'])
        for key, switch in self.mix_switches.items():
            switch.setChecked(config_module.DEFAULT_SETTINGS[key])
        self.emoticon_scales_linked.setChecked(config_module.DEFAULT_SETTINGS["danmaku_emoticon_scales_linked"])
        for key, spin in self.emoticon_scale_spins.items():
            spin.setValue(config_module.DEFAULT_SETTINGS[key])
        self.float_cell_mode.setValue('reserve')
        self.float_keep_video_slots.setChecked(config_module.DEFAULT_SETTINGS['danmaku_float_keep_video_slots'])
        self.float_glass.setChecked(config_module.DEFAULT_SETTINGS['danmaku_float_glass_enabled'])
        self.float_glass_opacity.setValue(config_module.DEFAULT_SETTINGS['danmaku_float_glass_opacity'])
        self.float_send_bar.setChecked(config_module.DEFAULT_SETTINGS['danmaku_float_send_bar'])
        self.drag_unlinked.setValue('source')
        self.drag_linked.setValue('source')
        self.keep_spin.setValue(int(config_module.DEFAULT_SETTINGS["danmaku_max_blocks"]))
        self.history_enabled.setChecked(config_module.DEFAULT_SETTINGS['bili_danmaku_history_enabled'])
        self.history_count.setCurrentIndex(
            self.history_count.findData(config_module.DEFAULT_SETTINGS['bili_danmaku_history_count']))
        self.history_divider.setChecked(config_module.DEFAULT_SETTINGS['bili_danmaku_history_divider'])
        self.super_chat_enabled.setChecked(config_module.DEFAULT_SETTINGS['super_chat_enabled'])
        self.sc_drawer_enabled.setChecked(config_module.DEFAULT_SETTINGS['super_chat_drawer_enabled'])
        self.sc_drawer_keep_expired_only_open.setChecked(
            config_module.DEFAULT_SETTINGS['super_chat_drawer_keep_expired_only_open'])
        self.sc_drawer_columns.setCurrentIndex(config_module.DEFAULT_SETTINGS['super_chat_drawer_columns'] - 1)
        self.sc_drawer_column_width.setValue(config_module.DEFAULT_SETTINGS['super_chat_drawer_column_width'])
        self.sc_drawer_entry_limit.setValue(config_module.DEFAULT_SETTINGS['super_chat_drawer_entry_limit'])
        self._reset_sc_durations()
        self.super_chat_opacity.setValue(config_module.DEFAULT_SETTINGS['super_chat_opacity'])
        self.super_chat_collapse_delay.setValue(config_module.DEFAULT_SETTINGS['super_chat_collapse_delay'])
        self.super_chat_scale.setValue(config_module.DEFAULT_SETTINGS['super_chat_scale'])
        self.super_chat_scale_with_video.setChecked(config_module.DEFAULT_SETTINGS['super_chat_scale_with_video'])
        self.super_chat_scale_curve.reset()
        self.video_danmaku_scale.setChecked(config_module.DEFAULT_SETTINGS['video_danmaku_scale'])
        self.obs_capture.setChecked(config_module.DEFAULT_SETTINGS['danmaku_obs_capture'])
        self.video_danmaku_scale_curve.reset()
        self.super_chat_placement.apply_settings(config_module.DEFAULT_SETTINGS)
        self.super_chat_placement.scale_curve = self.super_chat_scale_curve.curve()
        self.super_chat_position_sync.setChecked(config_module.DEFAULT_SETTINGS['super_chat_position_sync'])
        self._sync_sc_controls()
        self.block_edit.setPlainText("")
        self.blocked_users.set_users([])
        self.blocked_users.changed.emit()
        self.bili_levels.reset()
        self.focus_rules.set_rules({})
        self.focus_rules.changed.emit()

    def _selected_font_family(self) -> str:
        return self.font_box.currentText() if self.font_box.currentIndex() > 0 else ''

    def values(self) -> dict:
        words = [line.strip() for line in self.block_edit.toPlainText().splitlines()]
        return {
            "danmaku_font": self._selected_font_family(),
            "danmaku_font_size": int(self.size_spin.value()),
            "danmaku_font_slider_visible": self.font_slider_visible.isChecked(),
            "danmaku_show_guard_badges": self.show_guard_badges.isChecked(),
            "bili_auto_wear_medal": self.bili_auto_wear_medal.isChecked(),
            **{key: switch.isChecked() for key, switch in self.mix_switches.items()},
            **{key: spin.value() for key, spin in self.emoticon_scale_spins.items()},
            "danmaku_emoticon_scales_linked": self.emoticon_scales_linked.isChecked(),
            "danmaku_float_reuse_cell": self.float_cell_mode.value() == 'reuse',
            "danmaku_float_keep_video_slots": self.float_keep_video_slots.isChecked(),
            "danmaku_float_glass_enabled": self.float_glass.isChecked(),
            "danmaku_float_glass_opacity": self.float_glass_opacity.value(),
            "danmaku_float_send_bar": self.float_send_bar.isChecked(),
            "danmaku_drag_unlinked_swap": self.drag_unlinked.value() == 'swap',
            "danmaku_drag_linked_swap": self.drag_linked.value() == 'swap',
            "danmaku_max_blocks": int(self.keep_spin.value()),
            "bili_danmaku_history_enabled": self.history_enabled.isChecked(),
            "bili_danmaku_history_count": self.history_count.currentData(),
            "bili_danmaku_history_divider": self.history_divider.isChecked(),
            "danmaku_block_words": [word for word in words if word],
            "danmaku_blocked_users": self.blocked_users.users(),
            BILI_LEVEL_SETTING: self.bili_levels.values(),
            FOCUS_SETTING: self.focus_rules.values(),
            "super_chat_enabled": self.super_chat_enabled.isChecked(),
            "super_chat_drawer_enabled": self.sc_drawer_enabled.isChecked(),
            "super_chat_drawer_keep_expired_only_open": self.sc_drawer_keep_expired_only_open.isChecked(),
            "super_chat_drawer_columns": self.sc_drawer_columns.currentData(),
            "super_chat_drawer_column_width": self.sc_drawer_column_width.value(),
            "super_chat_drawer_entry_limit": self.sc_drawer_entry_limit.value(),
            "super_chat_duration_overrides": sc_duration_overrides(
                {str(price): spin.value() for price, spin in self.sc_duration_spins.items()}),
            "super_chat_opacity": self.super_chat_opacity.value(),
            "super_chat_video_opacity": self.super_chat_placement.values()['super_chat_video_opacity'],
            "super_chat_panel_opacity": self.super_chat_placement.values()['super_chat_panel_opacity'],
            "super_chat_collapse_delay": self.super_chat_collapse_delay.value(),
            "video_danmaku_scale": self.video_danmaku_scale.isChecked(),
            "danmaku_obs_capture": self.obs_capture.isChecked(),
            "video_danmaku_scale_curve": self.video_danmaku_scale_curve.curve(),
            **self.super_chat_placement.values(),
            "super_chat_scale_curve": self.super_chat_scale_curve.curve(),
            "super_chat_video_scale": self.super_chat_placement.values()['super_chat_video_scale'],
            "super_chat_panel_scale": self.super_chat_placement.values()['super_chat_panel_scale'],
        }
